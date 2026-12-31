# Independent OCR engine and hardware cross-check — 31 Dec 2026

## Why change the 2024 stack

The archived Kaggle notebook was recorded under Python 3.10.14 with a Tesla T4 GPU. Its recorded cell durations are 144.6 s and 19.7 s for dependency installation, 388.2 s for loading the 7B Mistral model (including download), and 190.3 s for the processing cell (five source files, including two images and generated text). This is historical telemetry, not a controlled benchmark. Original input files and identical GPU environment were not available, so no claimed `X×` improvement or accuracy comparison with the old pipeline is valid. The old implementation forced CUDA, re-created EasyOCR reader per image, omitted scanned PDFs, and asked an LLM to rewrite recognized text. A 7B model at 4 bits requires at least about 3.5 GB for quantized weights alone, excluding activations/overhead; actual past peak VRAM was not recorded.

The new pipeline has no GPU requirement and uses native extraction for digital files, not OCR/LLM for every page. Native content and OCR evidence remain distinct. The retrieval chunks retain original block references and do not generate or correct facts.

## Current stack evaluation

- **Tesseract 5.5 + official fast LSTM language packs rus+eng+osd**: the default. Explicit orientation handling is essential. The [Tesseract docs](https://tesseract-ocr.github.io/tessdoc/Data-Files.html) distinguish fast vs best weights.
- **RapidOCR 3.10.1 + PP-OCRv5 Cyrillic + ONNX Runtime 1.32.0**, optional CPU alternative with verified local files, useful on perspective/skew and tables. [Official model catalog](https://github.com/RapidAI/RapidOCRDocs/blob/main/docs/model_list.md). The latest PP-OCRv6 advertises 50 languages (Latin-script, Chinese, English, Japanese), not Russian; not suitable as a sole engine for this requirement.
- **PaddleOCR-VL-1.8 (3 Dec 2026), 0.9B**, promising next stage for photographed/deformed pages, complex layout and tables. The authors report 97.44 overall OmniDocBench v1.6 and 4.34 pages/s on A100 80 GB at high concurrency; these are neither Russian CER nor CPU results. Its own CHAOS benchmark shows remaining transcription hallucinations; no silent substitution of document facts. [Model card](https://huggingface.co/PaddlePaddle/PaddleOCR-VL-1.8) · [technical report](https://arxiv.org/abs/2612.04209). Not run in this CPU cross-check; not integrated or claimed to work.
- **Docling + Granite Docling V2 500M/2B** and **MinerU 4.x** are promising richer parsing/layout alternatives, not part of this release; evaluate on a labeled Russian document dataset before integrating. [Docling vision model catalog](https://github.com/docling-project/docling/blob/main/docs/usage/vision_models.md) · [MinerU parsing tiers](https://github.com/opendatalab/MinerU/blob/master/docs/en/usage/tiers.md).

## Independent 12-image cross-check

Synthetic printed images only, with Cyrillic, English, mixed text, dates, currency, identifiers, two columns, table, low contrast, JPEG/noise, low resolution, 12° skew, perspective, and 90°/180° rotations. Same original references, normalized whitespace only; case, punctuation, and confusable Latin/Cyrillic characters preserved. CER/WER are Levenshtein edits divided by reference length; >100% possible for insertions. Macro mean across images. Engine times on Linux x86_64 CPU; two runs per Tesseract case and two warm rapid runs after model preloading. Cold CLI includes Python/model initialization. Raw engine results do not include FIC preprocessing. No actual user documents or personal information used.

| Engine | Mean CER | Mean WER | Median engine s/image | Peak RSS (MiB)* |
|---|---:|---:|---:|---:|
| Tesseract 5.5 fast + OSD | 10.77% | 14.02% | 0.335 | 76.1 |
| Tesseract 5.5 best + OSD | 10.17% | 13.20% | 0.454 | 90.7 |
| RapidOCR 3.10.1 PP-OCRv5 Cyrillic | 18.25% | 24.96% | 0.379 | 541.3 |

* Peak process/child RSS as captured by the engine probes, not a directly comparable simultaneous total. Use the CLI process-tree result below for hardware sizing.

| Image | Fast CER | Best CER | Rapid CER |
|---|---:|---:|---:|
| en-clean.png | 0.00% | 0.00% | 0.00% |
| mixed-lowres.jpg | 2.19% | 1.09% | 2.19% |
| mixed-rotated.png | 1.09% | 1.09% | 65.57% |
| mixed.png | 0.00% | 1.09% | 3.28% |
| ru-clean.png | 0.46% | 0.46% | 0.46% |
| ru-columns.png | 1.25% | 1.67% | 66.25% |
| ru-faint.png | 0.46% | 0.46% | 3.20% |
| ru-noisy.jpg | 2.28% | 0.46% | 0.91% |
| ru-perspective.jpg | 13.24% | 13.70% | 0.46% |
| ru-skew12.png | 100.00% | 100.00% | 0.46% |
| ru-table.png | 7.81% | 1.56% | 0.00% |
| ru-upside-down.png | 0.46% | 0.46% | 76.26% |

Tesseract fast was the best speed/quality default on ordinary mixed text, whole-page rotation and columns. Rapid had complementary strengths on skew/perspective and tables; it had serious errors in whole-page rotation and column order. Tesseract best improved the table/noisy cases but cost more time and did not fix the skew. The optional selector is explicit: compare against the original; no engine is always correct. A conditional best-of-both picked using ground truth is not a real routing benchmark.

## Actual CLI speed and RAM

Two fresh process runs per sample with all models already local. Median wall-clock time; peak approximate summed RSS of the CLI and its child process tree, sampled every 15 ms (shared pages may be counted twice); all executions returned code 0, including OCR pages that returned a no-text warning. Different source-document geometry yields different memory and latency.

| Engine | Sample | Median wall s | Peak tree RSS MiB |
|---|---|---:|---:|
| Tesseract | native.pdf | 0.108 | 19.2 |
| Tesseract | scan.pdf | 1.091 | 184.3 |
| Tesseract | mixed.pdf | 0.920 | 184.6 |
| Tesseract | ru-clean.png | 0.594 | 89.3 |
| Tesseract | ru-skew12.png | 0.605 | 92.8 |
| Tesseract | ru-table.png | 0.470 | 89.4 |
| RapidOCR | native.pdf | 0.118 | 21.2 |
| RapidOCR | scan.pdf | 2.566 | 738.5 |
| RapidOCR | mixed.pdf | 2.119 | 736.0 |
| RapidOCR | ru-clean.png | 1.654 | 359.5 |
| RapidOCR | ru-skew12.png | 1.546 | 410.3 |
| RapidOCR | ru-table.png | 1.541 | 320.9 |

**Hardware recommendation (not a certified minimum):** ordinary modern 64-bit dual/quad-core PC, 2 GB free RAM for default CLI/headless usage; 4 GB total or more for a desktop OS and browser depending on their background use. Optional ONNX backend: 4 GB RAM or more headless, 8 GB recommended for comfortable desktop use; no NVIDIA GPU required. One document at a time; large-document limits and actual usage vary with page size, DPI and layout. The optional three model files total about 13 MB; Python/ONNX/OpenCV packages are additional. For future large VLMs treat GPU/CPU RAM as a separate benchmark rather than infer requirements from this result.

## Independent FIC document-format check

18 test inputs with reference text and two error states were exercised through the CLI; the initial FIC baseline before optional Rapid mode has exactly 0% CER on native PDF, DOCX (table), HTML and CP1251 TXT. Scanned PDF 2.73%; mixed native + scan PDF 1.24%; 90° 1.09%; 180° 0.46%. On 12° tilt the default returned no text and emitted a warning, and optional Rapid was able to read it. Corrupt PDF returned exit 2 with a useful error; whitespace-only text returned an explicit no-readable-text warning. Exact numbers may change due to preprocessing and later limited code changes; rerun the released CLI on this generated corpus before drawing broader conclusions.

Raw cross-check evidence is kept in `docs/evidence/`; the synthetic generator and benchmark commands are provided alongside it. No model weights, user content or historical notebook output is shipped. No claim is made for cursive handwriting, official seals, semantic accuracy of an LLM, photo OCR at population level, or perfect tables.
