#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
P="${FIC_ANDROID_PLATFORM:?}"; B="${FIC_ANDROID_BUILD_TOOLS:?}"; O=build/device-smoke
rm -rf "$O"; mkdir -p "$O/classes" "$O/dex"
"$B/aapt2" link -I "$P" --manifest tests/DeviceManifest.xml --min-sdk-version 26 --target-sdk-version 35 -A tests/fixtures -o "$O/resources.apk"
java -jar "${FIC_ANDROID_ECJ:?}" -1.8 -nowarn -proc:none -bootclasspath "$P:$B/core-lambda-stubs.jar" -d "$O/classes" $(find tests/device-src -name '*.java')
python - "$O" <<'PY'
from pathlib import Path
import zipfile,sys
o=Path(sys.argv[1])
with zipfile.ZipFile(o/'app.jar','w') as z:
 for p in (o/'classes').rglob('*.class'):z.write(p,p.relative_to(o/'classes'))
PY
"$B/d8" --min-api 26 --lib "$P" --output "$O/dex" "$O/app.jar"
python - "$O" <<'PY'
from pathlib import Path
import zipfile,sys,shutil
o=Path(sys.argv[1]);shutil.copyfile(o/'resources.apk',o/'unsigned.apk')
with zipfile.ZipFile(o/'unsigned.apk','a') as z:
 for p in (o/'dex').glob('classes*.dex'):z.write(p,p.name,compress_type=zipfile.ZIP_DEFLATED)
PY
"$B/zipalign" -f 4 "$O/unsigned.apk" "$O/aligned.apk"
"$B/apksigner" sign --ks "${FIC_ANDROID_KEYSTORE:?}" --ks-key-alias fic-test --ks-pass env:FIC_ANDROID_KEY_PASSWORD --key-pass env:FIC_ANDROID_KEY_PASSWORD --out "$O/FIC-device-smoke.apk" "$O/aligned.apk"
"$B/apksigner" verify "$O/FIC-device-smoke.apk"
