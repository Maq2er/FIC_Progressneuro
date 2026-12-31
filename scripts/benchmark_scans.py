#!/usr/bin/env python3
"""Deterministic local FIC scan benchmark (no real records or network), seed 20261231."""
from __future__ import annotations

import argparse
import concurrent.futures
import hashlib
import json
import os
import platform
import random
import re
import resource
import subprocess
import sys
import time
import unicodedata
from pathlib import Path
from statistics import median

from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont

SEED = 20261231
VERSION = 1
TYPES = (
    "clean", "page_on_background", "noise", "blur", "jpeg", "rotation_90",
    "rotation_180", "skew", "perspective", "low_resolution", "low_contrast", "combined"
)
FONT_ROOT = Path(os.environ.get("FIC_BENCH_FONT_DIR", "/usr/share/fonts/truetype"))
FONT_NAMES = (
    "dejavu/DejaVuSans.ttf", "liberation/LiberationSerif-Regular.ttf",
    "liberation/LiberationMono-Regular.ttf"
)
TEMPLATES = ("report", "receipt", "register")
RU_SUBJECTS = ["архивных материалов", "учебных образцов", "печатных форм",
               "условных поставок", "сводных таблиц", "внутренних заявок"]
EN_SUBJECTS = ["archive material", "training samples", "printed forms",
               "test supplies", "summary tables", "internal requests"]


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def fonts():
    paths = [FONT_ROOT / name for name in FONT_NAMES]
    if not all(p.is_file() for p in paths):
        raise SystemExit("Install DejaVu Sans and Liberation fonts or set FIC_BENCH_FONT_DIR.")
    return paths


def content(rng, index, language, template):
    # All fields are made before OCR; unique six-digit IDs and random dates/sums.
    fields = {
        "document_id": f"PN-{610000 + index}",
        "date": f"2026-{rng.randint(1,12):02d}-{rng.randint(1,28):02d}",
        "quantity": str(rng.randint(10,98)),
        "sum": f"{rng.randint(1000,89999)}{'.' if language=='EN' else ','}{rng.randint(0,99):02d}",
    }
    ru = language == "RU"
    mixed = language == "MIX"
    noun_index = rng.randrange(len(RU_SUBJECTS))
    if ru or mixed:
        heading = {"report": "Отчёт о проверке", "receipt": "Учебный счёт", "register": "Журнал учёта"}[template]
        labels = ["Номер", "Дата", "Количество", "Сумма"]
        paragraph = [
            f"Проведена проверка {RU_SUBJECTS[noun_index]}.",
            "Все записи подготовлены для учебного примера.",
            "Результат сверки отмечен в сводном листе.",
            "Материал не содержит сведений о реальных лицах.",
        ]
        if mixed:
            heading += " / Test"
            labels = ["Номер / ID", "Дата / Date", "Количество / Qty", "Сумма / Total"]
            paragraph[1] = "Training record. All amounts are fictional."
            paragraph[3] = "Проверка completed. Status: accepted."
    else:
        heading = {"report": "Review report", "receipt": "Training invoice", "register": "Record register"}[template]
        labels = ["ID", "Date", "Quantity", "Total"]
        paragraph = [
            f"Review of {EN_SUBJECTS[noun_index]} completed.",
            "All records were prepared as training examples.",
            "The review result appears in the summary sheet.",
            "The material contains no actual personal records.",
        ]
    values = list(fields.values())
    separator = "  " if template == "register" else ": "
    rows = [label+separator+value for label, value in zip(labels, values)]
    if template == "report":
        lines = [heading, *paragraph[:2], *rows, *paragraph[2:]]
    elif template == "receipt":
        lines = [heading, *rows, *paragraph]
    else:
        lines = [heading, paragraph[0], *rows, *paragraph[1:]]
    return lines, fields


def render(lines, fontpath, template, rng):
    W, H = 1320, 1000
    img = Image.new("L", (W, H), 249)
    d = ImageDraw.Draw(img)
    x, y = 110, 125
    for i, line in enumerate(lines):
        size = (41 if i == 0 else (31 if template=="receipt" else 29))
        font = ImageFont.truetype(str(fontpath), size)
        if d.textlength(line, font=font) > W-2*x:
            raise ValueError(f"line too wide: {line}")
        d.text((x, y), line, font=font, fill=18)
        y += (77 if i == 0 else 61)
    if template == "receipt":
        d.line((x, 178, W-x,178), fill=185, width=2)
    return img


