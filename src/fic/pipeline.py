"""Extract documents locally, preserving source-specific evidence."""
from __future__ import annotations

import math
import re
import warnings
import zipfile
from html.parser import HTMLParser
from pathlib import Path
from typing import Protocol

from PIL import Image, UnidentifiedImageError
from .models import Block, Document, ExtractionError, Limits, Options, Page
from .ocr import OCR
from .segment import chunks_for

class OCRBackend(Protocol):
    """Image in, recognized text/attributed blocks/processed size out."""
    def read(self, image: Image.Image, page: int) -> tuple[str, list[Block], list[int]]: ...

SUPPORTED = {".txt", ".html", ".htm", ".docx", ".pdf", ".png", ".jpg", ".jpeg"}

def _paragraphs(text: str, page: int | None, source: str) -> list[Block]:
    parts = re.split(r"\n[\t ]*\n+", text)
    return [Block(f"p{page or 'doc'}:{source}:{i}", page, "paragraph", source, p)
            for i, p in enumerate(parts, 1) if p.strip()]

class _HTML(HTMLParser):
    # No rendering, scripting or network access. Preserve meaningful tags/order.
    ignored = {"script", "style", "head", "template", "noscript", "svg"}
    kinds = {"h1": "heading", "h2": "heading", "h3": "heading", "h4": "heading",
             "h5": "heading", "h6": "heading", "li": "list_item", "tr": "table_row",
             "pre": "preformatted"}
    block_tags = set(kinds) | {"p", "article", "section", "div", "blockquote", "hr", "dl", "dt", "dd"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.skip = []
        self.parts = []
        self.chunks = []
        self.kind = "paragraph"

    def flush(self):
        value = "".join(self.parts).strip()
        if value:
            self.chunks.append((self.kind, value))
        self.parts = []
        self.kind = "paragraph"

    def handle_starttag(self, tag, attrs):
        if self.skip:
            if tag in self.ignored:
                self.skip.append(tag)
            return
        if tag in self.ignored:
            self.skip.append(tag)
        elif tag in self.block_tags:
            self.flush()
            self.kind = self.kinds.get(tag, "paragraph")
        elif tag == "br":
            self.parts.append("\n")
        elif tag in {"td", "th"} and self.parts:
            self.parts.append("\t")

    def handle_endtag(self, tag):
        if self.skip:
            if tag == self.skip[-1]:
                self.skip.pop()
            return
        if tag in self.block_tags:
            self.flush()

    def handle_data(self, data):
        if not self.skip:
            if self.kind == "preformatted":
                self.parts.append(data)
            else:
                self.parts.append(re.sub(r"[\t\r\n ]+", " ", data))

    def close(self):
        super().close()
        self.flush()

def _read_text(path, options):
    try:
        text = path.read_bytes().decode(options.encoding)
    except (UnicodeError, LookupError) as e:
        raise ExtractionError("Could not decode text; specify its encoding with --encoding.") from e
    if "\x00" in text:
        raise ExtractionError("Unexpected NUL byte in text document.")
    return text

def _simple(path, options):
    text = _read_text(path, options)
    source = "txt"
    if path.suffix.lower() != ".txt":
        parser = _HTML()
        parser.feed(text)
        parser.close()
        blocks = [Block(f"doc:html:{i}", None, kind, "html", value)
                  for i, (kind, value) in enumerate(parser.chunks, 1)]
        return [Page(None, "html", "\n\n".join(b.text for b in blocks), blocks)]
    return [Page(None, source, text, _paragraphs(text, None, source))]

def _check_archive(path, limits):
    try:
        with zipfile.ZipFile(path) as archive:
            members = archive.infolist()
            if len(members) > limits.max_archive_members:
                raise ExtractionError("DOCX archive contains too many entries.")
            if sum(item.file_size for item in members) > limits.max_archive_bytes:
                raise ExtractionError("DOCX uncompressed archive exceeds the configured limit.")
            if any(item.flag_bits & 1 for item in members):
                raise ExtractionError("Encrypted DOCX entries are unsupported.")
    except zipfile.BadZipFile as e:
        raise ExtractionError("Invalid DOCX archive.") from e

def _docx(path, options):
    from docx import Document as WordDocument
    from docx.table import Table
    from docx.text.paragraph import Paragraph
    _check_archive(path, options.limits)
    try:
        doc = WordDocument(path)
    except Exception as e:
        raise ExtractionError("Could not read the DOCX document.") from e
    parts, blocks = [], []
    def cell_text(cell):
        text = []
        for element in cell.iter_inner_content():
            if isinstance(element, Paragraph):
                text.append(element.text)
            elif isinstance(element, Table):
                text.extend("\t".join(row) for row in table_rows(element))
        return "\n".join(text)
    def table_rows(table):
        seen = set()
        rows = []
        for row in table.rows:
            cells = []
            for cell in row.cells:
                # A horizontally/vertically merged cell appears multiple times in docx-python.
                if cell._tc in seen:
                    cells.append("")
                else:
                    seen.add(cell._tc)
                    cells.append(cell_text(cell))
            rows.append(cells)
        return rows
    for item in doc.iter_inner_content():
        bid = f"doc:docx:{len(blocks) + 1}"
        if isinstance(item, Paragraph):
            text = item.text
            if not text.strip():
                parts.append(text)
                continue
            style = item.style.name if item.style else ""
            kind = "heading" if style.startswith("Heading") or style == "Title" else "paragraph"
            blocks.append(Block(bid, None, kind, "docx", text))
            parts.append(text)
        elif isinstance(item, Table):
            rows = table_rows(item)
            text = "\n".join("\t".join(row) for row in rows)
            blocks.append(Block(bid, None, "table", "docx", text, rows=rows))
            parts.append(text)
    notes = ["No stable page numbers for DOCX; block order is document-body order. Headers, footers, drawings and embedded images are not extracted."]
    return [Page(None, "docx", "\n\n".join(parts), blocks, warnings=notes)]

def _pixels(width, height, limits):
    if width <= 0 or height <= 0 or width * height > limits.max_pixels:
        raise ExtractionError(f"Image exceeds pixel limit ({limits.max_pixels:,}) or has invalid dimensions.")

def _image(path, options, backend):
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(path) as img:
                if img.format not in {"PNG", "JPEG"}:
                    raise ExtractionError("Only actual PNG and JPEG images are supported.")
                if getattr(img, "n_frames", 1) != 1:
                    raise ExtractionError("Animated/multi-frame images are not supported.")
                _pixels(*img.size, options.limits)
                if img.width * img.height > options.limits.max_total_pixels:
                    raise ExtractionError("Image exceeds total pixel budget.")
                text, blocks, size = backend.read(img, 1)
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError, Image.DecompressionBombWarning) as e:
        raise ExtractionError("Unreadable or oversized image.") from e
    return [Page(1, "ocr", text, blocks, warnings=[] if text.strip() else ["OCR found no recognized text."], image_size=size, ocr_engine=getattr(backend, "name", type(backend).__name__))]

