from pathlib import Path
from rapidocr import EngineType,LangDet,LangRec,ModelType,OCRVersion,RapidOCR
import time,json,resource
root=Path('rapid-models').resolve();root.mkdir(exist_ok=True)
params={'Global.model_root_dir':str(root),'Global.log_level':'warning','EngineConfig.onnxruntime.intra_op_num_threads':2, 'EngineConfig.onnxruntime.inter_op_num_threads':1, 'Det.engine_type':EngineType.ONNXRUNTIME,'Det.lang_type':LangDet.MULTI,'Det.model_type':ModelType.MOBILE,'Det.ocr_version':OCRVersion.PPOCRV5,'Rec.engine_type':EngineType.ONNXRUNTIME,'Rec.lang_type':LangRec.CYRILLIC,'Rec.model_type':ModelType.MOBILE,'Rec.ocr_version':OCRVersion.PPOCRV5}
a=time.perf_counter();engine=RapidOCR(params=params);init=time.perf_counter()-a; print('init_seconds',init,flush=True); warmstart=time.perf_counter();engine(str(Path('samples/en-clean.png')));print('warmup_seconds',time.perf_counter()-warmstart,flush=True)
results=[]
for p in sorted(Path('samples').iterdir()):
 if p.suffix.lower() not in {'.png','.jpg'}:continue
 start=time.perf_counter();o=engine(str(p));duration=time.perf_counter()-start;start=time.perf_counter();o=engine(str(p));duration=(duration+time.perf_counter()-start)/2
 boxes=[]
 for b,t,s in zip(o.boxes if o.boxes is not None else [],o.txts or [],o.scores or []):boxes.append({'box':b.tolist(),'text':t,'score':float(s)})
 result={'file':p.name,'seconds':duration,'text':'\n'.join(x['text'] for x in boxes),'boxes':boxes};results.append(result);print(p.name,duration,result['text'],flush=True)
Path('rapid-results.json').write_text(json.dumps({'initialization_seconds':init,'max_rss_kb':resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,'results':results},ensure_ascii=False,indent=2))
