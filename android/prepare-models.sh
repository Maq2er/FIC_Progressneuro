#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
dir=app/src/main/assets/tessdata
mkdir -p "$dir"
download(){
 local lang="$1" sha="$2" path="$dir/$1.traineddata"
 if [ ! -f "$path" ]; then
  curl -fL --retry 3 "https://raw.githubusercontent.com/tesseract-ocr/tessdata_fast/4.1.0/$lang.traineddata" -o "$path.tmp"
  echo "$sha  $path.tmp" | sha256sum -c
  mv "$path.tmp" "$path"
 fi
 echo "$sha  $path" | sha256sum -c
}
download rus e16e5e036cce1d9ec2b00063cf8b54472625b9e14d893a169e2b0dedeb4df225
download eng 7d4322bd2a7749724879683fc3912cb542f19906c83bcc1a52132556427170b2
