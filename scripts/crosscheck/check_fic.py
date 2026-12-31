import json,subprocess,sys,os,re,time,statistics
from pathlib import Path
refs=json.loads(Path('samples/references.json').read_text());root=Path(__file__).resolve().parents[2] / 'src';env={**os.environ,'PYTHONPATH':str(root)}
def dist(a,b):
 row=list(range(len(b)+1))
 for i,x in enumerate(a,1):
  nxt=[i]
  for j,y in enumerate(b,1):nxt.append(min(nxt[-1]+1,row[j]+1,row[j-1]+(x!=y)))
  row=nxt
 return row[-1]
def norm(v):return re.sub(r'\s+',' ',v).strip()
results=[]
for f,ref in refs.items():
 args=[sys.executable,'-m','fic',str(Path('samples')/f),'--tessdata-dir',str(Path('tessdata').resolve())]
 if f=='legacy.txt':args+=['--encoding','cp1251']
 start=time.perf_counter();p=subprocess.run(args,capture_output=True,text=True,env=env,timeout=90);duration=time.perf_counter()-start
 if p.returncode:result={'file':f,'exit':p.returncode,'error':p.stderr,'seconds':duration}
 else:
  d=json.loads(p.stdout);txt='\n'.join(x['text'] for x in d['pages']);a,b=norm(ref),norm(txt);result={'file':f,'exit':0,'seconds':duration,'cer':round(dist(a,b)/len(a)*100,2),'wer':round(dist(a.split(),b.split())/len(a.split())*100,2),'sources':[x['source'] for x in d['pages']],'text':txt,'warnings':[x['warnings'] for x in d['pages']]};Path('fic-out').mkdir(exist_ok=True);Path('fic-out',f+'.json').write_text(p.stdout)
 results.append(result);print(result['file'],result['exit'],result.get('cer'),round(duration,3),result.get('sources'),result.get('warnings'),flush=True)
for f in ['bad.pdf','empty.txt']:
 p=subprocess.run([sys.executable,'-m','fic',str(Path('samples')/f),'--tessdata-dir',str(Path('tessdata').resolve())],capture_output=True,text=True,env=env,timeout=20);results.append({'file':f,'exit':p.returncode,'stderr':p.stderr,'stdout':p.stdout});print(f,'exit',p.returncode,p.stderr[:100],flush=True)
Path('fic-independent-results.json').write_text(json.dumps(results,ensure_ascii=False,indent=2))
