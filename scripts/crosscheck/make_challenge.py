import json,cv2,numpy as np
from pathlib import Path
from PIL import Image,ImageDraw,ImageFont,ImageFilter
P=Path('samples');refs=json.loads((P/'references.json').read_text());source=Image.open(P/'ru-clean.png').convert('L');mixed=Image.open(P/'mixed.png').convert('L')
source.rotate(12,Image.Resampling.BICUBIC,expand=True,fillcolor=236).save(P/'ru-skew12.png');refs['ru-skew12.png']=refs['ru-clean.png']
w,h=source.size;A=np.float32([[0,0],[w-1,0],[w-1,h-1],[0,h-1]]);B=np.float32([[130,70],[w-90,0],[w-15,h-65],[5,h-10]]);m=cv2.getPerspectiveTransform(A,B);out=cv2.warpPerspective(np.asarray(source),m,(w,h),borderValue=232);yy,xx=np.mgrid[:h,:w];shade=0.82+0.12*xx/w+0.1*yy/h;out=np.clip(out.astype(float)*shade,0,255).astype('uint8');Image.fromarray(out).save(P/'ru-perspective.jpg',quality=78);refs['ru-perspective.jpg']=refs['ru-clean.png']
mixed.resize((680,int(mixed.height*680/mixed.width)),Image.Resampling.LANCZOS).filter(ImageFilter.GaussianBlur(.35)).save(P/'mixed-lowres.jpg',quality=65);refs['mixed-lowres.jpg']=refs['mixed.png']
source.rotate(180,Image.Resampling.BICUBIC,expand=True,fillcolor=250).save(P/'ru-upside-down.png');refs['ru-upside-down.png']=refs['ru-clean.png']
font=ImageFont.truetype('/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf',35);bold=ImageFont.truetype('/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf',42)
im=Image.new('L',(1800,1020),244);d=ImageDraw.Draw(im);left=['ПЛАН ПОСТАВОК','Склад: зона Б.','Товар: бумага А4.','Поступление: 48 уп.','Остаток: 12 уп.','Заказ: 36 уп.','Сверка: 05.01.2027.'];right=['КОНТРОЛЬ ПАРТИИ','Партия BR-12.','Качество: OK.','Упаковка: целая.','Температура: 18 °C.','Номер ячейки: 15.','Следующий осмотр: 06.01.']
for j,lines in enumerate([left,right]):
 for i,line in enumerate(lines):d.text((70+j*900,80+i*105),line,fill=25,font=bold if i==0 else font)
im.save(P/'ru-columns.png');refs['ru-columns.png']='\n'.join(left+right)
im=Image.new('L',(1700,740),252);d=ImageDraw.Draw(im);d.text((55,40),'ВЕДОМОСТЬ ОСТАТКОВ',font=bold,fill=25);rows=[['Код','Название','Количество','Цена, руб.'],['AB-204','Мыло','128','12,50'],['BR-17','Бумага','43','112,00'],['ГК-06','Вода','15','45,70'],['Итого','','186','']];xs=[45,310,900,1280,1650];ys=[130,235,340,445,550,655];
for x in xs:d.line((x,ys[0],x,ys[-1]),fill=90,width=2)
for y in ys:d.line((xs[0],y,xs[-1],y),fill=90,width=2)
for i,row in enumerate(rows):
 for j,cell in enumerate(row):d.text((xs[j]+15,ys[i]+30),cell,font=font,fill=25)
im.save(P/'ru-table.png');refs['ru-table.png']='ВЕДОМОСТЬ ОСТАТКОВ\n'+'\n'.join(' '.join(t for t in row if t) for row in rows)
(P/'references.json').write_text(json.dumps(refs,ensure_ascii=False,indent=2));print('references',len(refs))