def _pdf(path, options, backend):
    import pypdfium2 as pdfium
    from pypdfium2 import raw
    try:
        doc = pdfium.PdfDocument(path)
    except pdfium.PdfiumError as e:
        raise ExtractionError("Could not open PDF (invalid or encrypted PDF).") from e
    result = []
    total_pixels = 0
    total_chars = 0
    try:
        if len(doc) > options.limits.max_pages:
            raise ExtractionError("PDF exceeds the configured page limit.")
        for index in range(len(doc)):
            page = doc[index]
            number = index + 1
            try:
                textpage = page.get_textpage()
                try:
                    native = textpage.get_text_bounded(errors="replace").replace("\r\n", "\n")
                finally:
                    textpage.close()
                total_chars += len(native)
                if total_chars > options.limits.max_text_chars:
                    raise ExtractionError("PDF exceeds extracted-text limit.")
                width, height = page.get_size()
                visible_text = bool(native.strip())
                # A native text layer is retained, even for a scanned page with a caption.
                # Large embedded images trigger a second, explicitly separate OCR view.
                image_fraction = 0.0
                if visible_text and options.mixed_page_ocr:
                    if width > 0 and height > 0:
                        for item in page.get_objects(filter=[raw.FPDF_PAGEOBJ_IMAGE]):
                            left, bottom, right, top = item.get_bounds()
                            area = max(0, min(width, right)-max(0, left)) * max(0, min(height, top)-max(0, bottom))
                            image_fraction += area / (width * height)
                if visible_text and image_fraction < 0.25:
                    result.append(Page(number, "pdf_native", native, _paragraphs(native, number, "pdf_native")))
                    continue
                scale = options.dpi / 72
                px_width, px_height = math.ceil(width * scale), math.ceil(height * scale)
                _pixels(px_width, px_height, options.limits)
                total_pixels += px_width * px_height
                if total_pixels > options.limits.max_total_pixels:
                    raise ExtractionError("PDF exceeds the total rendered-pixel limit.")
                bitmap = page.render(scale=scale)
                try:
                    raster = bitmap.to_pil()
                    text, blocks, size = backend.read(raster, number)
                finally:
                    bitmap.close()
                total_chars += len(text)
                if total_chars > options.limits.max_text_chars:
                    raise ExtractionError("PDF exceeds extracted-text limit.")
                note = [] if text.strip() else ["OCR found no recognized text."]
                if visible_text:
                    result.append(Page(number, "pdf_hybrid", native, _paragraphs(native, number, "pdf_native") + blocks,
                                       ocr_supplement=text, warnings=note + ["Supplemental OCR is full-page and may duplicate native text."], image_size=size, ocr_engine=getattr(backend, "name", type(backend).__name__)))
                else:
                    result.append(Page(number, "ocr", text, blocks, warnings=note, image_size=size, ocr_engine=getattr(backend, "name", type(backend).__name__)))
            except ExtractionError as e:
                raise ExtractionError(f"Page {number}: {e}") from e
            except (pdfium.PdfiumError, ValueError, OverflowError) as e:
                raise ExtractionError(f"Page {number}: could not render or extract PDF data.") from e
            finally:
                page.close()
    finally:
        doc.close()
    return result