def jpeg(img, quality, path):
    img.save(path, format="JPEG", quality=quality, optimize=False)


def perturb(img, kind, rng, path):
    W,H=img.size
    settings={}
    if kind == "page_on_background":
        canvas=Image.new("L",(W+250,H+180),rng.randint(100,155))
        d=ImageDraw.Draw(canvas)
        for y in range(canvas.height):
            c=min(179,max(75,130+int(24*y/canvas.height)+rng.randint(-5,5)))
            d.line((0,y,canvas.width,y), fill=c)
        shadow=Image.new("L",canvas.size,0)
        ImageDraw.Draw(shadow).rectangle((130,95,130+W,95+H), fill=85)
        canvas=ImageChops.subtract(canvas,shadow.filter(ImageFilter.GaussianBlur(12)))
        canvas.paste(img,(115,72))
        img=canvas
        settings={"margin":[115,72],"background":"synthetic gradient and shadow"}
    elif kind=="noise":
        seed=rng.getrandbits(64)
        prng=random.Random(seed)
        noise=Image.frombytes("L",img.size,prng.randbytes(W*H)).point(lambda p: 128+round((p-128)*.32))
        img=ImageChops.add(img,noise,scale=1,offset=-128)
        settings={"noise_seed":seed,"uniform_delta_approx":41}
    elif kind=="blur":
        radius=rng.uniform(1.2,2.1);img=img.filter(ImageFilter.GaussianBlur(radius));settings={"radius":radius}
    elif kind=="jpeg":
        quality=rng.randint(15,35);settings={"quality":quality};jpeg(img,quality,path);return settings
    elif kind=="rotation_90":
        rot=rng.choice([90,-90]);img=img.rotate(rot,expand=True,fillcolor=249);settings={"degrees":rot}
    elif kind=="rotation_180":
        img=img.transpose(Image.Transpose.ROTATE_180);settings={"degrees":180}
    elif kind=="skew":
        deg=rng.choice([-1,1])*rng.uniform(2.5,6.0);img=img.rotate(deg,expand=True,resample=Image.Resampling.BICUBIC,fillcolor=249);settings={"degrees":deg}
    elif kind=="perspective":
        # Inverse homography, modest random projective foreshortening. Original
        # margins were sized to keep all text within this transformed raster.
        projective=rng.uniform(.000075,.00014)
        coeff=[1.0, rng.uniform(-.11,-.06), 24, rng.uniform(.04,.085), 1.05, 0, projective, rng.uniform(-.00006,-.000025)]
        img=img.transform((W,H),Image.Transform.PERSPECTIVE,coeff,resample=Image.Resampling.BICUBIC,fillcolor=180)
        settings={"inverse_homography":coeff}
    elif kind=="low_resolution":
        factor=rng.uniform(.34,.48);img=img.resize((round(W*factor),round(H*factor)),Image.Resampling.LANCZOS);settings={"scale":factor}
    elif kind=="low_contrast":
        a,b=rng.randint(125,155),rng.randint(190,213);img=img.point(lambda p:a+round((b-a)*p/255));settings={"gray_min":a,"gray_max":b}
    elif kind=="combined":
        factor=rng.uniform(.48,.65);degree=rng.choice([-1,1])*rng.uniform(3.0,5.5)
        img=img.resize((round(W*factor),round(H*factor)),Image.Resampling.LANCZOS)
        img=img.rotate(degree,expand=True,resample=Image.Resampling.BICUBIC,fillcolor=249)
        img=img.filter(ImageFilter.GaussianBlur(.8));settings={"scale":factor,"degrees":degree,"blur":.8,"jpeg_quality":30}
        jpeg(img,30,path);return settings
    img.save(path,format="PNG")
    return settings


