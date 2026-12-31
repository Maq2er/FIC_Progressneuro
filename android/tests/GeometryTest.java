package ru.progressneuro.fic.mobile;
import java.util.Arrays;
public final class GeometryTest{
 static int n=0;
 static void check(boolean b,String label){if(!b)throw new AssertionError(label);System.out.println("OK "+label);n++;}
 static boolean inside(float[] q,float x,float y){for(int i=0;i<4;i++){int j=(i+1)%4;float ax=q[2*j]-q[2*i],ay=q[2*j+1]-q[2*i+1];if(ax*(y-q[2*i+1])-ay*(x-q[2*i])<0)return false;}return true;}
 static int[] fixture(float[] q,int w,int h,int bg){int[] im=new int[w*h];Arrays.fill(im,bg);for(int y=0;y<h;y++)for(int x=0;x<w;x++){float xx=(float)x/(w-1),yy=(float)y/(h-1);if(inside(q,xx,yy))im[y*w+x]=0xffeeeeee;}return im;}
 public static void main(String[] args){
  check(Geometry.valid(Geometry.full()),"full page valid");
  check(!Geometry.valid(new float[]{0,0,1,1,1,0,0,1}),"reject crossing corners");
  check(!Geometry.valid(new float[]{0,0,.1f,0,.1f,.1f,0,.1f}),"reject tiny crop");
  check(!Geometry.valid(new float[]{Float.NaN,0,1,0,1,1,0,1}),"reject NaN");
  check(!Geometry.valid(new float[]{-.1f,0,1,0,1,1,0,1}),"reject outside corners");
  check(Geometry.outSize(Geometry.full(),4000,3000,2400)[0]==2400,"cap large image width");
  check(Geometry.outSize(Geometry.full(),3000,4000,2400)[1]==2400,"cap large image height");
  int w=200,h=220;
  float[] q={.2f,.15f,.84f,.12f,.9f,.83f,.15f,.87f};
  float[] found=Geometry.detect(fixture(q,w,h,0xff333333),w,h);
  check(found!=null,"detect skew perspective on dark background");
  for(int i=0;i<8;i++)check(Math.abs(q[i]-found[i])<.025f,"corner "+i+" near expected");
  check(Geometry.detect(fixture(q,w,h,0xffe6e6e6),w,h)==null,"uncertain bright background: no crop");
  check(Geometry.detect(fixture(Geometry.full(),w,h,0xff333333),w,h)==null,"page touches frame: no crop");
  int[] dark=new int[w*h];Arrays.fill(dark,0xff222222);
  check(Geometry.detect(dark,w,h)==null,"no sheet: no crop");
  check(!Geometry.valid(null),"reject null");
  System.out.println("Passed: "+n);
 }
}
