"""Local document scan orchestration and scan exports. No cloud service or LLM."""
from __future__ import annotations

import argparse
import io
import json
import statistics
import sys
import tempfile
import warnings
from dataclasses import dataclass
from pathlib import Path

from PIL import Image, UnidentifiedImageError

from .models import Document, ExtractionError, Options, Page
from .ocr import OCR
from .segment import chunks_for

# Bound the extra binary outputs, which the local web worker returns in a JSON envelope.
MAX_EXPORT_BYTES = 25 * 1024 * 1024


@dataclass
class ScanResult:
    document: Document
    scan: dict
    review: dict
    png: bytes
    pdf: bytes
    searchable_pdf: bytes | None = None


def _recognized(image: Image.Image, options: Options, backend, name: str) -> Document:
    text, blocks, size = backend.read(image, 1)
    if len(text) > options.limits.max_text_chars:
        raise ExtractionError('Extracted text exceeds the configured document text limit.')
    page = Page(1, 'ocr', text, blocks, warnings=[] if text.strip() else ['OCR found no recognized text.'],
                image_size=size, ocr_engine=getattr(backend, 'name', type(backend).__name__))
    return Document('2.0', name, Path(name).suffix.lower().lstrip('.'), [page],
                    warnings=[] if text.strip() else ['No readable text recognized.'], chunks=chunks_for([page]))


def _needs_second(doc: Document, metadata: dict, flags: dict) -> bool:
    page = doc.pages[0]
    scores = [block.confidence for block in page.blocks if block.confidence is not None]
    # Tesseract's word/line confidence is a heuristic, not a calibrated probability.
    low = bool(scores and statistics.median(scores) < 70)
    geometry_changed = metadata.get('method') not in ('original', 'unchanged', None, 'auto-nochange')
    return (not page.text.strip() or low or bool(flags.get('issues')) or
            (geometry_changed and (not scores or statistics.median(scores) < 85)))


def _render_exports(image: Image.Image) -> tuple[bytes, bytes]:
    # PNG preserves the corrected raster; this PDF is intentionally image-only.
    rgb = image.convert('RGB')
    png, pdf = io.BytesIO(), io.BytesIO()
    rgb.save(png, format='PNG', optimize=False)
    rgb.save(pdf, format='PDF', resolution=300.0, quality=92)
    if png.tell() > MAX_EXPORT_BYTES or pdf.tell() > MAX_EXPORT_BYTES:
        raise ExtractionError('Scan export exceeds the configured output limit. Use a smaller image.')
    return png.getvalue(), pdf.getvalue()