def extract(path: str | Path, options: Options | None = None, *, backend: OCRBackend | None = None) -> Document:
    options = options or Options()
    path = Path(path)
    if not path.is_file():
        raise ExtractionError("Input must be an existing regular file.")
    suffix = path.suffix.lower()
    if suffix not in SUPPORTED:
        raise ExtractionError("Unsupported format. Use TXT, HTML, DOCX, PDF, PNG or JPEG.")
    if path.stat().st_size == 0:
        raise ExtractionError("Input file is empty.")
    if path.stat().st_size > options.limits.max_file_bytes:
        raise ExtractionError("Input exceeds the configured file-size limit.")
    backend = backend or OCR(options)
    if suffix in (".txt", ".html", ".htm"):
        pages = _simple(path, options)
    elif suffix == ".docx":
        pages = _docx(path, options)
    elif suffix == ".pdf":
        pages = _pdf(path, options, backend)
    else:
        pages = _image(path, options, backend)
    total = sum(len(p.text) + len(p.ocr_supplement or "") for p in pages)
    if total > options.limits.max_text_chars:
        raise ExtractionError("Extracted text exceeds the configured document text limit.")
    doc = Document("2.0", path.name, suffix.lstrip("."), pages, chunks=chunks_for(pages))
    if not any(p.text.strip() or (p.ocr_supplement or "").strip() for p in pages):
        doc.warnings.append("No readable text recognized.")
    return doc
