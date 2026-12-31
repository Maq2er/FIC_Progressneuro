"""Local-only FIC workspace; deliberately not a public-facing server."""
from __future__ import annotations

import argparse
import base64
import io
import math
import hashlib
import importlib.util
import json
import os
import signal
import sys
import re
import subprocess
import tempfile
import threading
import time
import unicodedata
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote

from . import __version__, extract, ExtractionError, Limits, Options
from .pipeline import SUPPORTED

JOB_TIMEOUT = 300
STATIC = Path(__file__).with_name('web_static')
STATIC_FILES = {'/': ('index.html', 'text/html; charset=utf-8'), '/style.css': ('style.css', 'text/css; charset=utf-8'), '/app.js': ('app.js', 'text/javascript; charset=utf-8'), '/favicon.svg': ('favicon.svg', 'image/svg+xml')}
ERROR_TEXT = {
    'Unsupported format': 'Формат файла не поддерживается.',
    'Input file is empty': 'Файл пуст.',
    'Input exceeds': 'Размер файла превышает установленный лимит.',
    'Unreadable or oversized image': 'Не удалось прочитать изображение. Возможно, файл повреждён или слишком велик.',
    'Only actual PNG and JPEG': 'Содержимое файла не соответствует формату PNG/JPEG.',
    'Image exceeds': 'Изображение превышает допустимый размер.',
    'Animated/multi-frame': 'Многостраничные и анимированные изображения не поддерживаются.',
    'Could not open PDF': 'Не удалось открыть PDF: файл повреждён или защищён паролем.',
    'could not render or extract PDF': 'Не удалось прочитать страницу PDF.',
    'PDF exceeds': 'PDF превышает допустимый лимит страниц, изображения или текста.',
    'Could not decode text': 'Файл не удалось прочитать как UTF-8. Для старого русского текста попробуйте кодировку Windows-1251.',
    'Unexpected NUL': 'Файл не является обычным текстом.',
    'Invalid DOCX archive': 'DOCX повреждён.',
    'Could not read the DOCX': 'Не удалось прочитать DOCX.',
    'DOCX archive': 'DOCX превышает допустимый размер или содержит слишком много файлов.',
    'DOCX uncompressed': 'Распакованный DOCX превышает допустимый размер.',
    'Encrypted DOCX': 'Защищённые DOCX не поддерживаются.',
    'Missing OCR language pack': 'Не установлены языковые пакеты Tesseract rus, eng и osd.',
    'Tesseract not found': 'Tesseract не найден. Установите программу и языковые пакеты.',
    'Tesseract failed': 'Tesseract не смог обработать файл. Проверьте установку и документ.',
    'OCR exceeded': 'Превышено время распознавания страницы.',
    'OCR output exceeds': 'Результат распознавания превышает допустимый размер.',
    'Extracted text exceeds': 'Документ превышает допустимый объём извлечённого текста.',
    'Missing RapidOCR model': 'Не найдены локальные модели RapidOCR.',
    'RapidOCR model checksum mismatch': 'Контрольная сумма локальной модели RapidOCR не совпадает.',
    'RapidOCR optional dependency missing': 'Не установлены дополнительные зависимости RapidOCR.',
    'Could not initialize RapidOCR': 'Не удалось запустить локальные модели RapidOCR.',
    'RapidOCR failed': 'RapidOCR не смог распознать изображение.',
}
WARNINGS = {
    'No readable text recognized.': 'В документе не найден читаемый текст.',
    'OCR found no recognized text.': 'На странице не найден читаемый текст.',
    'Supplemental OCR is full-page and may duplicate native text.': 'Дополнительное распознавание всей страницы может дублировать текстовый слой.',
    'No stable page numbers for DOCX; block order is document-body order. Headers, footers, drawings and embedded images are not extracted.': 'У DOCX нет стабильной нумерации страниц: блоки идут в порядке основного текста. Колонтитулы, рисунки и встроенные изображения не извлекаются.',
}


