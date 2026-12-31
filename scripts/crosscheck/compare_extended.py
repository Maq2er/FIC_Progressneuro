"""Summarize measured OCR, do not change recognized characters or reference order."""
import json,re,statistics
from pathlib import Path
refs=json.loads(Path('samples/references.json').read_text())
def distance(a,b):
    row=list(range(len(b)+1))
    for i,x in enumerate(a,1):
        nxt=[i]
        for j,y in enumerate(b,1):
            nxt.append(min(nxt[-1]+1,row[j]+1,row[j-1]+(x!=y)))
        row=nxt
    return row[-1]
def norm(v):return re.sub(r'\s+',' ',v).strip()
results=[]
for model,f in [('Tesseract 5.5 fast + OSD','tess-fast-extended.json'),('Tesseract 5.5 best + OSD','tess-best-extended.json'),('RapidOCR 3.10.1 PP-OCRv5 Cyrillic','rapid-results.json')]:
    data=json.loads(Path(f).read_text());rr=[]
    for t in data['results']:
        a,b=norm(refs[t['file']]),norm(t['text']);rr.append({'sample':t['file'],'cer':round(distance(a,b)/len(a)*100,2),'wer':round(distance(a.split(),b.split())/len(a.split())*100,2),'seconds':round(t['seconds'],3)})
    results.append({'model':model,'samples':rr,'median_seconds':statistics.median(x['seconds'] for x in rr),'mean_cer':statistics.mean(x['cer'] for x in rr),'mean_wer':statistics.mean(x['wer'] for x in rr),'max_rss_kb':data.get('max_child_rss_kb',data.get('max_rss_kb'))})
Path('ocr-comparison-extended.json').write_text(json.dumps(results,ensure_ascii=False,indent=2))
