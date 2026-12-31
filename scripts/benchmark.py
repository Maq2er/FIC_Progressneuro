#!/usr/bin/env python3
"""Generate and benchmark deterministic synthetic RU/EN input with real OCR.

Every input is generated. Nothing is downloaded or uploaded, no mocked OCR.
Run with: FIC_TEST_TESSDATA=/path/tessdata PYTHONPATH=src python scripts/benchmark.py --out .local/benchmark
"""
import argparse
import json
import os
import platform
import random
import resource
import subprocess
import sys
import time
import unicodedata
from pathlib import Path

from fic import Options, extract

FONT = os.environ.get("FIC_TEST_FONT", "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf")
LANG = os.environ.get("FIC_TEST_LANG", "rus+eng")
TESSDATA = os.environ.get("FIC_TEST_TESSDATA")

RU = """Тестовый документ 2026
Отчёт по выполненным задачам.
Проверено 45 записей, ошибок нет.
Срок подготовки: 15 января.
Итог: материалы приняты."""
EN = """Test document 2026
Monthly operations report.
Reviewed 45 records with no errors.
Delivery date: 15 January.
Result: documents accepted."""
MIXED = """Счёт / Invoice 2026
Материал / Item: paper A4
Количество / Quantity: 45
Сумма / Total: 12500 RUB
Статус / Status: approved"""

def create_image(text, foreground=20, background=250):
    from PIL import Image, ImageDraw, ImageFont
    img = Image.new("L", (1700, 900), background)
    draw = ImageDraw.Draw(img)
    draw.multiline_text((95, 100), text, font=ImageFont.truetype(FONT, 48),
                        fill=foreground, spacing=28)
    return img

def make_inputs(out):
    from PIL import Image, ImageFilter
    from reportlab.pdfgen import canvas
    from reportlab.lib.utils import ImageReader
    from docx import Document as Word
    fixtures = []
    def add(name, image, reference, **kwargs):
        path = out / name
        image.save(path, **kwargs)
        fixtures.append((path, [reference]))
    add("clean-ru.png", create_image(RU), RU)
    add("clean-en.png", create_image(EN), EN)
    add("mixed-ru-en.png", create_image(MIXED), MIXED)
    rng = random.Random(2026)
    noisy = create_image(RU).filter(ImageFilter.GaussianBlur(radius=0.8))
    noisy.putdata([max(0, min(255, px + rng.randint(-22, 22))) for px in (noisy.get_flattened_data() if hasattr(noisy, "get_flattened_data") else noisy.getdata())])
    add("noisy-ru.jpg", noisy, RU, quality=48)
    add("low-contrast-en.png", create_image(EN, foreground=175, background=219), EN)
    add("rotated-ru.png", create_image(RU).transpose(Image.Transpose.ROTATE_90), RU)
    difficult = create_image(MIXED, foreground=55, background=225).resize((680,360), Image.Resampling.LANCZOS)
    difficult = difficult.rotate(4, resample=Image.Resampling.BICUBIC, expand=True, fillcolor=225)
    difficult = difficult.filter(ImageFilter.GaussianBlur(radius=1.05))
    add("small-skewed-mixed.jpg", difficult, MIXED, quality=30)
    pdf_file = out / "mixed.pdf"
    pdf = canvas.Canvas(str(pdf_file), pagesize=(600, 800))
    pdf.drawString(40, 750, "Native PDF page 1")
    pdf.showPage()
    pdf.drawImage(ImageReader(create_image(MIXED)), 25, 300, width=550, height=550*900/1700)
    pdf.save()
    fixtures.append((pdf_file, ["Native PDF page 1", MIXED]))
    txt = out / "native.txt"
    txt.write_text(RU, encoding="utf-8")
    fixtures.append((txt, [RU]))
    html = out / "native.html"
    html.write_text("<h1>Test document 2026</h1><p>Monthly operations report.</p>", encoding="utf-8")
    fixtures.append((html, ["Test document 2026 Monthly operations report."]))
    word = Word()
    word.add_heading("Документ", level=1)
    table = word.add_table(rows=2, cols=2)
    for i, row in enumerate([["Наименование", "Количество"], ["Бумага", "45"]]):
        for j, value in enumerate(row):
            table.cell(i, j).text = value
    docx = out / "native.docx"
    word.save(docx)
    fixtures.append((docx, ["Документ Наименование Количество Бумага 45"]))
    return fixtures

