import argparse,importlib.util,json,random,os
from pathlib import Path
from PIL import Image
from fic.scan import prepare_scan,_deps
from fic.ocr import OCR
from fic.models import Options
import fic.scan as scan
parser=argparse.ArgumentParser(description='Reproduce the second synthetic holdout; legacy rotation is simulated using scale=1.')
parser.add_argument('--out',type=Path,default=Path('.local/scan-holdout-32'))
parser.add_argument('--tessdata',default=os.environ.get('FIC_TEST_TESSDATA','.local/tessdata'))
args=parser.parse_args()
spec=importlib.util.spec_from_file_location('bench',Path(__file__).with_name('benchmark_scans.py'));bench=importlib.util.module_from_spec(spec);spec.loader.exec_module(bench)
folder=args.out;folder.mkdir(parents=True,exist_ok=True)
rng=random.Random(792354);fonts=bench.fonts();records=[]
for kind,count in [('clean',4),('combined',16),('skew',8),('perspective',4)]:
 for j in range(count):
  idx=1300+len(records)
  lang=['RU','MIX','RU','EN','RU'][j%5];template=bench.TEMPLATES[(j+2)%3]
  lines,fields=bench.content(rng,idx,lang,template)
  path=folder/f'{idx}-{kind}.{ "jpg" if kind=="combined" else "png"}'
  settings=bench.perturb(bench.render(lines,fonts[(j+1)%len(fonts)],template,rng),kind,rng,path)
  records.append({'image':path.name,'type':kind,'reference':'\n'.join(lines),'fields':fields,'settings':settings})
(folder/'manifest.json').write_text(json.dumps(records,ensure_ascii=False,indent=2))
cv2,np=_deps()
original_rotate=scan._rotate
def legacy_rotate(*a,scale=1,**kw):
 return original_rotate(*a,scale=1.0,**kw)
engine=OCR(Options(language='rus+eng',tessdata_dir=args.tessdata,psm=1))
result=[]
for r in records:
 with Image.open(folder/r['image']) as image:
  raw=engine.read(image,1)[0]
  scan._rotate=legacy_rotate
  try: old=prepare_scan(image)
  finally: scan._rotate=original_rotate
  old_data=engine.read(old.image,1)[0] if old.metadata['method']!='original' else raw
  new=prepare_scan(image)
  changed=(new.image.size!=old.image.size or new.image.tobytes()!=old.image.tobytes())
  new_data=engine.read(new.image,1)[0] if changed else old_data
  row={'type':r['type'],'image':r['image'],'metadata':new.metadata,'raw':bench.score(r,raw),'legacy':bench.score(r,old_data),'candidate':bench.score(r,new_data)}
  result.append(row)
  print(row['image'],new.metadata['method'],new.metadata['quality'].get('deskew_scale'),[row[k]['char_errors'] for k in ('raw','legacy','candidate')],flush=True)
(folder/'results.json').write_text(json.dumps(result,ensure_ascii=False,indent=2))
for kind in ['clean','combined','skew','perspective']:
 rows=[r for r in result if r['type']==kind]; print(kind, {k:sum(r[k]['char_errors'] for r in rows) for k in ['raw','legacy','candidate']})
