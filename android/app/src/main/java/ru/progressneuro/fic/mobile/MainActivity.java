package ru.progressneuro.fic.mobile;

import android.app.*;
import android.content.*;
import android.content.res.Configuration;
import android.graphics.*;
import android.graphics.drawable.GradientDrawable;
import android.net.Uri;
import android.os.*;
import android.provider.MediaStore;
import android.text.*;
import android.view.*;
import android.widget.*;
import java.io.*;
import java.util.*;
import java.util.concurrent.*;

public final class MainActivity extends Activity {
    private static final int GREEN=0xff087456,DARK=0xff16332a,MUTED=0xff546f65,BG=0xfff1f6f3,WHITE=0xffffffff,BORDER=0xffd5e4dc;
    private static final int CAMERA=10,GALLERY=11,EXPORT_PDF=12,EXPORT_TXT=13,EXPORT_JPEG=14;
    private final ExecutorService worker=Executors.newSingleThreadExecutor();
    private final Handler handler=new Handler(Looper.getMainLooper());
    private DocumentStore store;private LinearLayout root;private ScrollView scroller;private EditText textBox;private CornerView cornerView;
    private Bitmap preview;private ProgressBar progress;private TextView status;private boolean busy=false,showScan=false,singleBlock=false,scrollToText=false;private String message="";
    private Runnable saveLater=()->save();
    interface Work<T>{T run()throws Exception;}
    interface Done<T>{void accept(T result);}
    @Override public void onCreate(Bundle state){
        super.onCreate(state);if(state!=null){showScan=state.getBoolean("showScan");singleBlock=state.getBoolean("singleBlock");}
        try{store=new DocumentStore(this);}catch(IOException e){new AlertDialog.Builder(this).setMessage("Не удалось открыть локальное хранилище.").setPositiveButton("Закрыть",(d,w)->finish()).show();return;}
        getWindow().setStatusBarColor(BG);getWindow().setNavigationBarColor(BG);getWindow().getDecorView().setSystemUiVisibility(View.SYSTEM_UI_FLAG_LIGHT_STATUS_BAR|View.SYSTEM_UI_FLAG_LIGHT_NAVIGATION_BAR);
        if(Build.VERSION.SDK_INT>=30)getWindow().setDecorFitsSystemWindows(false);
        render();
    }
    @Override protected void onSaveInstanceState(Bundle out){super.onSaveInstanceState(out);out.putBoolean("showScan",showScan);out.putBoolean("singleBlock",singleBlock);save();}
    @Override protected void onPause(){super.onPause();save();}
    @Override public void onConfigurationChanged(Configuration c){super.onConfigurationChanged(c);render();}
    @Override protected void onDestroy(){save();worker.shutdown();super.onDestroy();}
    private int dp(float v){return Math.round(v*getResources().getDisplayMetrics().density);}
    private GradientDrawable shape(int color,int stroke,int radius){GradientDrawable a=new GradientDrawable();a.setColor(color);a.setCornerRadius(dp(radius));if(stroke!=0)a.setStroke(dp(1),stroke);return a;}
    private LinearLayout col(){LinearLayout l=new LinearLayout(this);l.setOrientation(LinearLayout.VERTICAL);return l;}
    private LinearLayout row(){LinearLayout l=new LinearLayout(this);l.setOrientation(LinearLayout.HORIZONTAL);l.setGravity(Gravity.CENTER_VERTICAL);return l;}
    private void gap(LinearLayout l,int n){View v=new View(this);l.addView(v,new LinearLayout.LayoutParams(1,dp(n)));}
    private void hgap(LinearLayout l,int n){View v=new View(this);l.addView(v,new LinearLayout.LayoutParams(dp(n),1));}
    private TextView label(String s,int size,int color,boolean bold){TextView t=new TextView(this);t.setText(s);t.setTextSize(size);t.setTextColor(color);t.setLineSpacing(dp(2),1);if(bold)t.setTypeface(null,Typeface.BOLD);return t;}
    private Button button(String text,boolean primary,Runnable action){Button b=new Button(this);b.setText(text);b.setAllCaps(false);b.setTextSize(15);b.setTypeface(null,Typeface.BOLD);b.setTextColor(primary?WHITE:GREEN);b.setBackground(shape(primary?GREEN:WHITE,primary?0:BORDER,13));b.setMinHeight(dp(52));b.setMinimumHeight(dp(52));b.setPadding(dp(10),dp(10),dp(10),dp(10));b.setEnabled(!busy);b.setAlpha(busy?.55f:1f);b.setOnClickListener(v->action.run());return b;}
    private void pair(LinearLayout p,Button a,Button b){
        LinearLayout l=row();l.addView(a,new LinearLayout.LayoutParams(0,-2,1));hgap(l,8);l.addView(b,new LinearLayout.LayoutParams(0,-2,1));p.addView(l,new LinearLayout.LayoutParams(-1,-2));
    }
    private LinearLayout card(LinearLayout p){LinearLayout c=col();c.setPadding(dp(16),dp(16),dp(16),dp(16));c.setBackground(shape(WHITE,BORDER,20));p.addView(c,new LinearLayout.LayoutParams(-1,-2));return c;}
    private void render(){
        if(store==null||isFinishing())return;
        preview=null; // Let the renderer release prior preview safely.
        textBox=null;cornerView=null;
        root=col();root.setBackgroundColor(BG);
        scroller=new ScrollView(this);scroller.setFillViewport(true);scroller.setClipToPadding(false);root.addView(scroller,new LinearLayout.LayoutParams(-1,0,1));
        setContentView(root);
        if(Build.VERSION.SDK_INT>=30)root.setOnApplyWindowInsetsListener((v,insets)->{InsetsCompat.apply(v,insets);return insets;});
        LinearLayout content=col();int sw=getResources().getConfiguration().screenWidthDp;int margin=sw>=740?24:16;
        content.setPadding(dp(margin),dp(16),dp(margin),dp(30));scroller.addView(content,new ScrollView.LayoutParams(-1,-2));
        LinearLayout header=row();TextView brand=label("FIC",28,GREEN,true);header.addView(brand,new LinearLayout.LayoutParams(0,-2,1));TextView badge=label("●  ОФЛАЙН",12,GREEN,true);badge.setPadding(dp(11),dp(7),dp(11),dp(7));badge.setBackground(shape(0xffe3f2e9,0,12));header.addView(badge);content.addView(header);
        gap(content,12);content.addView(label("Документ → текст",27,DARK,true));gap(content,4);content.addView(label("Сканируйте и распознавайте прямо на телефоне. Без сервера и аккаунта.",14,MUTED,false));gap(content,18);
        LinearLayout entry=card(content);entry.addView(label("Добавить страницу",18,DARK,true));gap(entry,10);
        pair(entry,button("Камера",true,this::camera),button("Из галереи",false,this::gallery));
        gap(entry,8);entry.addView(label("Изображения · до 20 страниц в документе",12,MUTED,false));
        gap(content,12);
        progress=new ProgressBar(this,null,android.R.attr.progressBarStyleHorizontal);progress.setIndeterminate(true);progress.setVisibility(busy?View.VISIBLE:View.GONE);content.addView(progress,new LinearLayout.LayoutParams(-1,dp(5)));
        status=label(busy?message+" · локально":message,13,MUTED,false);status.setVisibility(busy||!message.isEmpty()?View.VISIBLE:View.GONE);status.setAccessibilityLiveRegion(View.ACCESSIBILITY_LIVE_REGION_POLITE);content.addView(status);
        DocumentStore.Page p=store.current();
        if(p==null){
            gap(content,8);LinearLayout empty=card(content);empty.addView(label("Ваш документ здесь",21,DARK,true));gap(empty,8);empty.addView(label("1. Сделайте фото листа или выберите снимок.\n2. Выровняйте границы и получите скан.\n3. Распознайте текст, проверьте его и сохраните.",15,MUTED,false));gap(empty,16);TextView safe=label("Документы хранятся только в приложении до очистки. Экспорт — по вашему выбору.",13,GREEN,false);empty.addView(safe);return;
        }
        LinearLayout nav=card(content);LinearLayout navRow=row();Button prev=button("‹",false,()->change(-1)),next=button("›",false,()->change(1));prev.setContentDescription("Предыдущая страница");next.setContentDescription("Следующая страница");prev.setEnabled(!busy&&store.active>0);next.setEnabled(!busy&&store.active<store.pages.size()-1);
        navRow.addView(prev,new LinearLayout.LayoutParams(dp(54),-2));TextView count=label("Страница "+(store.active+1)+" из "+store.pages.size(),16,DARK,true);count.setGravity(Gravity.CENTER);navRow.addView(count,new LinearLayout.LayoutParams(0,-2,1));navRow.addView(next,new LinearLayout.LayoutParams(dp(54),-2));nav.addView(navRow);gap(nav,8);
        pair(nav,button("Удалить страницу",false,()->confirm("Удалить эту страницу?",()->{store.remove(p);showScan=false;save();render();})),button("Очистить всё",false,()->confirm("Удалить все страницы и распознанный текст?",()->{store.clear();showScan=false;save();render();})));
        gap(content,12);
        LinearLayout scanHost,resultHost;boolean wide=sw>=740;
        if(wide){LinearLayout split=row();split.setGravity(Gravity.TOP);scanHost=col();resultHost=col();split.addView(scanHost,new LinearLayout.LayoutParams(0,-2,1));hgap(split,12);split.addView(resultHost,new LinearLayout.LayoutParams(0,-2,1));content.addView(split);}
        else{scanHost=col();resultHost=col();content.addView(scanHost);gap(content,12);content.addView(resultHost);}
        LinearLayout scan=card(scanHost);scan.addView(label("01  СКАН",12,GREEN,true));gap(scan,5);scan.addView(label(showScan&&p.scanned?"Исправленный лист":"Границы документа",20,DARK,true));
        gap(scan,6);scan.addView(label(showScan&&p.scanned?"Готовый скан. Можно вернуться к исходному фото.":"Перетащите четыре маркера на углы листа или используйте автоопределение.",13,MUTED,false));gap(scan,12);
        try{
            preview=Images.load(showScan&&p.scanned?store.scan(p):store.original(p),1300);
            cornerView=new CornerView(this);cornerView.setBackground(shape(0xffe6eeea,0,12));
            cornerView.bind(preview,p.corners,!showScan&&!busy,q->{updateCorners(p,q);message="Границы изменены. Примените скан заново.";refreshStatus();});
            int viewH=sw>=740?420:Math.min(390,Math.max(240,(int)(sw*1.03f)));
            scan.addView(cornerView,new LinearLayout.LayoutParams(-1,dp(viewH)));
        }catch(IOException e){scan.addView(label("Изображение недоступно.",15,0xff9a342c,true));}
        gap(scan,10);
        pair(scan,button("Автограницы",false,()->auto(p)),button("Углы вручную",false,()->manual(p)));
        gap(scan,8);pair(scan,button("Повернуть 90°",false,()->rotate(p)),button("Сбросить углы",false,()->{updateCorners(p,Geometry.full());showScan=false;message="Весь исходный кадр.";render();}));
        gap(scan,10);
        TextView filter=label("Оформление",13,MUTED,true);scan.addView(filter);Spinner spinner=new Spinner(this,Spinner.MODE_DROPDOWN);spinner.setContentDescription("Оформление скана");
        ArrayAdapter<String> modes=new ArrayAdapter<>(this,android.R.layout.simple_spinner_dropdown_item,new String[]{"Цвет","Оттенки серого","Контрастный"});spinner.setAdapter(modes);spinner.setSelection(p.mode);spinner.setEnabled(!busy);
        scan.addView(spinner,new LinearLayout.LayoutParams(-1,dp(48)));
        spinner.setOnItemSelectedListener(new android.widget.AdapterView.OnItemSelectedListener(){public void onNothingSelected(android.widget.AdapterView<?> a){} public void onItemSelected(android.widget.AdapterView<?> a,View v,int pos,long id){if(pos!=p.mode){p.mode=pos;store.invalidateScan(p);showScan=false;save();render();}}});
        gap(scan,10);pair(scan,button("Применить скан",true,()->scan(p,false)),button(showScan?"Исходное фото":"Показать скан",false,()->{if(!p.scanned){toast("Сначала примените скан");return;}showScan=!showScan;render();}));
        LinearLayout result=card(resultHost);result.addView(label("02  РАСПОЗНАВАНИЕ",12,GREEN,true));gap(result,5);result.addView(label("Текст документа",20,DARK,true));gap(result,6);
        result.addView(label("Русский + English · локальный OCR. Сверяйте суммы, даты, номера и имена.",13,MUTED,false));
        CheckBox check=new CheckBox(this);check.setText("Один сплошной блок текста");check.setTextColor(MUTED);check.setChecked(singleBlock);check.setEnabled(!busy);check.setMinHeight(dp(48));check.setOnCheckedChangeListener((b,v)->singleBlock=v);result.addView(check);
        result.addView(button("Распознать текст",true,()->scan(p,true)),new LinearLayout.LayoutParams(-1,-2));gap(result,10);
        if(p.recognized){String m=p.text.isEmpty()?"Текст не найден. Попробуйте другое фото или режим.":"Оценка уверенности движка: "+p.confidence+"/100. Это не гарантия точности.";result.addView(label(m,13,p.text.isEmpty()?0xffa05a1d:GREEN,true));gap(result,6);}
        if(!p.recognized&&!p.text.isEmpty()){result.addView(label("Текст сохранён от прежней версии скана. Проверьте его или распознайте заново.",13,0xffa05a1d,true));gap(result,6);}
        textBox=new EditText(this);textBox.setText(p.text);textBox.setTextSize(15);textBox.setTextColor(DARK);textBox.setHint("Распознанный текст появится здесь");textBox.setHintTextColor(MUTED);textBox.setGravity(Gravity.TOP|Gravity.START);textBox.setInputType(android.text.InputType.TYPE_CLASS_TEXT|android.text.InputType.TYPE_TEXT_FLAG_MULTI_LINE);textBox.setBackground(shape(0xfff7faf8,BORDER,12));textBox.setPadding(dp(12),dp(12),dp(12),dp(12));textBox.setMinLines(7);textBox.setEnabled(!busy);
        textBox.setContentDescription("Распознанный текст, можно исправить вручную");
        result.addView(textBox,new LinearLayout.LayoutParams(-1,-2));textBox.addTextChangedListener(new TextWatcher(){public void beforeTextChanged(CharSequence s,int st,int c,int a){}public void onTextChanged(CharSequence s,int st,int before,int count){p.text=s.toString();handler.removeCallbacks(saveLater);handler.postDelayed(saveLater,400);}public void afterTextChanged(Editable e){}});
        gap(result,10);result.addView(button("Копировать текст",false,()->{if(p.text.isEmpty()){toast("Текст пока пуст");return;}android.content.ClipboardManager cm=(android.content.ClipboardManager)getSystemService(CLIPBOARD_SERVICE);ClipData clip=ClipData.newPlainText("FIC text",p.text);if(Build.VERSION.SDK_INT>=33){PersistableBundle flags=new PersistableBundle();flags.putBoolean(ClipDescription.EXTRA_IS_SENSITIVE,true);clip.getDescription().setExtras(flags);}cm.setPrimaryClip(clip);toast("Текст скопирован");}));
        gap(result,16);result.addView(label("Сохранить документ",17,DARK,true));gap(result,8);pair(result,button("PDF · сканы",false,()->create(EXPORT_PDF,"application/pdf","FIC-document.pdf")),button("TXT · текст",false,()->create(EXPORT_TXT,"text/plain","FIC-text.txt")));gap(result,8);result.addView(button("JPEG · эта страница",false,()->create(EXPORT_JPEG,"image/jpeg","FIC-page-"+(store.active+1)+".jpg")));
        gap(result,8);result.addView(label("PDF содержит изображения страниц; TXT содержит распознанный и отредактированный текст. Экспорт выбирает пользователь.",12,MUTED,false));
        if(scrollToText){scrollToText=false;if(!wide)scroller.post(()->scroller.smoothScrollTo(0,resultHost.getTop()));}
    }
    private static final class InsetsCompat {
        static void apply(View v,WindowInsets insets){android.graphics.Insets a=insets.getInsets(WindowInsets.Type.systemBars()|WindowInsets.Type.displayCutout());android.graphics.Insets k=insets.getInsets(WindowInsets.Type.ime());v.setPadding(a.left,a.top,a.right,Math.max(a.bottom,k.bottom));}
    }
    private void refreshStatus(){if(status!=null){status.setText(message);status.setVisibility(message.isEmpty()?View.GONE:View.VISIBLE);}}
    private void save(){if(store==null)return;try{store.save();}catch(IOException e){if(!isFinishing())toast("Не удалось сохранить состояние документа");}}
    private void toast(String text){Toast.makeText(this,text,Toast.LENGTH_SHORT).show();}
    private void confirm(String text,Runnable action){new AlertDialog.Builder(this).setMessage(text).setNegativeButton("Отмена",null).setPositiveButton("Удалить",(d,w)->action.run()).show();}
    private void change(int step){if(busy)return;store.active=Math.max(0,Math.min(store.active+step,store.pages.size()-1));showScan=store.current().scanned;message="";save();render();}
    private void updateCorners(DocumentStore.Page p,float[] q){if(!Arrays.equals(p.corners,q)){p.corners=q.clone();store.invalidateScan(p);save();}}
    private <T> void run(String title,Work<T> task,Done<T> done){
        if(busy)return;busy=true;message=title;render();worker.execute(()->{
            try{T result=task.run();handler.post(()->{if(isDestroyed())return;busy=false;message="";try{done.accept(result);}catch(Exception e){message="Не удалось завершить операцию";}save();render();});}
            catch(OutOfMemoryError e){handler.post(()->{if(isDestroyed())return;busy=false;message="Недостаточно памяти. Попробуйте фото меньшего размера.";render();});}
            catch(Exception|LinkageError e){handler.post(()->{if(isDestroyed())return;busy=false;message=e instanceof IOException?e.getMessage():"Не удалось обработать документ. Попробуйте другой снимок.";if(message==null)message="Не удалось обработать документ.";render();});}
        });
    }
    private boolean capacity(){if(store.pages.size()>=DocumentStore.LIMIT){toast("Достигнут предел: 20 страниц");return false;}return true;}
    private void camera(){
        if(!capacity())return;
        File capture=new File(getCacheDir(),CaptureProvider.FILE);try{if(capture.exists()&&!capture.delete())throw new IOException();if(!capture.createNewFile())throw new IOException();}catch(IOException e){toast("Не удалось подготовить файл камеры.");return;}
        Intent intent=new Intent(MediaStore.ACTION_IMAGE_CAPTURE);intent.putExtra(MediaStore.EXTRA_OUTPUT,CaptureProvider.URI);intent.setClipData(ClipData.newRawUri("FIC photo",CaptureProvider.URI));intent.addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION|Intent.FLAG_GRANT_WRITE_URI_PERMISSION);
        try{startActivityForResult(intent,CAMERA);}catch(ActivityNotFoundException e){capture.delete();toast("Камера недоступна. Выберите фото из галереи.");}
    }
    private void gallery(){if(!capacity())return;Intent i=new Intent(Intent.ACTION_OPEN_DOCUMENT);i.setType("image/*");i.addCategory(Intent.CATEGORY_OPENABLE);i.putExtra(Intent.EXTRA_ALLOW_MULTIPLE,true);try{startActivityForResult(i,GALLERY);}catch(ActivityNotFoundException e){toast("Не удалось открыть галерею.");}}
    private File copyUri(Uri uri)throws IOException{
        File tmp=File.createTempFile("fic-import-",".img",getCacheDir());
        try(InputStream in=getContentResolver().openInputStream(uri);OutputStream out=new FileOutputStream(tmp)){if(in==null)throw new IOException("Изображение недоступно");byte[] b=new byte[65536];int n;long size=0;while((n=in.read(b))!=-1){size+=n;if(size>50L*1024*1024)throw new IOException("Файл больше 50 МБ");out.write(b,0,n);}return tmp;}
        catch(IOException e){tmp.delete();throw e;}
    }
    private void addFiles(ArrayList<Uri> uris,File camera){
        int available=DocumentStore.LIMIT-store.pages.size();if(available<=0){if(camera!=null)camera.delete();return;}
        run("Загружаем страницы…",()->{
            ArrayList<DocumentStore.Page> result=new ArrayList<>();String failure="";
            int count=camera!=null?1:Math.min(available,uris.size());
            for(int i=0;i<count;i++){File tmp=null;Bitmap bitmap=null;try{tmp=camera!=null?camera:copyUri(uris.get(i));bitmap=Images.load(tmp,3200);result.add(store.make(bitmap));}catch(Exception e){failure="Не удалось добавить один или несколько выбранных снимков.";}finally{if(bitmap!=null)bitmap.recycle();if(tmp!=null)tmp.delete();}}
            return new ImportResult(result,failure);
        },r->{for(DocumentStore.Page p:r.pages)store.add(p);showScan=false;message=r.error.isEmpty()?"Добавлено страниц: "+r.pages.size():r.error+" Добавлено: "+r.pages.size();});
    }
    private static class ImportResult{final ArrayList<DocumentStore.Page> pages;final String error;ImportResult(ArrayList<DocumentStore.Page> p,String e){pages=p;error=e;}}
    @Override protected void onActivityResult(int request,int result,Intent data){
        super.onActivityResult(request,result,data);
        if(request==CAMERA){revokeUriPermission(CaptureProvider.URI,Intent.FLAG_GRANT_READ_URI_PERMISSION|Intent.FLAG_GRANT_WRITE_URI_PERMISSION);File f=new File(getCacheDir(),CaptureProvider.FILE);if(result==RESULT_OK&&f.isFile()&&f.length()>0)addFiles(new ArrayList<>(),f);else{f.delete();if(result==RESULT_OK)toast("Камера не сохранила снимок");}return;}
        if(result!=RESULT_OK||data==null)return;
        if(request==GALLERY){ArrayList<Uri> uris=new ArrayList<>();if(data.getClipData()!=null){for(int i=0;i<data.getClipData().getItemCount()&&i<DocumentStore.LIMIT;i++)uris.add(data.getClipData().getItemAt(i).getUri());}else if(data.getData()!=null)uris.add(data.getData());if(!uris.isEmpty())addFiles(uris,null);return;}
        if(request==EXPORT_PDF||request==EXPORT_TXT||request==EXPORT_JPEG){Uri uri=data.getData();if(uri==null)return;DocumentStore.Page p=store.current();ArrayList<DocumentStore.Page> pages=new ArrayList<>(store.pages);
            run("Сохраняем документ…",()->{if(request==EXPORT_PDF)Exports.pdf(getContentResolver(),uri,store,pages);else if(request==EXPORT_TXT)Exports.txt(getContentResolver(),uri,pages);else if(p!=null)Exports.image(getContentResolver(),uri,store.effective(p));return true;},ok->message="Файл сохранён.");
        }
    }
    private void create(int request,String type,String filename){
        save();Intent i=new Intent(Intent.ACTION_CREATE_DOCUMENT);i.addCategory(Intent.CATEGORY_OPENABLE);i.setType(type);i.putExtra(Intent.EXTRA_TITLE,filename);try{startActivityForResult(i,request);}catch(ActivityNotFoundException e){toast("Сохранение файлов недоступно");}
    }
    private void auto(DocumentStore.Page p){run("Определяем границы листа…",()->{Bitmap b=Images.load(store.original(p),1400);try{return Images.auto(b);}finally{b.recycle();}},q->{if(q==null){message="Не удалось уверенно определить полный лист. Укажите углы вручную.";showScan=false;}else{p.corners=q;store.invalidateScan(p);showScan=false;message="Границы найдены. Проверьте четыре угла.";}});}
    private void manual(DocumentStore.Page p){
        LinearLayout c=col();c.setPadding(dp(20),dp(8),dp(20),dp(8));
        c.addView(label("Координаты от 0 до 100%. Порядок: верхний левый, верхний правый, нижний правый, нижний левый.",14,MUTED,false));
        EditText[] fields=new EditText[8];String[] names={"Верхний левый","Верхний правый","Нижний правый","Нижний левый"};
        for(int i=0;i<4;i++){c.addView(label(names[i],14,DARK,true));LinearLayout r=row();for(int j=0;j<2;j++){EditText e=new EditText(this);e.setInputType(android.text.InputType.TYPE_CLASS_NUMBER|android.text.InputType.TYPE_NUMBER_FLAG_DECIMAL);e.setContentDescription(names[i]+" "+(j==0?"X":"Y"));e.setHint(j==0?"X":"Y");e.setText(String.format(Locale.US,"%.1f",p.corners[2*i+j]*100));fields[2*i+j]=e;r.addView(e,new LinearLayout.LayoutParams(0,-2,1));}c.addView(r);}
        ScrollView sv=new ScrollView(this);sv.addView(c);AlertDialog dialog=new AlertDialog.Builder(this).setTitle("Углы документа").setView(sv).setNegativeButton("Отмена",null).setPositiveButton("Применить",null).create();dialog.setOnShowListener(v->dialog.getButton(AlertDialog.BUTTON_POSITIVE).setOnClickListener(b->{try{float[] q=new float[8];for(int i=0;i<8;i++)q[i]=Float.parseFloat(fields[i].getText().toString().replace(',','.'))/100;if(!Geometry.valid(q))throw new IllegalArgumentException();updateCorners(p,q);showScan=false;message="Границы заданы вручную.";dialog.dismiss();render();}catch(Exception e){toast("Проверьте координаты и порядок углов.");}}));dialog.show();
    }
    private void rotate(DocumentStore.Page p){
        run("Поворачиваем страницу…",()->{Bitmap b=Images.load(store.original(p),3200);Bitmap turned=null;File tmp=new File(store.base,p.id+"-rotate-tmp.jpg");try{Matrix m=new Matrix();m.setRotate(90);turned=Bitmap.createBitmap(b,0,0,b.getWidth(),b.getHeight(),m,true);Images.jpeg(turned,tmp);java.nio.file.Files.move(tmp.toPath(),store.original(p).toPath(),java.nio.file.StandardCopyOption.REPLACE_EXISTING);return true;}finally{tmp.delete();if(turned!=null&&turned!=b)turned.recycle();b.recycle();}},ok->{p.corners=Geometry.full();store.invalidateScan(p);showScan=false;message="Страница повёрнута.";});
    }
    private void scan(DocumentStore.Page p,boolean recognize){
        float[] q=p.corners.clone();int mode=p.mode;boolean block=singleBlock;
        run(recognize?"Распознаём текст на устройстве…":"Выравниваем документ…",()->{
            Bitmap raw=Images.load(store.original(p),3200);Bitmap out=null;
            File tmp=new File(store.base,p.id+"-scan-tmp.jpg");
            try{out=Images.scan(raw,q,mode);Images.jpeg(out,tmp);Ocr.Result result=recognize?Ocr.recognize(this,out,block):null;java.nio.file.Files.move(tmp.toPath(),store.scan(p).toPath(),java.nio.file.StandardCopyOption.REPLACE_EXISTING);return result;}
            finally{tmp.delete();if(out!=null)out.recycle();raw.recycle();}
        },data->{p.scanned=true;showScan=true;if(recognize){p.recognized=true;p.text=data.text;p.confidence=data.confidence;scrollToText=true;message=p.text.isEmpty()?"Текст не обнаружен.":"Распознавание завершено. Проверьте результат.";}else{p.recognized=false;p.confidence=-1;message="Скан готов."; }});
    }
}