def expected_error(exc: Exception) -> str:
    # Never relay exceptions from native libraries, since they can contain file paths.
    raw = str(exc)
    page = re.match(r'^Page (\d+): ', raw)
    prefix = f'Страница {page.group(1)}: ' if page else ''
    raw = raw[page.end():] if page else raw
    for original, localized in ERROR_TEXT.items():
        if original in raw:
            return prefix + localized
    return prefix + 'Не удалось обработать документ. Проверьте формат, размер и наличие локального OCR.'


def safe_name(encoded: str) -> str:
    try:
        name = unicodedata.normalize('NFC', unquote(encoded, errors='strict'))
    except UnicodeError as exc:
        raise ValueError('Некорректное имя файла.') from exc
    name = re.split(r'[/\\]', name)[-1]
    name = ''.join(c if c not in '<>:"|?*' and not unicodedata.category(c).startswith('C') else '_' for c in name).strip(' .')
    suffix = Path(name).suffix.lower()
    if suffix not in SUPPORTED:
        raise ValueError('Формат файла не поддерживается.')
    stem = Path(name).stem[:100].strip(' .') or 'document'
    # Avoid reserved Windows device filenames as well as directory traversal.
    if re.fullmatch(r'(?i:CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])', stem.split('.')[0]):
        stem = '_' + stem
    return stem + suffix


def rapid_available(path: Path | None) -> bool:
    if path is None or any(importlib.util.find_spec(package) is None for package in ('rapidocr', 'onnxruntime')):
        return False
    try:
        from .rapid import MODEL_FILES
        return all((f := path / name).is_file() and f.stat().st_size <= 20_000_000 and hashlib.sha256(f.read_bytes()).hexdigest() == digest for name, digest in MODEL_FILES.values())
    except (ImportError, OSError):
        return False


def tess_available(path: str | None) -> bool:
    args = ['tesseract'] + (['--tessdata-dir', path] if path else []) + ['--list-langs']
    try:
        result = subprocess.run(args, capture_output=True, check=True, timeout=5, text=True)
        return {'rus', 'eng', 'osd'}.issubset(result.stdout.splitlines())
    except (OSError, subprocess.SubprocessError):
        return False


class Workspace(ThreadingHTTPServer):
    daemon_threads = True
    def __init__(self, port: int, options: Options, rapid_models: Path | None):
        self.options = options
        self.rapid_models = rapid_models
        self.rapid_ready = rapid_available(rapid_models)
        self.tess_ready = tess_available(options.tessdata_dir)
        self.processing = threading.Lock()
        super().__init__(('127.0.0.1', port), Handler)

    @property
    def origin(self):
        return f'http://127.0.0.1:{self.server_port}'


