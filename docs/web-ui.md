# Local workstation: browser verification

Use `fic-web --port 8766 --tessdata-dir /path/to/tessdata --rapid-models-dir /path/to/rapid-models` to run the installed application; open http://127.0.0.1:8766. Rapid model path is optional. No third-party service, no external scripts, no document upload off the machine. The actual PDF preview is a raster thumbnail of page 1 with a separate local Blob link to open the full original PDF. The source selector changes extracted text and links; the thumbnail remains page 1. HTML is parsed, not executed. TXT/HTML support UTF-8 and Windows-1251.

The API tests exercise a real local worker and are included in `python -m unittest discover -s tests -v`. Optional browser E2E uses Node.js / `@playwright/test`, not a runtime dependency. Create synthetic reference files with `scripts/crosscheck/make_samples.py` (benchmark-only dependencies and fonts), then run the test from a shell with `FIC_SAMPLES` set to the absolute samples directory and `FIC_ORIGIN` set to the test server origin. Optional variables `FIC_CHROMIUM`, `FIC_PLAYWRIGHT_PACKAGE` and `FIC_BROWSER_EVIDENCE` specify an installed Chrome binary, a package.json to resolve Playwright, and a screenshot output directory. With Playwright installed in the current project, usual Node resolution works.

```sh
FIC_SAMPLES=/path/to/samples FIC_ORIGIN=http://127.0.0.1:8766 node tests/browser.cjs
```

Local Chromium checks: 320/393/768/1440, real Russian OCR, native PDF, invalid file, drag-drop, keyboard, copy, exports, source navigation, CP1251, no external requests and no horizontal overflow. Actual PDF and image previews were inspected. No physical Windows/macOS/iOS/Safari verification yet; the package and web UI were tested on Linux Chromium.

The web worker is bounded to a five-minute total runtime and Tesseract to per-page timeout. POSIX termination kills the subprocess group; Windows child-process cleanup has not been independently tested. Temporary input files are removed on normal/error completion; abrupt process termination may leave temporary files. Treat the local OS and its browser cache, exports, and backups according to document handling rules. Not a public web server.
