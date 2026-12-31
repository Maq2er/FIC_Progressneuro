import json,sys,subprocess,os,time,psutil,statistics
from pathlib import Path
root=Path(__file__).resolve().parents[2] / 'src';env={**os.environ,'PYTHONPATH':str(root)}
rows=[]
for model,exe,extra in [('Tesseract',sys.executable,[]),('RapidOCR',str(Path('rapid-env/bin/python').absolute()),['--ocr','rapidocr','--rapid-models-dir',str(Path('rapid-models').resolve())])]:
 for f in ['native.pdf','scan.pdf','mixed.pdf','ru-clean.png','ru-skew12.png','ru-table.png']:
  rr=[]
  for _ in range(2):
   args=[exe,'-m','fic',str(Path('samples')/f),'--tessdata-dir',str(Path('tessdata').resolve()),*extra];t=time.perf_counter();p=subprocess.Popen(args,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,env=env);pr=psutil.Process(p.pid);peak=0
   while p.poll() is None:
    try:
     tree=[pr]+pr.children(recursive=True);v=0
     for x in tree:
      try:v+=x.memory_info().rss
      except (psutil.NoSuchProcess,psutil.AccessDenied):pass
     peak=max(peak,v)
    except (psutil.NoSuchProcess,psutil.AccessDenied):pass
    time.sleep(.015)
   rr.append((time.perf_counter()-t,peak/1024/1024,p.returncode))
  row={'model':model,'file':f,'median_seconds':statistics.median(x[0] for x in rr),'peak_tree_mib':max(x[1] for x in rr),'codes':[x[2] for x in rr]};rows.append(row);print(row,flush=True)
Path('memory-results.json').write_text(json.dumps(rows,ensure_ascii=False,indent=2))
