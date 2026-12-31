"""Run native Android UI acceptance on a booted emulator. Requires adb; no network."""
import pathlib, subprocess, sys, time, xml.etree.ElementTree as ET, re, json
adb, outdir, fixture=sys.argv[1:4]; out=pathlib.Path(outdir); out.mkdir(exist_ok=True)
serial='emulator-5556'; pkg='ru.progressneuro.fic.mobile'; activity=pkg+'/.MainActivity'
def a(*args,timeout=60,check=True):
    return subprocess.run([adb,'-s',serial,*args],stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=timeout,check=check)
def sh(*args,timeout=60,check=True):
    return a('shell',*args,timeout=timeout,check=check).stdout.decode(errors='replace')
def wait_for(fn, timeout=100, interval=2):
    stop=time.monotonic()+timeout
    while time.monotonic()<stop:
        try:
            value=fn()
            if value:return value
        except (subprocess.SubprocessError,ET.ParseError):pass
        time.sleep(interval)
    raise AssertionError('condition timeout')
def ui():
    sh('uiautomator','dump','/sdcard/fic-ui.xml',timeout=40)
    return ET.fromstring(sh('cat','/sdcard/fic-ui.xml'))
def node(text,partial=False):
    for el in ui().iter('node'):
        values=(el.get('text',''),el.get('content-desc',''))
        if any(text in v if partial else text==v for v in values):return el
def tap(el):
    x1,y1,x2,y2=map(int,re.findall(r'\d+',el.attrib['bounds']));sh('input','tap',str((x1+x2)//2),str((y1+y2)//2));time.sleep(1)
def click(text,partial=False):tap(wait_for(lambda:node(text,partial),60))
def screenshot(name):
    (out/(name+'.png')).write_bytes(a('exec-out','screencap','-p',timeout=40).stdout)
    (out/(name+'.xml')).write_text(ET.tostring(ui(),encoding='unicode'),encoding='utf-8')
def swipe(up=True):
    size=sh('wm','size');w,h=map(int,re.findall(r'(?:Override|Physical) size: (\d+)x(\d+)',size)[-1]);sh('input','swipe',str(w//2),str(int(h*(.8 if up else .25))),str(w//2),str(int(h*(.25 if up else .8))),'450');time.sleep(1)
def find_scrolling(text,partial=False):
    for _ in range(10):
        el=node(text,partial)
        if el:return el
        swipe()
    raise AssertionError('not visible: '+text)
def assert_bounds(root,w,h):
    seen=0
    for el in root.iter('node'):
        if el.get('package')!=pkg: continue
        coords=list(map(int,re.findall(r'\d+',el.get('bounds',''))))
        if len(coords)!=4:continue
        x1,y1,x2,y2=coords
        assert 0<=x1<=x2<=w and 0<=y1<=y2<=h,(el.get('text'),coords,w,h)
        seen+=1
    assert seen>5
proof=[]
try:
    # Compact, standard, tablet and landscape widths; independent of physical device claims.
    for name,w,h,dpi in [('compact',640,1200,320),('standard',786,1580,320),('tablet',1536,2048,320),('landscape',1600,800,320)]:
        sh('wm','size',f'{w}x{h}');sh('wm','density',str(dpi));sh('am','force-stop',pkg);sh('am','start','-n',activity)
        wait_for(lambda:node('Из галереи'),80);root=ui();assert_bounds(root,w,h)
        for text in ['Камера','Из галереи']:
            assert any(n.get('text')==text and n.get('enabled')=='true' for n in root.iter('node'))
        screenshot('start-'+name);proof.append({'profile':name,'width_dp':w*160//dpi,'height_dp':h*160//dpi,'initial':True})
    sh('wm','size','786x1580');sh('wm','density','320');sh('am','force-stop',pkg);sh('am','start','-n',activity)
    a('push',fixture,'/sdcard/Download/fic-sample.png',timeout=60)
    sh('am','broadcast','-a','android.intent.action.MEDIA_SCANNER_SCAN_FILE','-d','file:///sdcard/Download/fic-sample.png',check=False)
    click('Из галереи')
    time.sleep(3)
    # DocumentsUI: Downloads may be in the navigation drawer.
    el=node('fic-sample.png',True)
    if el is None:
        d=next((x for x in ui().iter('node') if 'Show roots' in x.get('content-desc','') or 'Open navigation drawer' in x.get('content-desc','')),None)
        if d is not None:tap(d)
        down=node('Downloads') or node('Download')
        if down is not None:tap(down)
        else:
            d=node('Downloads',True)
            if d is not None:tap(d)
    el=wait_for(lambda:node('fic-sample.png',True),60);tap(el)
    # Some selection modes require confirmation.
    for text in ('Open','Select','Done'):
        el=node(text)
        if el is not None:tap(el);break
    wait_for(lambda:node('Страница 1 из 1'),120);screenshot('import-standard')
    tap(find_scrolling('Распознать текст'))
    wait_for(lambda:node('Оценка уверенности движка:',True),240)
    root=ui()
    texts=[n.get('text','') for n in root.iter('node') if n.get('class')=='android.widget.EditText']
    assert any(re.search('[А-Яа-яЁё]{4,}',t) for t in texts),texts
    screenshot('ocr-standard');proof.append({'offline_ocr_cyrillic':True,'pages':1})
    # Verify session survives stop/start and layout when resized.
    sh('am','force-stop',pkg);sh('am','start','-n',activity);wait_for(lambda:node('Страница 1 из 1'),60)
    for name,w,h,dpi in [('compact',640,1200,320),('tablet',1536,2048,320),('landscape',1600,800,320)]:
        sh('wm','size',f'{w}x{h}');sh('wm','density',str(dpi));time.sleep(3)
        screenshot('document-'+name);proof.append({'profile':name,'document_session':True})
    # No crash in actual application process.
    errors=sh('logcat','-d','-s','AndroidRuntime:E',timeout=40)
    assert 'FATAL EXCEPTION' not in errors or pkg not in errors,errors[-2500:]
    (out/'results.json').write_text(json.dumps(proof,ensure_ascii=False,indent=2))
    print(json.dumps(proof,ensure_ascii=False))
finally:
    sh('wm','size','reset',check=False);sh('wm','density','reset',check=False)