def normalize(text):
    return " ".join(unicodedata.normalize("NFC", text).split())

def distance(left, right):
    previous = list(range(len(right)+1))
    for i, char in enumerate(left, 1):
        current = [i]
        for j, other in enumerate(right, 1):
            current.append(min(current[-1]+1, previous[j]+1, previous[j-1]+(char!=other)))
        previous = current
    return previous[-1]

def rates(reference, recognized):
    ref = normalize(reference)
    pred = normalize(recognized)
    return {"cer": distance(ref, pred)/max(1,len(ref)),
            "wer": distance(ref.split(), pred.split())/max(1,len(ref.split())),
            "reference_chars":len(ref), "reference_words":len(ref.split())}

def worker(path, psm, ocr, models_dir):
    backend = None
    if ocr == "rapidocr":
        from fic.rapid import Rapid
        backend = Rapid(models_dir)
    start = time.perf_counter()
    doc=extract(path,Options(language=LANG,tessdata_dir=TESSDATA,psm=psm),backend=backend)
    elapsed = time.perf_counter()-start
    # Linux ru_maxrss: KiB. Parent and max reaped child measured separately.
    print(json.dumps({"extract_seconds":elapsed,
                      "peak_python_rss_mib": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss/1024,
                      "peak_ocr_child_rss_mib":resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss/1024,
                      "pages":[{"source":p.source,"text":p.text} for p in doc.pages]}))

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--out",type=Path,default=Path(".local/benchmark"))
    parser.add_argument("--psm",type=int,default=1)
    parser.add_argument("--worker",type=Path)
    parser.add_argument("--ocr", choices=("tesseract","rapidocr"), default="tesseract")
    parser.add_argument("--models-dir", type=Path)
    args=parser.parse_args()
    if args.ocr=="rapidocr" and not args.models_dir:
        parser.error("--ocr rapidocr requires --models-dir")
    if args.worker:
        worker(args.worker,args.psm,args.ocr,args.models_dir)
        return
    args.out.mkdir(parents=True,exist_ok=True)
    records=[]
    for path, refs in make_inputs(args.out):
        start=time.perf_counter()
        command=[sys.executable,__file__,"--worker",str(path),"--psm",str(args.psm),"--ocr",args.ocr]
        if args.models_dir:
            command.extend(["--models-dir",str(args.models_dir)])
        proc=subprocess.run(command,capture_output=True,text=True,check=True)
        record=json.loads(proc.stdout)
        record["wall_seconds"]=time.perf_counter()-start
        record["fixture"]=path.name
        assert len(refs)==len(record["pages"])
        for page,reference in zip(record["pages"],refs):
            page.update(rates(reference,page["text"]))
            page["reference"]=reference
        records.append(record)
        print(f'{path.name}: {record["extract_seconds"]:.3f}s  CER {max(p["cer"] for p in record["pages"]):.2%}',flush=True)
    from importlib.metadata import version
    cpu = platform.processor()
    if not cpu and Path("/proc/cpuinfo").exists():
        cpu = next((line.split(":",1)[1].strip() for line in Path("/proc/cpuinfo").read_text().splitlines() if line.startswith("model name")), "unknown")
    ocr_pages=[p for record in records for p in record["pages"] if p["source"]=="ocr"]
    result={"environment":{"python":platform.python_version(),"machine":platform.machine(),
                          "os":platform.system(),"cpu":cpu,"logical_cpus":os.cpu_count(),
                          "tesseract":subprocess.run(["tesseract","--version"],capture_output=True,text=True,check=True).stdout.splitlines()[0],
                          "pillow":version("Pillow"),"pypdfium2":version("pypdfium2"),
                          "python_docx":version("python-docx"),"language":LANG,"psm":args.psm,"backend":args.ocr,
                          **({"rapidocr":version("rapidocr"), "onnxruntime":version("onnxruntime")} if args.ocr=="rapidocr" else {})},
            "ocr_macro_average":{"cer":sum(p["cer"] for p in ocr_pages)/len(ocr_pages),
                                 "wer":sum(p["wer"] for p in ocr_pages)/len(ocr_pages),
                                 "pages":len(ocr_pages)},
            "fixtures":records}
    (args.out/"results.json").write_text(json.dumps(result,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")

if __name__=="__main__":
    main()
