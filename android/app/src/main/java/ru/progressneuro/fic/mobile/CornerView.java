package ru.progressneuro.fic.mobile;

import android.content.Context;
import android.graphics.*;
import android.view.MotionEvent;
import android.view.View;

final class CornerView extends View {
    private final Paint p=new Paint(Paint.ANTI_ALIAS_FLAG|Paint.FILTER_BITMAP_FLAG);
    private final RectF rect=new RectF();
    private Bitmap bitmap;private float[] q=Geometry.full();
    private int selected=-1;private boolean editable=true;
    interface Changed {void accept(float[] q);}
    private Changed changed;
    CornerView(Context c){super(c);setContentDescription("Фотография документа. Четыре маркера для коррекции. Для точных координат используйте кнопку «Углы».");
        setFocusable(true);}
    void bind(Bitmap b,float[] corners,boolean edit,Changed cb){bitmap=b;q=corners.clone();editable=edit;changed=cb;invalidate();}
    float[] corners(){return q.clone();}
    @Override protected void onDraw(Canvas c){
        super.onDraw(c);c.drawColor(0xffe6eeea);if(bitmap==null)return;
        float density=getResources().getDisplayMetrics().density, pad=editable?16*density:4*density;
        float scale=Math.min((getWidth()-2*pad)/bitmap.getWidth(),(getHeight()-2*pad)/bitmap.getHeight());
        if(scale<=0)return;float w=bitmap.getWidth()*scale,h=bitmap.getHeight()*scale;
        rect.set((getWidth()-w)/2,(getHeight()-h)/2,(getWidth()+w)/2,(getHeight()+h)/2);
        p.setColor(Color.WHITE);p.setStyle(Paint.Style.FILL);c.drawBitmap(bitmap,null,rect,p);
        if(!editable)return;
        Path path=new Path();for(int i=0;i<4;i++){float x=rect.left+q[2*i]*rect.width(),y=rect.top+q[2*i+1]*rect.height();if(i==0)path.moveTo(x,y);else path.lineTo(x,y);}path.close();
        p.setColor(0x22087456);c.drawPath(path,p);
        p.setStyle(Paint.Style.STROKE);p.setStrokeWidth(2.5f*density);p.setColor(0xff087456);c.drawPath(path,p);p.setStyle(Paint.Style.FILL);
        for(int i=0;i<4;i++){float x=rect.left+q[2*i]*rect.width(),y=rect.top+q[2*i+1]*rect.height();
            p.setColor(Color.WHITE);c.drawCircle(x,y,11*density,p);p.setColor(0xff087456);c.drawCircle(x,y,8*density,p);
            p.setColor(Color.WHITE);p.setTextSize(10*density);p.setTextAlign(Paint.Align.CENTER);c.drawText(String.valueOf(i+1),x,y+3.5f*density,p);
        }
    }
    @Override public boolean onTouchEvent(MotionEvent e){
        if(!editable||bitmap==null||rect.width()<=0)return super.onTouchEvent(e);
        float x=e.getX(),y=e.getY();int action=e.getActionMasked();
        if(action==MotionEvent.ACTION_DOWN){
            double best=35*getResources().getDisplayMetrics().density;
            for(int i=0;i<4;i++){double d=Math.hypot(x-(rect.left+q[2*i]*rect.width()),y-(rect.top+q[2*i+1]*rect.height()));if(d<best){best=d;selected=i;}}
            if(selected<0)return false;getParent().requestDisallowInterceptTouchEvent(true);return true;
        }
        if(selected<0)return false;
        if(action==MotionEvent.ACTION_MOVE){float[] next=q.clone();next[2*selected]=clamp((x-rect.left)/rect.width());next[2*selected+1]=clamp((y-rect.top)/rect.height());if(Geometry.valid(next)){q=next;invalidate();}return true;}
        if(action==MotionEvent.ACTION_UP||action==MotionEvent.ACTION_CANCEL){getParent().requestDisallowInterceptTouchEvent(false);selected=-1;if(changed!=null)changed.accept(q.clone());performClick();return true;}
        return true;
    }
    private static float clamp(float x){return Math.max(0,Math.min(1,x));}
    @Override public boolean performClick(){super.performClick();return true;}
}