class Handler(BaseHTTPRequestHandler):
    server: Workspace
    server_version = 'FIC/2'
    sys_version = ''

    def setup(self):
        super().setup()
        self.connection.settimeout(30)

    def log_message(self, *_):
        pass

    def _send(self, status, content, media):
        self.send_response(status)
        for name, value in {
            'Content-Type': media, 'Content-Length': str(len(content)), 'Cache-Control': 'no-store',
            'X-Content-Type-Options': 'nosniff', 'X-Frame-Options': 'DENY', 'Referrer-Policy': 'no-referrer',
            'Cross-Origin-Resource-Policy': 'same-origin', 'Permissions-Policy': 'camera=(), microphone=(), geolocation=()',
            'Content-Security-Policy': "default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self' blob:; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'",
        }.items():
            self.send_header(name, value)
        self.end_headers()
        try:
            self.wfile.write(content)
        except (BrokenPipeError, ConnectionResetError, TimeoutError):
            pass

    def _json(self, status, data):
        self._send(status, json.dumps(data, ensure_ascii=False, allow_nan=False).encode('utf-8'), 'application/json; charset=utf-8')

    def _error(self, status, message):
        self.close_connection = True
        self._json(status, {'error': message})

    def _host(self):
        return self.headers.get_all('Host') == [f'127.0.0.1:{self.server.server_port}']

    def do_GET(self):
        if not self._host():
            return self._error(403, 'Доступ разрешён только с локального адреса FIC.')
        if self.path == '/api/config':
            return self._json(200, {'version': __version__, 'maxBytes': self.server.options.limits.max_file_bytes,
                                    'formats': sorted(SUPPORTED), 'rapidReady': self.server.rapid_ready,
                                    'tessReady': self.server.tess_ready})
        if self.path in STATIC_FILES:
            file, media = STATIC_FILES[self.path]
            return self._send(200, (STATIC / file).read_bytes(), media)
        self._error(404, 'Страница не найдена.')

    def do_POST(self):
        if (not self._host() or self.headers.get_all('Origin') != [self.server.origin]
                or self.headers.get_all('X-FIC-Request') != ['1']):
            return self._error(403, 'Запрос не относится к локальному интерфейсу FIC.')
        if self.path != '/api/extract':
            return self._error(404, 'Страница не найдена.')
        lengths = self.headers.get_all('Content-Length') or []
        if self.headers.get('Transfer-Encoding') or len(lengths) != 1 or not re.fullmatch('[0-9]{1,10}', lengths[0]):
            return self._error(411, 'Нужен корректный размер файла.')
        size = int(lengths[0])
        if not 0 < size <= self.server.options.limits.max_file_bytes:
            return self._error(413, 'Файл пуст или превышает допустимый размер.')
        if self.headers.get_all('Content-Type') != ['application/octet-stream']:
            return self._error(415, 'Ожидается бинарное содержимое файла.')
        engine = self.headers.get('X-FIC-Engine')
        if engine not in {'tesseract', 'rapidocr'}:
            return self._error(400, 'Неизвестный движок OCR.')
        encoding = self.headers.get('X-FIC-Encoding', 'utf-8-sig')
        if encoding not in {'utf-8-sig', 'cp1251'}:
            return self._error(400, 'Неизвестная кодировка текста.')
        if engine == 'rapidocr' and not self.server.rapid_ready:
            return self._error(400, 'Локальные модели RapidOCR не готовы.')
        try:
            filename = safe_name(self.headers.get('X-FIC-Filename', ''))
        except ValueError as exc:
            return self._error(400, str(exc))
        if not self.server.processing.acquire(blocking=False):
            return self._error(409, 'Другой документ уже обрабатывается. Подождите и повторите.')
        try:
            with tempfile.TemporaryDirectory(prefix='fic-web-') as tmp:
                path = Path(tmp) / filename
                left = size
                with path.open('xb') as stream:
                    while left:
                        part = self.rfile.read(min(left, 65536))
                        if not part:
                            break
                        stream.write(part)
                        left -= len(part)
                if left:
                    status, response = 400, {'error': 'Передача файла прервана.'}
                else:
                    status, response = run_worker(path, self.server.options, engine, self.server.rapid_models, encoding)
        except ExtractionError as exc:
            status, response = 422, {'error': expected_error(exc)}
        except (OSError, ValueError, TimeoutError):
            status, response = 422, {'error': 'Не удалось завершить обработку файла. Проверьте документ и локальные зависимости.'}
        except Exception:
            status, response = 500, {'error': 'Произошла ошибка локального обработчика. Повторите с другим документом.'}
        finally:
            # Cleanup and release before any response is visible to the client.
            # A user may submit the next document as soon as the previous result arrives.
            self.server.processing.release()
        if status >= 400:
            self.close_connection = True
        self._json(status, response)


