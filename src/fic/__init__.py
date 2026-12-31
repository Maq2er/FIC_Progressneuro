"""FIC: local, source-attributed document extraction."""
from .pipeline import extract, ExtractionError, Limits, Options, OCRBackend
__all__ = ["extract", "ExtractionError", "Limits", "Options", "OCRBackend"]
__version__ = "2.1.0"