def fixtures(directory, seed):
    directory.mkdir(parents=True,exist_ok=True)
    records=[]
    paths=fonts()
    rng=random.Random(seed)
    for kind in TYPES:
        # Fixed, stratified language allocation: 8 RU, 1 EN, 1 mixed per type.
        assignments=["RU"]*8+["EN","MIX"];rng.shuffle(assignments)
        for j,lang in enumerate(assignments):
            i=len(records);template=TEMPLATES[(i+ j//3)%len(TEMPLATES)]
            font=paths[(i+j)%len(paths)]
            lines,fields=content(rng,i,lang,template)
            suffix="jpg" if kind in ("jpeg","combined") else "png"
            name=f"{i:03d}-{kind}-{lang.lower()}.{suffix}"
            path=directory/name
            settings=perturb(render(lines,font,template,rng),kind,rng,path)
            records.append({"id":i,"image":name,"sha256":sha(path),"type":kind,"language":lang,
                            "template":template,"font":font.name,"settings":settings,
                            "reference":"\n".join(lines),"fields":fields,"dimensions":list(Image.open(path).size)})
    manifest={"version":VERSION,"seed":seed,"fonts":{p.name:sha(p) for p in paths},
              "count":len(records),"fixtures":records}
    (directory/"manifest.json").write_text(json.dumps(manifest,ensure_ascii=False,indent=2)+"\n")
    return manifest


def normalize(text):
    return " ".join(unicodedata.normalize("NFC",text).split())


def distance(a,b):
    if len(a)<len(b):a,b=b,a
    prev=list(range(len(b)+1))
    for i,c in enumerate(a,1):
        row=[i]
        for j,d in enumerate(b,1):
            row.append(min(row[-1]+1,prev[j]+1,prev[j-1]+(c!=d)))
        prev=row
    return prev[-1]


def score(record,text):
    gold,pred=normalize(record["reference"]),normalize(text)
    fields={key:bool(re.search(r"(?<![\w.,-])"+re.escape(value)+r"(?![\w.,-])",pred))
            for key,value in record["fields"].items()}
    return {"char_errors":distance(gold,pred),"chars":len(gold),
            "word_errors":distance(gold.split(),pred.split()),"words":len(gold.split()),
            "exact_fields":fields,"empty":not bool(pred)}


def worker(args):
    from fic.ocr import OCR
    from fic.models import Options
    from PIL import Image
    image=Image.open(args.worker)
    image.load()
    start=time.perf_counter()
    meta={}
    try:
        if args.mode=="scan":
            # Use the product module's actual prepared image; no fallback to baseline
            # masquerading as a scan run.
            from fic.scan import prepare_scan
            prepared=prepare_scan(image,mode="auto",corners=None,max_pixels=25_000_000)
            image=prepared.image
            meta=prepared.metadata
        text,blocks,_=OCR(Options(language="rus+eng",tessdata_dir=str(args.tessdata),psm=args.psm)).read(image,1)
        error=None
    except Exception as exc:
        text="";error=f"{type(exc).__name__}: {exc}"
    print(json.dumps({"text":text,"error":error,"seconds":time.perf_counter()-start,
                      "peak_process_rss_mib":resource.getrusage(resource.RUSAGE_SELF).ru_maxrss/1024,
                      "peak_child_rss_mib":resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss/1024,
                      "scan_metadata":meta},ensure_ascii=False))


def evaluate_row(record,args):
    cmd=[sys.executable,str(Path(__file__).resolve()),"--worker",str(args.fixtures/record["image"]),
         "--tessdata",str(args.tessdata),"--mode",args.mode,"--psm",str(args.psm)]
    start=time.perf_counter()
    try:
        p=subprocess.run(cmd,capture_output=True,text=True,timeout=140)
        if p.returncode:
            raise RuntimeError(f"worker exit {p.returncode}: {p.stderr[-1000:]}")
        outcome=json.loads(p.stdout)
    except (subprocess.TimeoutExpired, RuntimeError, json.JSONDecodeError) as exc:
        # A failed or timed-out image remains in every denominator.
        outcome={"text":"","error":f"{type(exc).__name__}: {exc}",
                 "seconds":None,"peak_process_rss_mib":None,"peak_child_rss_mib":None}
    outcome["wall_seconds"]=time.perf_counter()-start
    return {**record,**outcome,**score(record,outcome["text"])}


def summarize(rows):
    n=len(rows)
    total=sum(x["chars"] for x in rows);words=sum(x["words"] for x in rows)
    fields=[b for x in rows for b in x["exact_fields"].values()]
    time=[x["seconds"] for x in rows if x["seconds"] is not None]
    def details(key):
        vals=[x[key] for x in rows if x[key] is not None];return round(max(vals),3) if vals else None
    return {"n":n,"cer":sum(x["char_errors"] for x in rows)/total,
            "wer":sum(x["word_errors"] for x in rows)/words,
            "field_exact":sum(fields)/len(fields),"field_counts":{k:sum(x["exact_fields"][k] for x in rows) for k in rows[0]["fields"]},
            "all_fields_exact":sum(all(x["exact_fields"].values()) for x in rows)/n,
            "empty":sum(x["empty"] for x in rows),"errors":sum(bool(x["error"]) for x in rows),
            "seconds_median":median(time) if time else None,
            "seconds_p95":sorted(time)[max(0,(len(time)*95+99)//100-1)] if time else None,
            "rss_process_max_mib":details("peak_process_rss_mib"),"rss_child_max_mib":details("peak_child_rss_mib")}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mode",choices=("baseline","scan"),default="baseline")
    parser.add_argument("--fixtures",type=Path,default=Path(".local/scan-bench"))
    parser.add_argument("--out",type=Path,default=Path("docs/evidence/scan-baseline.json"))
    parser.add_argument("--seed",type=int,default=SEED)
    parser.add_argument("--tessdata",type=Path,default=Path(os.environ.get("FIC_TEST_TESSDATA",".local/tessdata")))
    parser.add_argument("--psm",type=int,default=1)
    parser.add_argument("--jobs",type=int,default=2)
    parser.add_argument("--generate-only",action="store_true")
    parser.add_argument("--worker",type=Path,help=argparse.SUPPRESS)
    args=parser.parse_args()
    args.tessdata=args.tessdata.resolve()
    if args.worker:worker(args);return
    if args.jobs<1:parser.error("--jobs must be positive")
    manifest_path=args.fixtures/"manifest.json"
    manifest=json.loads(manifest_path.read_text()) if manifest_path.exists() else fixtures(args.fixtures,args.seed)
    if manifest["seed"]!=args.seed or manifest["version"]!=VERSION:parser.error("Fixture manifest seed/version mismatch")
    records=manifest["fixtures"]
    if len(records)!=120 or len({r["sha256"] for r in records})!=120:
        parser.error("Expected 120 uniquely hashed fixtures")
    for row in records:
        if sha(args.fixtures/row["image"])!=row["sha256"]:parser.error("Fixture hash mismatch: "+row["image"])
    print(f"Fixture manifest: {sha(manifest_path)}; images: {len(manifest['fixtures'])}",flush=True)
    if args.generate_only:return
    if args.mode=="scan":
        from fic.scan import prepare_scan  # fail fast if scanner is missing
        assert callable(prepare_scan)
    models={name:sha(args.tessdata/(name+".traineddata")) for name in ["rus","eng","osd"]}
    version=subprocess.check_output(["tesseract","--version"],text=True).splitlines()[0]
    start=time.perf_counter()
    rows=[]
    with concurrent.futures.ThreadPoolExecutor(max_workers=args.jobs) as ex:
        for i,row in enumerate(ex.map(lambda r:evaluate_row(r,args),manifest["fixtures"]),1):
            rows.append(row)
            print(f"{i:03}/{len(manifest['fixtures'])}: {row['image']} CER={row['char_errors']/row['chars']:.1%} fields={sum(row['exact_fields'].values())}/4 error={row['error'] or '-'}",flush=True)
    result={"mode":args.mode,"seed":args.seed,"manifest_sha256":sha(manifest_path),"models_sha256":models,
            "tesseract":version,"psm":args.psm,"dpi":300,"language":"rus+eng","jobs":args.jobs,
            "platform":platform.platform(),"python":platform.python_version(),"total_wall_seconds":time.perf_counter()-start,
            "overall":summarize(rows),"by_type":{k:summarize([r for r in rows if r["type"]==k]) for k in TYPES},
            "by_language":{k:summarize([r for r in rows if r["language"]==k]) for k in ("RU","EN","MIX")},
            "by_template":{k:summarize([r for r in rows if r["template"]==k]) for k in TEMPLATES},
            "rows":rows}
    args.out.parent.mkdir(parents=True,exist_ok=True)
    args.out.write_text(json.dumps(result,ensure_ascii=False,indent=2)+"\n")
    print(json.dumps(result["overall"],ensure_ascii=False,indent=2),flush=True)

if __name__=="__main__":main()
