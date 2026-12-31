#!/usr/bin/env python3
"""Explicit preparation of verified optional model files before offline OCR."""
import argparse
import hashlib
import tempfile
from pathlib import Path
from urllib.request import urlopen
from fic.rapid import MODEL_FILES

BASE = "https://www.modelscope.cn/models/RapidAI/RapidOCR/resolve/v3.10.0/onnx/"
SUBDIRS = {"Det": "PP-OCRv5/det/", "Cls": "PP-OCRv4/cls/", "Rec": "PP-OCRv5/rec/"}

def valid(path, expected):
    return path.is_file() and path.stat().st_size <= 20_000_000 and hashlib.sha256(path.read_bytes()).hexdigest() == expected

def main():
    parser = argparse.ArgumentParser(description="Prepare only official, checksum-pinned RapidOCR ONNX models (no documents).")
    parser.add_argument("directory", type=Path)
    parser.add_argument("--verify-only", action="store_true")
    args = parser.parse_args()
    args.directory.mkdir(parents=True, exist_ok=True)
    for role, (name, expected) in MODEL_FILES.items():
        dest = args.directory / name
        if valid(dest, expected):
            print(f"Verified: {name}")
            continue
        if args.verify_only or dest.exists():
            parser.error(f"Missing or invalid model: {name}; remove invalid copies deliberately before download.")
        with tempfile.TemporaryDirectory(dir=args.directory) as temp:
            path = Path(temp) / name
            with urlopen(BASE+SUBDIRS[role]+name, timeout=60) as response, path.open("wb") as stream:
                size = 0
                while chunk := response.read(64 * 1024):
                    size += len(chunk)
                    if size > 20_000_000:
                        parser.error("Model download exceeds expected size limit.")
                    stream.write(chunk)
            if not valid(path, expected):
                parser.error(f"Checksum mismatch: {name}.")
            path.replace(dest)
        print(f"Prepared: {name}")

if __name__ == "__main__":
    main()
