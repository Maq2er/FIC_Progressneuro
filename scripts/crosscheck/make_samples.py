from pathlib import Path
from PIL import Image,ImageDraw,ImageFont,ImageFilter
from reportlab.pdfgen import canvas
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfbase import pdfmetrics
from pypdf import PdfWriter
from docx import Document
import numpy as np,json
P=Path('samples');P.mkdir(exist_ok=True)
font='/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf'; serif='/usr/share/fonts/truetype/dejavu/DejaVuSerif.ttf';bold='/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf'
ru=['ТРЕБОВАНИЯ К ПАРТИИ','Склад № 7. Отчёт за декабрь 2026 г.','Получено 128 единиц, остаток 43 единицы.','Маркировка: АБ-204, температура +16 °C.','Сумма: 12 345,67 руб. Проверено 31.12.2026.','Передача следующей смене после сверки.']
en=['QUALITY CONTROL','Batch BR-17 / 2026-12-31','Received 128 units; 43 units remain.','Temperature +16 °C; limit 21 °C.','Invoice amount: 12,345.67 EUR.','Review the document before approval.']
mix=['ОТЧЁТ / QUALITY REPORT','Компонент: Sodium Chloride 0.9%','Партия BR-17, серия АБ-204.','Готовность 97,5%; срок 31.12.2026.','Control sample: result PASS.','Сверить оригинал; не изменять цифры.']
refs={}
def image(name,lines,fg=20,bg=250,sz=44,rotation=0,noise=0,blur=0,fmt='PNG',columns=False):
 im=Image.new('L',(1700, max(700,160+len(lines)*76)),bg);d=ImageDraw.Draw(im);fl=ImageFont.truetype(serif,sz);fb=ImageFont.truetype(bold,sz+4)
 for i,line in enumerate(lines):d.text((90,75+i*76),line,fill=fg,font=fb if i==0 else fl)
 if rotation:im=im.rotate(rotation,Image.Resampling.BICUBIC,expand=True,fillcolor=bg)
 if noise:
  rng=np.random.default_rng(42);arr=np.asarray(im,dtype=np.float32);arr=np.clip(arr+rng.normal(0,noise,arr.shape),0,255).astype('uint8');im=Image.fromarray(arr)
 if blur:im=im.filter(ImageFilter.GaussianBlur(blur))
 im.save(P/name,format=fmt,quality=75 if fmt=='JPEG' else None);refs[name]='\n'.join(lines);return im
image('ru-clean.png',ru); image('ru-noisy.jpg',ru,fg=88,bg=220,sz=34,rotation=2,noise=10,blur=0.6,fmt='JPEG');image('en-clean.png',en);image('mixed.png',mix);image('mixed-rotated.png',mix,rotation=90);image('ru-faint.png',ru,fg=150,bg=235,sz=31,noise=7,blur=1)
pdfmetrics.registerFont(TTFont('FICFont',font));c=canvas.Canvas(str(P/'native.pdf'),pagesize=(595,842));c.setFont('FICFont',12)
for i,t in enumerate(ru): c.drawString(45,780-i*25,t)
c.showPage();c.save();refs['native.pdf']='\n'.join(ru)
c=canvas.Canvas(str(P/'scan.pdf'),pagesize=(595,842));c.drawImage(str(P/'mixed.png'),15,500,565,230,mask='auto');c.showPage();c.save();refs['scan.pdf']='\n'.join(mix)
w=PdfWriter();w.append(str(P/'native.pdf'));w.append(str(P/'scan.pdf'));w.write(str(P/'mixed.pdf'));refs['mixed.pdf']='\n'.join(ru+mix)
d=Document();d.add_heading('Сводка проверки',level=1);d.add_paragraph('Первая строка: 12 345,67 руб.');t=d.add_table(rows=2,cols=2);t.cell(0,0).text='Партия';t.cell(0,1).text='Количество';t.cell(1,0).text='АБ-204';t.cell(1,1).text='128';d.add_paragraph('После таблицы: контроль завершён.');d.save(P/'table.docx');refs['table.docx']='Сводка проверки\nПервая строка: 12 345,67 руб.\nПартия\nКоличество\nАБ-204\n128\nПосле таблицы: контроль завершён.'
(P/'content.html').write_text('<html><head><title>не текст</title><style>css</style></head><body><h1>Проверка</h1><p>Номер АБ-204: 128.</p><script>doNotExtract()</script><p>Результат: OK.</p></body></html>');refs['content.html']='Проверка\nНомер АБ-204: 128.\nРезультат: OK.'
(P/'legacy.txt').write_bytes('Отчёт\r\nСумма 12 345,67 руб.'.encode('cp1251'));refs['legacy.txt']='Отчёт\nСумма 12 345,67 руб.'
(P/'bad.pdf').write_bytes(b'%PDF-1.7\nthis is corrupt')
(P/'empty.txt').write_text('   \n')
(P/'references.json').write_text(json.dumps(refs,ensure_ascii=False,indent=2));print('Samples:',len(refs),'with known references; 2 malformed/empty.')
