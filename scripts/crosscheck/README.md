# Independent extended benchmark (Linux)

These scripts reproduce the second, synthetic cross-check in [engine evaluation](../../docs/engine-evaluation.md). They are not needed to use FIC. Run from a dedicated writable working directory, not the repository root, and use only synthetic inputs. Install the optional `.[rapid,benchmark]` extras into a separate benchmark Python environment; the generator assumes the Linux DejaVu Sans/Serif fonts are available. Create two local Tesseract data directories `tessdata/` and `tessbest/` containing `rus.traineddata` and `eng.traineddata` from the official tessdata_fast and tessdata_best distributions, respectively, and `osd.traineddata` from the installed Tesseract package. Pin/recheck versions when comparing to the published result. Prepare `rapid-models/` using `scripts/prepare_rapid_models.py` (verified files); this is a separate setup step. Document inference is local.

From the dedicated work directory, with `FIC` pointing to the repository absolute path and `rapid-env` a separate virtualenv whose Python has the RapidOCR/ONNX/OpenCV extras:

```sh
python "$FIC/scripts/crosscheck/make_samples.py"
rapid-env/bin/python "$FIC/scripts/crosscheck/make_challenge.py"
python "$FIC/scripts/crosscheck/tess_compare_modes.py"
OMP_NUM_THREADS=2 rapid-env/bin/python "$FIC/scripts/crosscheck/rapid_probe.py"
python "$FIC/scripts/crosscheck/check_fic.py"
python "$FIC/scripts/crosscheck/mem_probe.py"
python "$FIC/scripts/crosscheck/compare_extended.py"
```

The `mem_probe.py` script additionally uses `psutil` in the benchmark environment. The two TIFF-style data directories and model files are NOT checked in. OCR CER/WER are measured with normalized whitespace, exact case and punctuation. This benchmark uses only generated references, not an external representative corpus, and the CLI result may evolve; retain timestamps, versions and commands when comparing results. Raw outputs on synthetic fixtures are shipped in docs/evidence.
