package ru.progressneuro.fic.mobile;
import android.content.Context;
import android.graphics.Bitmap;
import android.util.AtomicFile;
import org.json.*;
import java.io.*;
import java.util.ArrayList;
import java.util.UUID;

final class DocumentStore {
    static final int LIMIT=20;
    final File base;final AtomicFile index;final ArrayList<Page> pages=new ArrayList<>();int active=0;
    static final class Page {
        final String id;String text="";float[] corners=Geometry.full();int mode=0;boolean scanned=false,recognized=false;int confidence=-1;
        Page(String id){this.id=id;}
    }
    DocumentStore(Context c)throws IOException{
        base=new File(c.getFilesDir(),"document");if(!base.exists()&&!base.mkdirs())throw new IOException("Хранилище недоступно");
        index=new AtomicFile(new File(base,"session.json"));restore();cleanupOrphans();
    }
    File original(Page p){return new File(base,p.id+"-original.jpg");}
    File scan(Page p){return new File(base,p.id+"-scan.jpg");}
    File effective(Page p){return p.scanned&&scan(p).isFile()?scan(p):original(p);}
    Page current(){return pages.isEmpty()?null:pages.get(Math.min(active,pages.size()-1));}
    Page make(Bitmap b)throws IOException{
        Page p=new Page(UUID.randomUUID().toString());Images.jpeg(b,original(p));return p;
    }
    void add(Page p){if(pages.size()<LIMIT){pages.add(p);active=pages.size()-1;}else original(p).delete();}
    void remove(Page p){pages.remove(p);original(p).delete();scan(p).delete();active=Math.max(0,Math.min(active,pages.size()-1));}
    void clear(){for(Page p:new ArrayList<>(pages)){remove(p);}active=0;cleanupOrphans();}
    void invalidateScan(Page p){p.scanned=false;p.recognized=false;p.confidence=-1;scan(p).delete();}
    private void cleanupOrphans(){File[] files=base.listFiles();if(files==null)return;java.util.HashSet<String> kept=new java.util.HashSet<>();for(Page p:pages){kept.add(original(p).getName());if(p.scanned)kept.add(scan(p).getName());}for(File f:files)if(f.getName().matches("[0-9a-f-]{36}-(original|scan|rotate-tmp|scan-tmp)\\.jpg")&&!kept.contains(f.getName()))f.delete();}
    private void restore(){
        try(InputStream is=index.openRead()){ByteArrayOutputStream buf=new ByteArrayOutputStream();byte[] part=new byte[4096];int n;while((n=is.read(part))!=-1)buf.write(part,0,n);
            JSONObject root=new JSONObject(buf.toString("UTF-8"));JSONArray arr=root.getJSONArray("pages");
            for(int i=0;i<Math.min(arr.length(),LIMIT);i++){
                JSONObject a=arr.getJSONObject(i);String id=a.getString("id");if(!id.matches("[0-9a-f-]{36}"))continue;
                Page p=new Page(id);if(!original(p).isFile())continue;p.text=a.optString("text");p.scanned=a.optBoolean("scanned")&&scan(p).isFile();p.recognized=a.optBoolean("recognized");p.confidence=a.optInt("confidence",-1);p.mode=Math.max(0,Math.min(2,a.optInt("mode")));
                JSONArray q=a.optJSONArray("corners");if(q!=null&&q.length()==8){float[] f=new float[8];for(int k=0;k<8;k++)f[k]=(float)q.getDouble(k);if(Geometry.valid(f))p.corners=f;}
                pages.add(p);
            }active=Math.max(0,Math.min(root.optInt("active"),pages.size()-1));
        }catch(Exception ignored){/* no saved session or corrupt index; do not disclose contents */}
    }
    void save() throws IOException{
        FileOutputStream out=null;try{
            JSONObject root=new JSONObject();JSONArray arr=new JSONArray();
            for(Page p:pages){JSONObject a=new JSONObject();a.put("id",p.id);a.put("text",p.text);a.put("scanned",p.scanned);a.put("recognized",p.recognized);a.put("mode",p.mode);a.put("confidence",p.confidence);JSONArray q=new JSONArray();for(float x:p.corners)q.put(x);a.put("corners",q);arr.put(a);}
            root.put("pages",arr);root.put("active",active);out=index.startWrite();out.write(root.toString().getBytes("UTF-8"));index.finishWrite(out);
        }catch(Exception e){if(out!=null)index.failWrite(out);throw new IOException("Не удалось сохранить документ",e);}
    }
}
