from dataclasses import dataclass, field, asdict

class ExtractionError(Exception):
    """An expected, human-readable extraction failure."""

@dataclass(frozen=True)
class Limits:
    max_file_bytes: int = 50 * 1024 * 1024
    max_pages: int = 100
    max_pixels: int = 25_000_000
    max_total_pixels: int = 250_000_000
    max_archive_bytes: int = 100 * 1024 * 1024
    max_archive_members: int = 2000
    max_text_chars: int = 5_000_000
    ocr_timeout: float = 60.0

    def __post_init__(self):
        import math
        if any(not math.isfinite(value) or value <= 0 for value in asdict(self).values()):
            raise ValueError("Limits must be positive")

@dataclass(frozen=True)
class Options:
    language: str = "rus+eng"
    tessdata_dir: str | None = None
    dpi: int = 300
    psm: int = 1
    encoding: str = "utf-8-sig"
    mixed_page_ocr: bool = True
    limits: Limits = field(default_factory=Limits)

    def __post_init__(self):
        import re
        if not re.fullmatch(r"[a-zA-Z0-9_]+(?:\+[a-zA-Z0-9_]+)*", self.language):
            raise ValueError("Invalid OCR language list")
        if not 150 <= self.dpi <= 400:
            raise ValueError("DPI must be between 150 and 400")
        if self.psm not in (1, 3, 4, 6, 11, 12):
            raise ValueError("PSM must be one of 1, 3, 4, 6, 11, 12")

@dataclass
class Block:
    id: str
    page: int | None
    kind: str
    source: str
    text: str
    bbox: list[int] | None = None
    confidence: float | None = None
    rows: list[list[str]] | None = None

@dataclass
class Page:
    number: int | None
    source: str
    text: str
    blocks: list[Block] = field(default_factory=list)
    ocr_supplement: str | None = None
    warnings: list[str] = field(default_factory=list)
    image_size: list[int] | None = None
    ocr_engine: str | None = None

@dataclass
class Document:
    schema_version: str
    filename: str
    format: str
    pages: list[Page]
    warnings: list[str] = field(default_factory=list)
    chunks: list[dict] = field(default_factory=list)

    def as_dict(self):
        return asdict(self)

    def as_text(self):
        chunks = []
        for page in self.pages:
            label = f"[Page {page.number} — {page.source}]\n" if page.number is not None else f"[{page.source}]\n"
            chunks.append(label + page.text)
            if page.ocr_supplement is not None:
                chunks.append(f"[Page {page.number} — supplemental OCR scan; may duplicate native text]\n" + page.ocr_supplement)
        return "\n\n".join(chunks)
