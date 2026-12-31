package ru.progressneuro.fic.mobile;

import android.content.ContentProvider;
import android.content.ContentValues;
import android.database.Cursor;
import android.database.MatrixCursor;
import android.net.Uri;
import android.os.ParcelFileDescriptor;
import android.provider.OpenableColumns;
import java.io.File;
import java.io.FileNotFoundException;

public final class CaptureProvider extends ContentProvider {
    static final Uri URI=Uri.parse("content://ru.progressneuro.fic.mobile.capture/photo");
    static final String FILE="fic-camera.jpg";
    @Override public boolean onCreate(){return true;}
    private File file(Uri uri){
        if(!URI.equals(uri)) throw new IllegalArgumentException("Invalid capture URI");
        return new File(getContext().getCacheDir(),FILE);
    }
    @Override public ParcelFileDescriptor openFile(Uri uri,String mode) throws FileNotFoundException {
        return ParcelFileDescriptor.open(file(uri),ParcelFileDescriptor.parseMode(mode));
    }
    @Override public String getType(Uri uri){file(uri);return "image/jpeg";}
    @Override public Cursor query(Uri uri,String[] projection,String selection,String[] args,String sort){
        File f=file(uri);
        String[] cols=projection==null?new String[]{OpenableColumns.DISPLAY_NAME,OpenableColumns.SIZE}:projection;
        MatrixCursor c=new MatrixCursor(cols);
        Object[] values=new Object[cols.length];
        for(int i=0;i<cols.length;i++){
            values[i]=OpenableColumns.DISPLAY_NAME.equals(cols[i])?"fic-camera.jpg":OpenableColumns.SIZE.equals(cols[i])?f.length():null;
        }
        c.addRow(values);return c;
    }
    @Override public Uri insert(Uri uri,ContentValues v){throw new UnsupportedOperationException();}
    @Override public int update(Uri uri,ContentValues v,String sel,String[] args){throw new UnsupportedOperationException();}
    @Override public int delete(Uri uri,String sel,String[] args){throw new UnsupportedOperationException();}
}
