package ru.progressneuro.fic.mobile;
import android.content.Context;
import android.graphics.Bitmap;
import com.googlecode.tesseract.android.TessBaseAPI;
import java.io.*;
import java.security.MessageDigest;

final class Ocr {
    static final class Result {final String text;final int confidence;Result(String t,int c){text=t;confidence=c;}}
    private static final String[] LANGS={"rus","eng"};
    private static final String[] CHECKS={"e16e5e036cce1d9ec2b00063cf8b54472625b9e14d893a169e2b0dedeb4df225","7d4322bd2a7749724879683fc3912cb542f19906c83bcc1a52132556427170b2"};
    private static File models(Context c)throws Exception {
        File root=new File(c.getFilesDir(),"ocr");File dir=new File(root,"tessdata");if(!dir.exists()&&!dir.mkdirs())throw new IOException("Не удалось подготовить OCR");
        for(int i=0;i<LANGS.length;i++){
            String name=LANGS[i]+".traineddata";File dst=new File(dir,name);
            if(dst.isFile()&&sha(dst).equals(CHECKS[i]))continue;
            File temp=new File(dir,name+".tmp");try(InputStream in=c.getAssets().open("tessdata/"+name);OutputStream out=new FileOutputStream(temp)){byte[] b=new byte[65536];int n;while((n=in.read(b))!=-1)out.write(b,0,n);}
            if(!sha(temp).equals(CHECKS[i])){temp.delete();throw new IOException("Проверка модели не пройдена");}
            if(dst.exists()&&!dst.delete())throw new IOException("Не удалось заменить модель");
            if(!temp.renameTo(dst))throw new IOException("Не удалось разместить модель");
        }return root;
    }
    static String sha(File f)throws Exception{MessageDigest d=MessageDigest.getInstance("SHA-256");try(InputStream in=new FileInputStream(f)){byte[] b=new byte[65536];int n;while((n=in.read(b))!=-1)d.update(b,0,n);}StringBuilder sb=new StringBuilder();for(byte b:d.digest())sb.append(String.format(java.util.Locale.US,"%02x",b&255));return sb.toString();}
    static Result recognize(Context c,Bitmap b,boolean singleBlock)throws Exception{
        File root=models(c);TessBaseAPI api=new TessBaseAPI();
        try{
            if(!api.init(root.getAbsolutePath(),"rus+eng"))throw new IOException("Не удалось запустить OCR");
            api.setPageSegMode(singleBlock?6:3);
            api.setVariable("preserve_interword_spaces","1");api.setImage(b);
            String text=api.getUTF8Text();int conf=api.meanConfidence();
            return new Result(text==null?"":text.trim(),conf);
        }finally{api.recycle();}
    }
}
