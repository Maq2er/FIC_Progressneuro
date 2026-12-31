"""Command-line entry point."""
import argparse
import json
import sys
from pathlib import Path
from . import __version__, extract, ExtractionError, Options, Limits

def main(argv=None):
    parser = argparse.ArgumentParser(prog="fic", description="Offline OCR and source-attributed document extraction.")
    parser.add_argument("input", type=Path)
    parser.add_argument("-o", "--output", type=Path, help="Write UTF-8 output to a new file (default: stdout).")
    parser.add_argument("--format", choices=("json", "text"), default="json")
    parser.add_argument("--ocr", choices=("tesseract","rapidocr"), default="tesseract", help="Explicit OCR backend (default: tesseract).")
    parser.add_argument("--rapid-models-dir", type=Path, help="Local verified PP-OCRv5 Cyrillic models; required with --ocr rapidocr.")
    parser.add_argument("--lang", default="rus+eng", help="Tesseract language list, e.g. rus+eng or eng.")
    parser.add_argument("--tessdata-dir", help="Directory containing installed language packs.")
    parser.add_argument("--dpi", type=int, default=300)
    parser.add_argument("--psm", type=int, choices=(1,3,4,6,11,12), default=1)
    parser.add_argument("--encoding", default="utf-8-sig")
    parser.add_argument("--native-only-mixed-pages", action="store_true", help="Skip supplemental OCR on native PDF pages; OCR-only pages still processed.")
    parser.add_argument("--max-pages", type=int, default=100)
    parser.add_argument("--max-file-mib", type=int, default=50)
    parser.add_argument("--max-pixels", type=int, default=25_000_000)
    parser.add_argument("--max-total-pixels", type=int, default=250_000_000)
    parser.add_argument("--ocr-timeout", type=float, default=60)
    parser.add_argument("--version", action="version", version=__version__)
    args = parser.parse_args(argv)
    try:
        if args.output and args.output.exists():
            raise ExtractionError("Output already exists; choose a different filename.")
        limits = Limits(max_file_bytes=args.max_file_mib * 1024 * 1024, max_pages=args.max_pages,
                        max_pixels=args.max_pixels, max_total_pixels=args.max_total_pixels,
                        ocr_timeout=args.ocr_timeout)
        options = Options(args.lang, args.tessdata_dir, args.dpi, args.psm, args.encoding,
                          not args.native_only_mixed_pages, limits)
        backend = None
        if args.ocr == "rapidocr":
            if args.rapid_models_dir is None:
                raise ExtractionError("--ocr rapidocr requires --rapid-models-dir.")
            if args.lang != "rus+eng":
                raise ExtractionError("RapidOCR mode uses the fixed Cyrillic model; --lang applies only to Tesseract.")
            from .rapid import Rapid
            backend = Rapid(args.rapid_models_dir)
        document = extract(args.input, options, backend=backend)
        result = json.dumps(document.as_dict(), ensure_ascii=False, indent=2) if args.format == "json" else document.as_text()
        if args.output:
            with args.output.open("x", encoding="utf-8") as stream:
                stream.write(result + "\n")
        else:
            print(result)
        return 0
    except (ExtractionError, OSError, ValueError) as e:
        print(f"fic: {e}", file=sys.stderr)
        return 2