def run_worker(path: Path, options: Options, engine: str, rapid_models: Path | None, encoding: str = "utf-8-sig"):
    # Isolate parsing/ONNX execution in a child with a whole-document deadline.
    args = [sys.executable, '-m', 'fic.web', '--worker', str(path), '--engine', engine, '--encoding', encoding]
    if options.tessdata_dir:
        args += ['--tessdata-dir', options.tessdata_dir]
    if rapid_models is not None:
        args += ['--rapid-models-dir', str(rapid_models)]
    with subprocess.Popen(args, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                          start_new_session=(os.name != 'nt')) as job:
        try:
            stdout, _ = job.communicate(timeout=JOB_TIMEOUT)
        except subprocess.TimeoutExpired:
            if os.name != 'nt':
                try:
                    os.killpg(job.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
            else:
                job.kill()
            job.communicate()
            return 504, {'error': 'Превышено общее время обработки документа (5 минут). Попробуйте меньший файл.'}
        if job.returncode != 0:
            return 500, {'error': 'Локальный обработчик завершился с ошибкой.'}
    try:
        output = json.loads(stdout)
        status = output.pop('status')
        if status == 200 and isinstance(output.get('document'), dict) and isinstance(output.get('text'), str):
            return status, output
        if status in {422, 500} and isinstance(output.get('error'), str):
            return status, output
    except (ValueError, KeyError, TypeError, AttributeError):
        pass
    return 500, {'error': 'Локальный обработчик вернул некорректный результат.'}


def pdf_preview(path: Path):
    """Optional first-page raster: no browser plugins or active document content."""
    if path.suffix.lower() != '.pdf':
        return None
    try:
        import pypdfium2 as pdfium
        document = pdfium.PdfDocument(path)
        try:
            if not len(document):
                return None
            page = document[0]
            try:
                width, height = page.get_size()
                if not all(math.isfinite(x) and x > 0 for x in (width, height)):
                    return None
                scale = min(2, 1000 / max(width, height))
                if min(width, height) * scale < 1:
                    return None
                bitmap = page.render(scale=scale)
                try:
                    image = bitmap.to_pil().convert('RGB')
                    buffer = io.BytesIO()
                    image.save(buffer, 'JPEG', quality=82, optimize=True)
                    return base64.b64encode(buffer.getvalue()).decode('ascii')
                finally:
                    bitmap.close()
            finally:
                page.close()
        finally:
            document.close()
    except Exception:
        # Preview failure must never invalidate a successfully extracted document.
        return None


def worker(path: Path, options: Options, engine: str, models: Path | None):
    # Output is an internal bounded JSON message; ignore library logging.
    try:
        backend = None
        if engine == 'rapidocr':
            from .rapid import Rapid
            backend = Rapid(models)
        start = time.perf_counter()
        document = extract(path, options, backend=backend)
        elapsed = round(time.perf_counter() - start, 3)
        result = {'status': 200, 'document': document.as_dict(), 'text': document.as_text(), 'elapsedSeconds': elapsed,
                  'warnings': [WARNINGS.get(w, 'Обработка завершена с предупреждением.') for w in document.warnings],
                  'pageWarnings': [[WARNINGS.get(w, 'Проверьте результат обработки страницы.') for w in p.warnings] for p in document.pages],
                  'pdfPreview': pdf_preview(path)}
    except ExtractionError as exc:
        result = {'status': 422, 'error': expected_error(exc)}
    except Exception:
        result = {'status': 500, 'error': 'Не удалось обработать файл в локальном процессе.'}
    sys.stdout.buffer.write(json.dumps(result, ensure_ascii=False, allow_nan=False).encode('utf-8'))
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description='Локальный интерфейс FIC. Не предназначен для публикации в сети.')
    parser.add_argument('--port', type=int, default=8765)
    parser.add_argument('--tessdata-dir')
    parser.add_argument('--rapid-models-dir', type=Path)
    parser.add_argument('--worker', type=Path, help=argparse.SUPPRESS)
    parser.add_argument('--engine', choices=('tesseract', 'rapidocr'), default='tesseract', help=argparse.SUPPRESS)
    parser.add_argument('--encoding', choices=('utf-8-sig', 'cp1251'), default='utf-8-sig', help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    if args.worker is not None:
        return worker(args.worker, Options(tessdata_dir=args.tessdata_dir, encoding=args.encoding), args.engine, args.rapid_models_dir)
    if not 1 <= args.port <= 65535:
        parser.error('port must be 1..65535')
    with Workspace(args.port, Options(tessdata_dir=args.tessdata_dir), args.rapid_models_dir) as server:
        print(f'FIC готов: {server.origin}', flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
