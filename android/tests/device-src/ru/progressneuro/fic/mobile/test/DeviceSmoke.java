package ru.progressneuro.fic.mobile.test;
import android.app.*;
import android.content.*;
import android.graphics.Bitmap;
import android.net.Uri;
import android.os.*;
import android.view.*;
import android.widget.*;
import java.io.*;
import java.lang.reflect.*;
import java.util.ArrayList;

/** Runs only on a fresh CI emulator; all inputs are synthetic fixtures. */
public final class DeviceSmoke extends Instrumentation {
    private Activity activity;
    private static void require(boolean good,String msg){if(!good)throw new AssertionError(msg);}
    @Override public void onCreate(Bundle args){super.onCreate(args);start();}
    @Override public void onStart(){
        Bundle out=new Bundle();
        try{
            Context target=getTargetContext();Intent intent=new Intent(Intent.ACTION_MAIN);intent.setClassName(target.getPackageName(),target.getPackageName()+".MainActivity");intent.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
            activity=startActivitySync(intent);waitForIdleSync();
            Object store=field(activity,"store");require(store!=null,"store startup");
            require(find(activity.getWindow().getDecorView(),"Камера")!=null,"camera button");
            require(find(activity.getWindow().getDecorView(),"Из галереи")!=null,"gallery button");
            shot("01-start.png");
            File fixture=new File(target.getCacheDir(),"fixture-russian.png");copyAsset("russian.png",fixture);
            File perspective=new File(target.getCacheDir(),"fixture-perspective.jpg");copyAsset("perspective.jpg",perspective);
            // Exercise the same import path used by camera; no caller or real document data.
            onMain(()->invoke(activity,"addFiles",new Class[]{ArrayList.class,File.class},new ArrayList<>(),fixture));
            waitBusy();
            ArrayList<?> pages=(ArrayList<?>)field(store,"pages");require(pages.size()==1,"first page import");
            shot("02-original.png");
            onMain(()->click("Распознать текст"));waitBusy();
            Object current=pages.get(0);String text=(String)field(current,"text");
            require(text.matches("(?s).*[А-Яа-яЁё]{4,}.*"),"Cyrillic OCR empty");
            require(text.contains("128")&&text.contains("43"),"OCR reference fields missing");
            require((Boolean)field(current,"scanned"),"scan status");
            shot("03-ocr.png");
            onMain(()->invoke(activity,"addFiles",new Class[]{ArrayList.class,File.class},new ArrayList<>(),perspective));
            waitBusy();require(pages.size()==2,"second page import");
            onMain(()->click("Автограницы"));waitBusy();shot("04-auto.png");
            onMain(()->click("Применить скан"));waitBusy();require((Boolean)field(pages.get(1),"scanned"),"second page scan");
            // Invoke production export implementation, writing only into the emulator app's private folder.
            Class<?> exports=Class.forName("ru.progressneuro.fic.mobile.Exports",true,activity.getClassLoader());
            File pdf=new File(target.getCacheDir(),"fixture.pdf"),txt=new File(target.getCacheDir(),"fixture.txt");
            invokeStatic(exports,"pdf",new Class[]{ContentResolver.class,Uri.class,store.getClass(),ArrayList.class},target.getContentResolver(),Uri.fromFile(pdf),store,pages);
            invokeStatic(exports,"txt",new Class[]{ContentResolver.class,Uri.class,ArrayList.class},target.getContentResolver(),Uri.fromFile(txt),pages);
            require(pdf.length()>1000,"PDF export empty");try(InputStream in=new FileInputStream(pdf)){byte[] bytes=new byte[5];require(in.read(bytes)==5&&new String(bytes,"US-ASCII").equals("%PDF-"),"PDF header");}
            require(txt.length()>20,"TXT export empty");
            out.putString("stream","\nPASS native startup, import, OCR Cyrillic + exact fields, second page, auto scan, PDF and TXT exports.\n");
            finish(Activity.RESULT_OK,out);
        }catch(Throwable e){out.putString("stream","\nFAIL "+e.toString()+"\n");out.putString("error",android.util.Log.getStackTraceString(e));finish(Activity.RESULT_CANCELED,out);}
    }
    private void waitBusy()throws Exception{
        long stop=SystemClock.elapsedRealtime()+180000;
        while(SystemClock.elapsedRealtime()<stop){waitForIdleSync();if(!(Boolean)field(activity,"busy"))return;SystemClock.sleep(300);}
        throw new AssertionError("operation timed out");
    }
    private void onMain(Runnable r)throws Exception{final Throwable[] error={null};runOnMainSync(()->{try{r.run();}catch(Throwable e){error[0]=e;}});if(error[0]!=null)throw new Exception(error[0]);waitForIdleSync();}
    private void click(String s){View b=find(activity.getWindow().getDecorView(),s);require(b!=null&&b.isEnabled(),"missing/disabled "+s);b.performClick();}
    private static View find(View v,String s){if(v instanceof Button&&s.contentEquals(((Button)v).getText()))return v;if(v instanceof ViewGroup){ViewGroup g=(ViewGroup)v;for(int i=0;i<g.getChildCount();i++){View r=find(g.getChildAt(i),s);if(r!=null)return r;}}return null;}
    private static Object field(Object o,String n)throws Exception{Field f=o.getClass().getDeclaredField(n);f.setAccessible(true);return f.get(o);}
    private static Object invoke(Object o,String n,Class<?>[] types,Object...args){try{Method m=o.getClass().getDeclaredMethod(n,types);m.setAccessible(true);return m.invoke(o,args);}catch(Exception e){throw new RuntimeException(e);}}
    private static Object invokeStatic(Class<?> c,String n,Class<?>[] types,Object...args)throws Exception{Method m=c.getDeclaredMethod(n,types);m.setAccessible(true);return m.invoke(null,args);}
    private void copyAsset(String name,File dest)throws Exception{try(InputStream in=getContext().getAssets().open(name);OutputStream out=new FileOutputStream(dest)){byte[] b=new byte[65536];int n;while((n=in.read(b))!=-1)out.write(b,0,n);}}
    private void shot(String name){try{Bitmap b=getUiAutomation().takeScreenshot();if(b==null)return;File d=getTargetContext().getExternalFilesDir("screens");if(d!=null)try(OutputStream out=new FileOutputStream(new File(d,name))){b.compress(Bitmap.CompressFormat.PNG,100,out);}b.recycle();}catch(Exception ignored){}}
}
