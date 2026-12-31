package ru.progressneuro.fic.mobile;

import java.util.Arrays;

/** Pure Java geometry: coordinates normalized to [0,1], TL, TR, BR, BL. */
public final class Geometry {
    private Geometry(){}
    public static float[] full(){return new float[]{0,0,1,0,1,1,0,1};}
    public static boolean valid(float[] q) {
        if(q==null||q.length!=8)return false;
        for(float t:q)if(!Float.isFinite(t)||t<0||t>1)return false;
        float area=0;
        for(int i=0;i<4;i++){
            int j=(i+1)%4,k=(i+2)%4;
            float ax=q[j*2]-q[i*2],ay=q[j*2+1]-q[i*2+1],bx=q[k*2]-q[j*2],by=q[k*2+1]-q[j*2+1];
            if(ax*by-ay*bx<.005f)return false;
            area+=q[i*2]*q[j*2+1]-q[j*2]*q[i*2+1];
        }
        return area>.12f;
    }
    static int luma(int p){return (77*((p>>16)&255)+150*((p>>8)&255)+29*(p&255))>>8;}
    public static float[] detect(int[] pix,int w,int h){
        if(w<32||h<32||w>512||h>512||pix==null||pix.length!=w*h)return null;
        int[] border=new int[2*w+2*h-4];int z=0;
        for(int x=0;x<w;x++){border[z++]=luma(pix[x]);border[z++]=luma(pix[(h-1)*w+x]);}
        for(int y=1;y<h-1;y++){border[z++]=luma(pix[y*w]);border[z++]=luma(pix[y*w+w-1]);}
        Arrays.sort(border);int bg=border[border.length/2];
        if(bg>180)return null; // uncertain on bright backgrounds
        int threshold=Math.max(150,bg+42);
        byte[] white=new byte[pix.length];for(int i=0;i<pix.length;i++) if(luma(pix[i])>=threshold)white[i]=1;
        int[] queue=new int[pix.length], best=null;int bestCount=0;
        for(int start=0;start<white.length;start++)if(white[start]==1){
            int head=0,tail=0;queue[tail++]=start;white[start]=2;
            while(head<tail){
                int p=queue[head++],x=p%w,y=p/w;
                if(x>0)tail=add(white,queue,tail,p-1);
                if(x<w-1)tail=add(white,queue,tail,p+1);
                if(y>0)tail=add(white,queue,tail,p-w);
                if(y<h-1)tail=add(white,queue,tail,p+w);
            }
            if(tail>bestCount){bestCount=tail;best=Arrays.copyOf(queue,tail);}
        }
        if(best==null||bestCount<.18f*w*h)return null;
        int tl=best[0],tr=tl,br=tl,bl=tl;
        for(int p:best){
            if(sum(p,w)<sum(tl,w))tl=p;if(diff(p,w)>diff(tr,w))tr=p;
            if(sum(p,w)>sum(br,w))br=p;if(diff(p,w)<diff(bl,w))bl=p;
        }
        int[] corners={tl,tr,br,bl};float[] q=new float[8];
        for(int i=0;i<4;i++){q[i*2]=(float)(corners[i]%w)/(w-1);q[i*2+1]=(float)(corners[i]/w)/(h-1);}
        if(!valid(q))return null;
        // A complete document must not touch the frame, and the bright component must fill its quadrilateral.
        for(int p:corners){int x=p%w,y=p/w;if(x<=1||y<=1||x>=w-2||y>=h-2)return null;}
        float area=0;for(int i=0;i<4;i++){int j=(i+1)%4;area+=q[2*i]*q[2*j+1]-q[2*j]*q[2*i+1];}
        area*=.5f;
        if(area<.24f||area>.92f||bestCount/(area*w*h)<.58f)return null;
        return q;
    }
    private static int add(byte[] white,int[] queue,int tail,int p){if(white[p]==1){white[p]=2;queue[tail++]=p;}return tail;}
    private static int sum(int p,int w){return p%w+p/w;}
    private static int diff(int p,int w){return p%w-p/w;}
    public static int[] outSize(float[] q,int w,int h,int limit){
        if(!valid(q))throw new IllegalArgumentException("Invalid document corners");
        double ww=Math.max(dist(q,0,1,w,h),dist(q,2,3,w,h));
        double hh=Math.max(dist(q,0,3,w,h),dist(q,1,2,w,h));
        double s=Math.min(1,limit/Math.max(ww,hh));
        return new int[]{Math.max(32,(int)Math.round(ww*s)),Math.max(32,(int)Math.round(hh*s))};
    }
    private static double dist(float[] q,int i,int j,int w,int h){return Math.hypot((q[i*2]-q[j*2])*w,(q[i*2+1]-q[j*2+1])*h);}
}
