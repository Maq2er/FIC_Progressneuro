package ru.progressneuro.fic.mobile;

import android.graphics.*;
import android.media.ExifInterface;
import java.io.*;

final class Images {
    private Images(){}
    static Bitmap load(File f,int limit) throws IOException {
        BitmapFactory.Options o=new BitmapFactory.Options();o.inJustDecodeBounds=true;
        BitmapFactory.decodeFile(f.getPath(),o);
        if(o.outWidth<=0||o.outHeight<=0)throw new IOException("Не удалось открыть изображение");
        if((long)o.outWidth*o.outHeight>120_000_000L)throw new IOException("Слишком большое изображение");
        int sample=1;while(Math.max(o.outWidth,o.outHeight)/sample>limit*1.25)sample*=2;
        o.inSampleSize=sample;o.inJustDecodeBounds=false;o.inPreferredConfig=Bitmap.Config.ARGB_8888;
        Bitmap raw=BitmapFactory.decodeFile(f.getPath(),o);if(raw==null)throw new IOException("Не удалось прочитать изображение");
        int orientation=1;
        try{orientation=new ExifInterface(f.getPath()).getAttributeInt(ExifInterface.TAG_ORIENTATION,1);}catch(IOException ignored){}
        Matrix m=new Matrix();
        switch(orientation){case 2:m.setScale(-1,1);break;case 3:m.setRotate(180);break;case 4:m.setScale(1,-1);break;case 5:m.setRotate(90);m.postScale(-1,1);break;case 6:m.setRotate(90);break;case 7:m.setRotate(-90);m.postScale(-1,1);break;case 8:m.setRotate(-90);break;default:break;}
        Bitmap rotated=m.isIdentity()?raw:Bitmap.createBitmap(raw,0,0,raw.getWidth(),raw.getHeight(),m,true);
        if(rotated!=raw)raw.recycle();
        float s=Math.min(1f,(float)limit/Math.max(rotated.getWidth(),rotated.getHeight()));
        if(s<1){Bitmap resized=Bitmap.createScaledBitmap(rotated,Math.round(rotated.getWidth()*s),Math.round(rotated.getHeight()*s),true);if(resized!=rotated)rotated.recycle();return resized;}
        return rotated;
    }
    static float[] auto(Bitmap src){
        float s=Math.min(1f,220f/Math.max(src.getWidth(),src.getHeight()));
        Bitmap tiny=Bitmap.createScaledBitmap(src,Math.max(1,Math.round(src.getWidth()*s)),Math.max(1,Math.round(src.getHeight()*s)),true);
        int w=tiny.getWidth(),h=tiny.getHeight();int[] pix=new int[w*h];tiny.getPixels(pix,0,w,0,0,w,h);
        if(tiny!=src)tiny.recycle();return Geometry.detect(pix,w,h);
    }
    static Bitmap scan(Bitmap src,float[] q,int mode){
        int[] size=Geometry.outSize(q,src.getWidth(),src.getHeight(),2400);int w=size[0],h=size[1];
        float[] from=q.clone();for(int i=0;i<4;i++){from[2*i]*=src.getWidth();from[2*i+1]*=src.getHeight();}
        float[] to={0,0,w,0,w,h,0,h};Matrix m=new Matrix();
        if(!m.setPolyToPoly(from,0,to,0,4))throw new IllegalArgumentException("Не получилось выровнять углы");
        Bitmap out=Bitmap.createBitmap(w,h,Bitmap.Config.ARGB_8888);Canvas c=new Canvas(out);c.drawColor(Color.WHITE);
        Paint p=new Paint(Paint.ANTI_ALIAS_FLAG|Paint.FILTER_BITMAP_FLAG);
        if(mode!=0){ColorMatrix cm=new ColorMatrix();cm.setSaturation(0);if(mode==2){ColorMatrix contrast=new ColorMatrix(new float[]{1.65f,0,0,0,-60,0,1.65f,0,0,-60,0,0,1.65f,0,-60,0,0,0,1,0});cm.postConcat(contrast);}p.setColorFilter(new ColorMatrixColorFilter(cm));}
        c.drawBitmap(src,m,p);return out;
    }
    static void jpeg(Bitmap b,File f) throws IOException {try(OutputStream out=new FileOutputStream(f)){if(!b.compress(Bitmap.CompressFormat.JPEG,93,out))throw new IOException("Не удалось сохранить изображение");}}
}
