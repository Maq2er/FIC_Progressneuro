package ru.progressneuro.fic.mobile;
import android.content.ContentResolver;
import android.net.Uri;
import android.graphics.*;
import android.graphics.pdf.PdfDocument;
import java.io.*;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;

final class Exports {
    static void txt(ContentResolver r,Uri uri,ArrayList<DocumentStore.Page> pages)throws IOException{
        try(OutputStream out=r.openOutputStream(uri,"w")){if(out==null)throw new IOException("Файл недоступен");for(int i=0;i<pages.size();i++){if(i>0)out.write(("\n\n──── Страница "+(i+1)+" ────\n\n").getBytes(StandardCharsets.UTF_8));out.write(pages.get(i).text.getBytes(StandardCharsets.UTF_8));}}
    }
    static void pdf(ContentResolver r,Uri uri,DocumentStore store,ArrayList<DocumentStore.Page> pages)throws IOException{
        PdfDocument pdf=new PdfDocument();
        try{
            int number=1;for(DocumentStore.Page p:pages){
                Bitmap b=Images.load(store.effective(p),2200);try{
                    boolean landscape=b.getWidth()>b.getHeight();int w=landscape?842:595,h=landscape?595:842;
                    PdfDocument.Page page=pdf.startPage(new PdfDocument.PageInfo.Builder(w,h,number++).create());
                    Canvas c=page.getCanvas();c.drawColor(Color.WHITE);float s=Math.min((float)(w-24)/b.getWidth(),(float)(h-24)/b.getHeight());float bw=b.getWidth()*s,bh=b.getHeight()*s;
                    c.drawBitmap(b,null,new RectF((w-bw)/2,(h-bh)/2,(w+bw)/2,(h+bh)/2),new Paint(Paint.FILTER_BITMAP_FLAG));pdf.finishPage(page);
                }finally{b.recycle();}
            }
            try(OutputStream out=r.openOutputStream(uri,"w")){if(out==null)throw new IOException("Файл недоступен");pdf.writeTo(out);}
        }finally{pdf.close();}
    }
    static void image(ContentResolver r,Uri uri,File file)throws IOException{
        try(InputStream in=new FileInputStream(file);OutputStream out=r.openOutputStream(uri,"w")){if(out==null)throw new IOException("Файл недоступен");byte[] b=new byte[65536];int n;while((n=in.read(b))!=-1)out.write(b,0,n);}
    }
}
