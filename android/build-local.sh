#!/usr/bin/env bash
# Reproducible SDK build without Gradle daemon. Dependencies are supplied by the caller.
set -euo pipefail
cd "$(dirname "$0")"
: "${FIC_ANDROID_PLATFORM:?Set path to Android 35 android.jar}"
: "${FIC_ANDROID_BUILD_TOOLS:?Set path to Android build-tools 35.0.0}"
: "${FIC_ANDROID_TESS_AAR:?Set path to Tesseract4Android 4.9.0 AAR}"
: "${FIC_ANDROID_ECJ:?Set path to ECJ 3.40.0 jar}"
: "${FIC_ANDROID_KEYSTORE:?Set path to test signing keystore}"
: "${FIC_ANDROID_KEY_PASSWORD:?Set test keystore password}"
B="$FIC_ANDROID_BUILD_TOOLS"; P="$FIC_ANDROID_PLATFORM"; O=build/local
rm -rf "$O"; mkdir -p "$O/classes" "$O/dex" "$O/lib"
unzip -p "$FIC_ANDROID_TESS_AAR" classes.jar > "$O/tess.jar"
"$B/aapt2" compile --dir app/src/main/res -o "$O/res.zip"
"$B/aapt2" link -I "$P" --manifest app/src/main/AndroidManifest.xml --min-sdk-version 26 --target-sdk-version 35 --version-code 1 --version-name 1.0.0-beta.1 -A app/src/main/assets -o "$O/resources.apk" "$O/res.zip"
java -jar "$FIC_ANDROID_ECJ" -1.8 -proc:none -nowarn -bootclasspath "$P:$B/core-lambda-stubs.jar" -classpath "$O/tess.jar" -d "$O/classes" $(find app/src/main/java -name '*.java' -print)
python - "$O" <<'PY'
from pathlib import Path
import zipfile,sys
o=Path(sys.argv[1])
with zipfile.ZipFile(o/'app.jar','w') as z:
 for p in (o/'classes').rglob('*.class'):z.write(p,p.relative_to(o/'classes'))
PY
"$B/d8" --min-api 26 --lib "$P" --output "$O/dex" "$O/app.jar" "$O/tess.jar"
python - "$O" "$FIC_ANDROID_TESS_AAR" <<'PY'
from pathlib import Path
import zipfile,sys,shutil,os
o=Path(sys.argv[1]);shutil.copyfile(o/'resources.apk',o/'unsigned.apk')
with zipfile.ZipFile(o/'unsigned.apk','a') as z,zipfile.ZipFile(sys.argv[2]) as t:
 for p in (o/'dex').glob('classes*.dex'):z.write(p,p.name,compress_type=zipfile.ZIP_DEFLATED)
 for n in t.namelist():
  if n.startswith('jni/') and n.endswith('.so') and (not os.getenv('FIC_ANDROID_ABI') or n.split('/')[1]==os.getenv('FIC_ANDROID_ABI')):z.writestr('lib/'+n[4:],t.read(n),compress_type=zipfile.ZIP_STORED)
PY
"$B/zipalign" -P 16 -f 4 "$O/unsigned.apk" "$O/aligned.apk"
NAME="FIC-Android-1.0.0-beta.1${FIC_ANDROID_ABI:+-$FIC_ANDROID_ABI}.apk"
"$B/apksigner" sign --ks "$FIC_ANDROID_KEYSTORE" --ks-key-alias fic-test --ks-pass env:FIC_ANDROID_KEY_PASSWORD --key-pass env:FIC_ANDROID_KEY_PASSWORD --out "$O/$NAME" "$O/aligned.apk"
"$B/apksigner" verify --verbose "$O/$NAME"
"$B/aapt" dump badging "$O/$NAME" | head -15
