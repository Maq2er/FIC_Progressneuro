"""Tesseract adapter. Lazy dependency checks and one subprocess per raster page."""
import csv
import io
import os
import shutil
import subprocess
import tempfile
from pathlib import Path
from PIL import Image, ImageOps
from .models import Block, ExtractionError, Options

class OCR:
    name = "tesseract"
    def __init__(self, options: Options, *, create_pdf: bool = False):
        self.options = options
        self.executable = None
        self.languages_checked = False
        self.create_pdf = create_pdf
        self.last_pdf = None

    def _command(self):
        if self.executable is None:
            self.executable = shutil.which("tesseract")
            if self.executable is None:
                raise ExtractionError("Tesseract not found. Install Tesseract 5 and the requested language packs.")
        args = [self.executable]
        if self.options.tessdata_dir:
            args += ["--tessdata-dir", self.options.tessdata_dir]
        return args

    def _run(self, args):
        try:
            return subprocess.run(args, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                  check=True, timeout=self.options.limits.ocr_timeout,
                                  env={**os.environ, "OMP_THREAD_LIMIT": "1"})
        except subprocess.TimeoutExpired as e:
            raise ExtractionError("OCR exceeded the per-page timeout.") from e
        except subprocess.CalledProcessError as e:
            raise ExtractionError("Tesseract failed; check the input and installed language packs.") from e
        except OSError as e:
            raise ExtractionError("Could not start Tesseract.") from e

    def _ensure_languages(self):
        if self.languages_checked:
            return
        result = self._run(self._command() + ["--list-langs"])
        languages = set(result.stdout.decode("utf-8", "replace").splitlines())
        required = set(self.options.language.split("+"))
        if self.options.psm in (1, 12):
            required.add("osd")
        missing = required - languages
        if missing:
            raise ExtractionError("Missing OCR language pack(s): " + ", ".join(sorted(missing)) + ". Install them or choose --lang explicitly.")
        self.languages_checked = True

    def read(self, image: Image.Image, page: int):
        self._ensure_languages()
        self.last_pdf = None
        with tempfile.TemporaryDirectory(prefix="fic-ocr-") as directory:
            input_path = Path(directory) / "page.png"
            output = Path(directory) / "result"
            # EXIF geometry and transparent backgrounds are handled deterministically.
            image = ImageOps.exif_transpose(image)
            if image.mode in ("RGBA", "LA") or "transparency" in image.info:
                rgba = image.convert("RGBA")
                image = Image.alpha_composite(Image.new("RGBA", rgba.size, "white"), rgba).convert("RGB")
            image = ImageOps.autocontrast(image.convert("L"), cutoff=0)
            image.save(input_path, dpi=(self.options.dpi, self.options.dpi))
            args = [self.executable, str(input_path), str(output)]
            if self.options.tessdata_dir:
                args += ["--tessdata-dir", self.options.tessdata_dir]
            args += ["-l", self.options.language, "--dpi", str(self.options.dpi),
                     "--psm", str(self.options.psm), "-c", "tessedit_create_txt=1", "-c", "tessedit_create_tsv=1"]
            if self.create_pdf:
                # Ask Tesseract for TXT, TSV and an invisible text-layer PDF in the same recognition pass.
                args += ["-c", "tessedit_create_pdf=1"]
            self._run(args)
            try:
                text_path, tsv_path = output.with_suffix(".txt"), output.with_suffix(".tsv")
                max_chars = self.options.limits.max_text_chars
                if text_path.stat().st_size > max_chars * 4 or tsv_path.stat().st_size > max_chars * 40:
                    raise ExtractionError("OCR output exceeds the configured text limit.")
                text = text_path.read_text(encoding="utf-8")
                tsv = tsv_path.read_text(encoding="utf-8")
                if self.create_pdf:
                    pdf_path = output.with_suffix(".pdf")
                    # PDF is an optional export: oversize should not invalidate the OCR result.
                    if pdf_path.is_file() and pdf_path.stat().st_size <= 25 * 1024 * 1024:
                        self.last_pdf = pdf_path.read_bytes()
            except OSError as e:
                raise ExtractionError("Tesseract did not produce both expected outputs.") from e
        return text, parse_tsv(tsv, page), list(image.size)

def parse_tsv(tsv: str, page: int) -> list[Block]:
    """Group Tesseract words into lines; coordinates in processed image pixels."""
    groups = {}
    for row in csv.DictReader(io.StringIO(tsv), delimiter="\t"):
        if row.get("level") != "5" or not row.get("text", "").strip():
            continue
        key = tuple(row[k] for k in ("block_num", "par_num", "line_num"))
        groups.setdefault(key, []).append(row)
    blocks = []
    for n, words in enumerate(groups.values(), 1):
        try:
            left = min(int(word["left"]) for word in words)
            top = min(int(word["top"]) for word in words)
            right = max(int(w["left"]) + int(w["width"]) for w in words)
            bottom = max(int(w["top"]) + int(w["height"]) for w in words)
            scores = [float(w["conf"]) for w in words if float(w["conf"]) >= 0]
            confidence = round(sum(scores) / len(scores), 2) if scores else None
        except (ValueError, KeyError) as e:
            raise ExtractionError("Invalid OCR TSV coordinates or confidence.") from e
        blocks.append(Block(f"p{page}:ocr:{n}", page, "ocr_line", "ocr",
                            " ".join(w["text"] for w in words), [left, top, right, bottom], confidence))
    return blocks
