"""Offline batch extraction with restart-safe, per-document JSON receipts."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import stat
import sys
import tempfile
import time
import unicodedata
from dataclasses import asdict
from pathlib import Path
from typing import Any

from . import __version__, extract, ExtractionError, Limits, Options
from .ocr import OCR
from .pipeline import SUPPORTED

MANIFEST = "manifest.json"
LOCK = ".fic-batch.lock"
SCHEMA = "fic-batch/1"


def _canonical(value: Any) -> bytes:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")


def _digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _key(name: str) -> str:
    return unicodedata.normalize("NFC", name).casefold()


def _checked_path(path: Path) -> Path:
    """Check all existing path components without traversing a symlink."""
    # Do NOT resolve first; doing so would lose evidence of a symlink.
    path = path.absolute()
    if ".." in path.parts:
        raise ExtractionError("Use direct paths without '..'.")
    for parent in (*reversed(path.parents), path):
        if parent.is_symlink():
            raise ExtractionError("Symlinks are not allowed in batch paths.")
        if parent.exists():
            info = parent.lstat()
            # Windows directory junctions are reparse points even when
            # pathlib.is_symlink() does not recognize them as links.
            if getattr(info, "st_file_attributes", 0) & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0):
                raise ExtractionError("Reparse points are not allowed in batch paths.")
    return path


def _regular(path: Path) -> os.stat_result:
    try:
        info = path.lstat()
    except OSError as exc:
        raise ExtractionError("Could not access a batch file.") from exc
    if not stat.S_ISREG(info.st_mode):
        raise ExtractionError("Batch files must be ordinary files, not links or special files.")
    return info


def _identity(info: os.stat_result) -> tuple:
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns


def _hash_file(path: Path, limit: int, destination: Path | None = None) -> str:
    """Hash a bounded ordinary file; optionally make a verified private snapshot."""
    before = _regular(path)
    if before.st_size > limit:
        raise ExtractionError("A batch file exceeds the configured file-size limit.")
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
    # O_NONBLOCK prevents waiting on a special file if an input is replaced.
    flags |= getattr(os, "O_NONBLOCK", 0)
    fd = os.open(path, flags)
    checksum = hashlib.sha256()
    try:
        with os.fdopen(fd, "rb") as source:
            fd = -1
            if _identity(os.fstat(source.fileno())) != _identity(before):
                raise ExtractionError("A batch file changed during reading.")
            target = destination.open("xb") if destination is not None else None
            try:
                total = 0
                while chunk := source.read(1024 * 1024):
                    total += len(chunk)
                    if total > limit:
                        raise ExtractionError("A batch file exceeds the configured file-size limit.")
                    checksum.update(chunk)
                    if target is not None:
                        target.write(chunk)
            finally:
                if target is not None:
                    target.close()
            if _identity(os.fstat(source.fileno())) != _identity(before):
                raise ExtractionError("A batch file changed during reading.")
        if _identity(_regular(path)) != _identity(before):
            raise ExtractionError("A batch file changed during reading.")
    finally:
        if fd != -1:
            os.close(fd)
    return checksum.hexdigest()


def _settings(options: Options, engine: str, rapid_dir: Path | None) -> dict:
    config = asdict(options)
    tess_dir = config.pop("tessdata_dir")
    # Include the directory identity without exposing the absolute path.
    # Installed model packs may legitimately link to system data. Resolve only
    # these explicitly selected model paths; the source/output policy remains
    # strictly no-symlinks.
    data_dir = Path(tess_dir).resolve() if tess_dir else None
    rapid_models = rapid_dir.resolve() if rapid_dir else None
    config["tessdata_dir_id"] = _digest(str(data_dir).encode("utf-8")) if data_dir else None
    config["rapid_models_dir_id"] = _digest(str(rapid_models).encode("utf-8")) if rapid_models else None
    config["tessdata_prefix_id"] = _digest(os.environ["TESSDATA_PREFIX"].encode("utf-8")) if os.environ.get("TESSDATA_PREFIX") else None
    config["ocr"] = engine
    config["fic_version"] = __version__
    # Pin language/model data where it can be identified, including the
    # standard Tesseract installation. No OCR work or network is performed.
    names = []
    directory = rapid_models if engine == "rapidocr" else data_dir
    if engine == "rapidocr":
        from .rapid import MODEL_FILES
        names = [name for name, _ in MODEL_FILES.values()]
    else:
        executable = shutil.which("tesseract")
        config["tesseract_binary_sha256"] = (
            _hash_file(Path(executable).resolve(), 100 * 1024 * 1024)
            if executable else None
        )
        if directory is None and executable is not None:
            try:
                listed = subprocess.run([executable, "--list-langs"],
                                        capture_output=True, text=True, timeout=5,
                                        check=True)
                first = listed.stdout.splitlines()[0]
                match = re.search(r'"([^"]+)"', first)
                if match is not None:
                    directory = Path(match.group(1)).resolve()
            except (OSError, ValueError, IndexError, subprocess.SubprocessError):
                directory = None
        names = [f"{name}.traineddata" for name in sorted(
            set(options.language.split("+")) | ({"osd"} if options.psm in (1, 12) else set())
        )]
    config["model_sha256"] = {}
    config["model_target_ids"] = {}
    if directory:
        for name in names:
            target = (directory / name).resolve()
            config["model_target_ids"][name] = _digest(str(target).encode("utf-8"))
            config["model_sha256"][name] = (
                _hash_file(target, 100 * 1024 * 1024) if target.exists() else None
            )
    return config


def _inputs(directory: Path, options: Options, maximum: int) -> list[dict]:
    found = []
    seen = set()
    for path in directory.iterdir():
        if path.is_symlink():
            raise ExtractionError("Input directory contains a symlink; remove it from this batch.")
        # Deliberately skip nested directories, hidden names and unsupported formats.
        if path.name.startswith(".") or path.is_dir() or path.suffix.lower() not in SUPPORTED:
            continue
        _regular(path)
        key = _key(path.name)
        if key in seen:
            raise ExtractionError("Input filenames collide after Unicode/case normalization.")
        seen.add(key)
        found.append(path)
        if len(found) > maximum:
            raise ExtractionError(f"Too many batch files (limit {maximum}).")
    if not found:
        raise ExtractionError("Input has no supported, visible documents.")
    items = []
    for path in sorted(found, key=lambda p: (_key(p.name), p.name)):
        sha = _hash_file(path, options.limits.max_file_bytes)
        # Keep a readable original filename in the manifest, while output names
        # are bounded and stable even for long/mixed-script original names.
        items.append({"input": path.name, "sha256": sha,
                      "output": f"result-{_digest(path.name.encode('utf-8'))}.json"})
    if len({item["output"] for item in items}) != len(items):
        raise ExtractionError("Output names collide.")
    return items


def _atomic_json(target: Path, payload: dict, *, replace: bool = False) -> None:
    """Write into a private file, then publish atomically; new names never overwrite."""
    if replace:
        _regular(target)
    fd, name = tempfile.mkstemp(prefix=".fic-write-", suffix=".tmp", dir=target.parent)
    temp = Path(name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as file:
            json.dump(payload, file, ensure_ascii=False, indent=2, allow_nan=False)
            file.write("\n")
            file.flush()
            os.fsync(file.fileno())
        if replace:
            os.replace(temp, target)
        else:
            # Linking a complete temp file to a new name is atomic *and* fails
            # when the target already exists, unlike a bare replace.
            os.link(temp, target)
    finally:
        temp.unlink(missing_ok=True)


def _read_json(path: Path, max_bytes: int) -> dict:
    _regular(path)
    if path.stat().st_size > max_bytes:
        raise ExtractionError("Existing batch JSON exceeds its size limit.")
    try:
        with path.open(encoding="utf-8") as file:
            result = json.load(file)
    except (OSError, ValueError, UnicodeError) as exc:
        raise ExtractionError("Existing batch JSON is invalid; use a new output directory.") from exc
    if not isinstance(result, dict):
        raise ExtractionError("Existing batch JSON has the wrong structure.")
    return result


def _receipt(path: Path, item: dict, settings_id: str, options: Options) -> dict:
    data = _read_json(path, max(10 * 1024 * 1024, options.limits.max_text_chars * 40))
    if (data.get("schema") != SCHEMA or data.get("input") != item["input"]
            or data.get("sha256") != item["sha256"] or data.get("settings_sha256") != settings_id
            or data.get("status") not in {"ok", "error"}
            or not isinstance(data.get("elapsed_seconds"), (int, float))
            or (data["status"] == "ok" and (not isinstance(data.get("result"), dict)
                or data["result"].get("filename") != item["input"]))
            or (data["status"] == "error" and not isinstance(data.get("error"), str))):
        raise ExtractionError("Existing output does not match the batch input and settings.")
    return data


def _error_message(error: Exception) -> str:
    # Do not serialize local filesystem paths, raw subprocess errors or source text.
    if isinstance(error, ExtractionError):
        return str(error)
    if isinstance(error, OSError):
        return "Could not read or process the input file."
    return "Could not extract the document with the chosen local backend."


def run_batch(
    input_dir: Path, output_dir: Path, options: Options | None = None, *,
    engine: str = "tesseract", rapid_models_dir: Path | None = None,
    maximum: int = 100, resume: bool = False
) -> dict:
    """Return a path-free manifest; reject incompatible resumes before writing."""
    options = options or Options()
    if type(maximum) is not int or not 1 <= maximum <= 500:
        raise ExtractionError("Batch limit must be from 1 to 500 files.")
    if engine not in {"tesseract", "rapidocr"}:
        raise ExtractionError("Choose tesseract or rapidocr.")
    if engine == "rapidocr" and (rapid_models_dir is None or options.language != "rus+eng" or options.tessdata_dir):
        raise ExtractionError("RapidOCR needs --rapid-models-dir and uses its fixed Cyrillic language model.")
    if engine == "tesseract" and rapid_models_dir is not None:
        raise ExtractionError("--rapid-models-dir only applies to RapidOCR.")
    input_dir = _checked_path(Path(input_dir))
    output_dir = _checked_path(Path(output_dir))
    if not input_dir.is_dir():
        raise ExtractionError("Input must be an existing directory.")
    if input_dir == output_dir or input_dir in output_dir.parents or output_dir in input_dir.parents:
        raise ExtractionError("Input and output directories must be separate, not nested.")
    items = _inputs(input_dir, options, maximum)
    settings = _settings(options, engine, rapid_models_dir)
    settings_id = _digest(_canonical(settings))
    if output_dir.exists() and not output_dir.is_dir():
        raise ExtractionError("Output must be a directory.")
    output_dir.mkdir(parents=False, exist_ok=True)
    _checked_path(output_dir)
    # An exclusive lock guards a single batch writer. A crash may leave it;
    # remove it manually only when the previous process is definitely stopped.
    lock = output_dir / LOCK
    try:
        with lock.open("x", encoding="ascii") as file:
            file.write("FIC batch is running.\n")
    except FileExistsError as exc:
        raise ExtractionError("Output contains a batch lock; another run may still be active.") from exc
    try:
        manifest_path = output_dir / MANIFEST
        allowed = {MANIFEST, LOCK, *(item["output"] for item in items)}
        for path in output_dir.iterdir():
            _regular(path)
            if path.name not in allowed:
                raise ExtractionError("Output directory contains an unrelated file; use a new empty directory.")
        had_manifest = manifest_path.exists()
        if resume:
            if not had_manifest:
                raise ExtractionError("No previous batch manifest; run without --resume in an empty directory.")
            old = _read_json(manifest_path, 5 * 1024 * 1024)
            expected = [{field: item[field] for field in ("input", "sha256", "output")} for item in items]
            try:
                prior_items = [{field: item[field] for field in ("input", "sha256", "output")} for item in old["files"]]
            except (KeyError, TypeError) as exc:
                raise ExtractionError("Previous batch manifest is invalid.") from exc
            if (old.get("schema") != SCHEMA or old.get("settings_sha256") != settings_id
                    or old.get("settings") != settings
                    or old.get("input_directory_id") != _digest(str(input_dir).encode("utf-8"))
                    or prior_items != expected):
                raise ExtractionError("Inputs or settings have changed; start a new batch in a new output directory.")
            for item, previous in zip(items, old["files"]):
                target = output_dir / item["output"]
                if not target.exists():
                    if previous.get("status") in {"ok", "error"}:
                        raise ExtractionError("A finished batch receipt is missing; use a new output directory.")
                    continue
                receipt = _receipt(target, item, settings_id, options)
                checksum = _hash_file(target, max(10 * 1024 * 1024, options.limits.max_text_chars * 40))
                if previous.get("status") in {"ok", "error"} and (
                    receipt["status"] != previous["status"] or previous.get("output_sha256") != checksum
                ):
                    raise ExtractionError("An existing completed output was changed; use a new output directory.")
                item.update(status=receipt["status"], elapsed_seconds=receipt["elapsed_seconds"],
                            error=receipt.get("error"), output_sha256=checksum)
        elif had_manifest or any(path.name != LOCK for path in output_dir.iterdir()):
            raise ExtractionError("Output directory is not empty. Use --resume or a new directory.")

        for item in items:
            item.setdefault("status", "pending")
            item.setdefault("elapsed_seconds", None)
            item.setdefault("error", None)
            item.setdefault("output_sha256", None)
        manifest = {"schema": SCHEMA, "input_directory_id": _digest(str(input_dir).encode("utf-8")),
                    "settings": settings, "settings_sha256": settings_id, "files": items}
        _atomic_json(manifest_path, manifest, replace=had_manifest)
        if engine == "rapidocr":
            from .rapid import Rapid
            backend = Rapid(rapid_models_dir)
        else:
            backend = OCR(options)
        for item in items:
            if item["status"] == "ok":
                continue
            # Journal the intent to retry before replacing an error receipt.
            # A crash between publishing the receipt and updating the manifest
            # can then be safely reconciled from that receipt on resume.
            if item["status"] == "error":
                item["status"] = "pending"
                _atomic_json(manifest_path, manifest, replace=True)
            start = time.monotonic()
            result, error = None, None
            # Read a private snapshot whose SHA matches the preflight manifest.
            # The extractor receives the exact bytes hashed, never a later replacement.
            with tempfile.TemporaryDirectory(prefix="fic-batch-input-") as directory:
                snapshot = Path(directory) / item["input"]
                try:
                    checksum = _hash_file(input_dir / item["input"], options.limits.max_file_bytes, snapshot)
                    if checksum != item["sha256"]:
                        raise ExtractionError("Input changed since batch preflight.")
                    result = extract(snapshot, options, backend=backend).as_dict()
                except Exception as exc:
                    error = _error_message(exc)
            elapsed = round(time.monotonic() - start, 6)
            receipt = {"schema": SCHEMA, "input": item["input"], "sha256": item["sha256"],
                       "settings_sha256": settings_id, "status": "error" if error is not None else "ok",
                       "elapsed_seconds": elapsed, "error": error, "result": result}
            target = output_dir / item["output"]
            replace = target.exists()
            if replace:
                previous = _receipt(target, item, settings_id, options)
                if previous["status"] != "error" or item["output_sha256"] != _hash_file(target, max(10 * 1024 * 1024, options.limits.max_text_chars * 40)):
                    raise ExtractionError("Existing output cannot safely be replaced.")
            _atomic_json(target, receipt, replace=replace)
            item.update(status=receipt["status"], elapsed_seconds=elapsed, error=error,
                        output_sha256=_hash_file(target, max(10 * 1024 * 1024, options.limits.max_text_chars * 40)))
            _atomic_json(manifest_path, manifest, replace=True)
        # A document can be edited while a later file is being extracted.
        # Fail explicitly instead of claiming the current source set was processed.
        final_sources = _inputs(input_dir, options, maximum)
        if [(i["input"], i["sha256"]) for i in final_sources] != [(i["input"], i["sha256"]) for i in items]:
            raise ExtractionError("Inputs changed during batch processing. Existing results represent the recorded input hashes; start a new batch.")
        return manifest
    finally:
        lock.unlink(missing_ok=True)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="fic-batch", description="Offline batch extraction of ordinary documents.")
    parser.add_argument("input_dir", type=Path)
    parser.add_argument("output_dir", type=Path)
    parser.add_argument("--ocr", choices=("tesseract", "rapidocr"), default="tesseract")
    parser.add_argument("--rapid-models-dir", type=Path)
    parser.add_argument("--tessdata-dir")
    parser.add_argument("--lang", default="rus+eng")
    parser.add_argument("--psm", type=int, choices=(1, 3, 4, 6, 11, 12), default=1)
    parser.add_argument("--dpi", type=int, default=300)
    parser.add_argument("--encoding", default="utf-8-sig")
    parser.add_argument("--native-only-mixed-pages", action="store_true")
    parser.add_argument("--max-files", type=int, default=100, help="1–500; default 100.")
    parser.add_argument("--resume", action="store_true")
    parser.add_argument("--version", action="version", version=__version__)
    args = parser.parse_args(argv)
    try:
        options = Options(args.lang, args.tessdata_dir, args.dpi, args.psm, args.encoding,
                          not args.native_only_mixed_pages, Limits())
        manifest = run_batch(args.input_dir, args.output_dir, options, engine=args.ocr,
                             rapid_models_dir=args.rapid_models_dir, maximum=args.max_files, resume=args.resume)
        successful = sum(item["status"] == "ok" for item in manifest["files"])
        failed = len(manifest["files"]) - successful
        print(f"FIC batch: {successful} succeeded, {failed} failed. See manifest.json.")
        return 2 if failed else 0
    except (ExtractionError, OSError, ValueError) as exc:
        print(f"fic-batch: {_error_message(exc)}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        print("fic-batch: interrupted; resume using the same inputs and settings.", file=sys.stderr)
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