def scan_document(path: str | Path, options: Options | None = None, *, engine: str = 'auto',
                  models_dir: str | Path | None = None, mode: str = 'auto', corners=None) -> ScanResult:
    """Prepare a single image, preserve source-linked OCR, flag but never repair disagreements."""
    from .scan import prepare_scan
    from .review import compare_ocr, flag_text

    options = options or Options()
    path = Path(path)
    if not path.is_file() or path.suffix.lower() not in {'.png', '.jpg', '.jpeg'}:
        raise ExtractionError('Scan mode accepts an existing PNG or JPEG photo.')
    if not 0 < path.stat().st_size <= options.limits.max_file_bytes:
        raise ExtractionError('Input exceeds the configured file-size limit or is empty.')
    if engine not in {'auto', 'tesseract', 'rapidocr', 'compare'}:
        raise ExtractionError('Unknown scan OCR engine.')
    try:
        with warnings.catch_warnings():
            warnings.simplefilter('error', Image.DecompressionBombWarning)
            with Image.open(path) as original:
                if original.format not in {'PNG', 'JPEG'} or getattr(original, 'n_frames', 1) != 1:
                    raise ExtractionError('Only single-page PNG and JPEG images are supported.')
                if original.width * original.height > options.limits.max_pixels:
                    raise ExtractionError('Image exceeds the configured pixel limit.')
                prepared = prepare_scan(original, mode=mode, corners=corners, max_pixels=options.limits.max_pixels)
    except (OSError, UnidentifiedImageError, Image.DecompressionBombError, Image.DecompressionBombWarning) as exc:
        raise ExtractionError('Unreadable or oversized image.') from exc
    except ValueError as exc:
        raise ExtractionError('Invalid scan geometry or correction settings.') from exc

    corrected = prepared.image
    metadata = dict(prepared.metadata)
    metadata['pdf_kind'] = 'raster_only'
    metadata.setdefault('warnings', [])
    image_engine = OCR(options, create_pdf=True)
    alternate = None
    if engine == 'rapidocr':
        if models_dir is None:
            raise ExtractionError('Missing RapidOCR model: prepare a local model directory.')
        from .rapid import Rapid
        image_engine = Rapid(models_dir)
    try:
        chosen = _recognized(corrected, options, image_engine, path.name)
    except ExtractionError:
        if engine != 'auto' or models_dir is None:
            raise
        from .rapid import Rapid
        chosen = _recognized(corrected, options, Rapid(models_dir), path.name)
        metadata['warnings'].append('Tesseract failed; the local RapidOCR result was used instead.')

    page = chosen.pages[0]
    flags = flag_text(page.text)
    need_second = engine == 'compare' or (engine == 'auto' and _needs_second(chosen, metadata, flags))
    if need_second and page.ocr_engine != 'rapidocr_ppocrv5_cyrillic':
        if models_dir is None:
            metadata['warnings'].append('Second OCR engine is not available; verify unclear text against the original.')
        else:
            from .rapid import Rapid
            try:
                alternate = _recognized(corrected, options, Rapid(models_dir), path.name)
            except ExtractionError:
                metadata['warnings'].append('Second OCR engine failed; the first result is retained.')
    if alternate is not None:
        confirm = compare_ocr(page.text, alternate.pages[0].text, primary_engine=page.ocr_engine or 'tesseract',
                              alternate_engine=alternate.pages[0].ocr_engine or 'rapidocr')
        # Never combine recognized strings. Only use the second result on an entirely empty first result.
        if not page.text.strip() and alternate.pages[0].text.strip():
            confirm['selected_engine'] = alternate.pages[0].ocr_engine
            confirm['selected_reason'] = 'primary_empty'
            confirm['primary_text'] = ''
            confirm['alternate_text'] = alternate.pages[0].text
            metadata['warnings'].append('First OCR returned no text; the second result was selected. Check the original.')
            chosen = alternate
        else:
            confirm['selected_engine'] = page.ocr_engine
            confirm['selected_reason'] = 'primary_retained'
            confirm['primary_text'] = page.text
            confirm['alternate_text'] = alternate.pages[0].text
        confirm['suspected'] = flag_text(chosen.pages[0].text)
    else:
        confirm = dict(flags)
        confirm['primary_engine'] = chosen.pages[0].ocr_engine
        confirm['alternate_engine'] = None
        confirm['selected_engine'] = chosen.pages[0].ocr_engine
        confirm['selected_reason'] = 'single_engine'
        confirm['primary_text'] = chosen.pages[0].text
        confirm['alternate_text'] = None
    png, pdf = _render_exports(corrected)
    # The hidden text layer comes from the same Tesseract pass; never attach a
    # Tesseract text layer to a different engine's selected transcript.
    searchable_pdf = (getattr(image_engine, 'last_pdf', None)
                      if chosen.pages[0].ocr_engine == 'tesseract' else None)
    metadata['searchable_pdf_available'] = searchable_pdf is not None
    return ScanResult(chosen, metadata, confirm, png, pdf, searchable_pdf)


def main(argv=None):
    parser = argparse.ArgumentParser(description='Correct a document photo and extract text locally.')
    parser.add_argument('input', type=Path)
    parser.add_argument('output', type=Path, help='New output directory; existing directories are not modified.')
    parser.add_argument('--ocr', choices=('auto','tesseract','rapidocr','compare'), default='auto')
    parser.add_argument('--tessdata-dir')
    parser.add_argument('--rapid-models-dir', type=Path)
    parser.add_argument('--mode', choices=('auto','original','manual'), default='auto')
    parser.add_argument('--corners', help='Four normalized [x,y] pairs in TL,TR,BR,BL order (JSON).')
    args = parser.parse_args(argv)
    try:
        if args.output.exists() or args.output.is_symlink():
            raise ExtractionError('Output directory already exists; choose a different name.')
        corners = json.loads(args.corners) if args.corners else None
        result = scan_document(args.input, Options(tessdata_dir=args.tessdata_dir), engine=args.ocr,
                               models_dir=args.rapid_models_dir, mode=args.mode, corners=corners)
        with tempfile.TemporaryDirectory(prefix='.fic-scan-', dir=args.output.parent) as temp:
            staged = Path(temp) / 'result'
            staged.mkdir()
            (staged/'scan.png').write_bytes(result.png)
            (staged/'scan.pdf').write_bytes(result.pdf)
            if result.searchable_pdf is not None:
                (staged/'scan-searchable.pdf').write_bytes(result.searchable_pdf)
            (staged/'text.txt').write_text(result.document.as_text(), encoding='utf-8')
            (staged/'result.json').write_text(json.dumps({'document':result.document.as_dict(),'scan':result.scan,
                                                         'review':result.review}, ensure_ascii=False, indent=2), encoding='utf-8')
            # Directory is explicit and new; refuse overwrite even if another process made it while scanning.
            args.output.mkdir()
            for file in staged.iterdir():
                with (args.output/file.name).open('xb') as stream:
                    stream.write(file.read_bytes())
        print('Scan and text saved. scan.pdf is raster-only; scan-searchable.pdf is included when Tesseract supplied a text layer.')
        return 0
    except (ExtractionError, OSError, ValueError) as exc:
        print(f'fic-scan: {exc}', file=sys.stderr)
        return 2


if __name__ == '__main__':
    raise SystemExit(main())
