import json,subprocess,time,statistics,os
from pathlib import Path
from resource import getrusage,RUSAGE_CHILDREN
for label,directory in [('fast','tessdata'),('best','tessbest')]:
 res=[]
 for p in sorted(Path('samples').iterdir()):
  if p.suffix.lower() not in {'.png','.jpg'}:continue
  samples=[];last=None
  for _ in range(2):
   t=time.perf_counter();r=subprocess.run(['tesseract',str(p),'stdout','--tessdata-dir',str(Path(directory).resolve()),'-l','rus+eng','--oem','1','--psm','1'],capture_output=True,text=True,env={**os.environ,'OMP_THREAD_LIMIT':'2'},timeout=30);samples.append(time.perf_counter()-t);last=r
  x={'file':p.name,'psm':'1','seconds':statistics.median(samples),'text':last.stdout,'returncode':last.returncode};res.append(x);print(label,p.name,round(x['seconds'],3),repr(x['text'][:80]),flush=True)
 Path(f'tess-{label}-extended.json').write_text(json.dumps({'max_child_rss_kb':getrusage(RUSAGE_CHILDREN).ru_maxrss,'results':res},ensure_ascii=False,indent=2))
