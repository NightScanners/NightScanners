package com.nightscanners.android;

import java.util.Arrays;

/** Independent one-frame trigger. Shape cues only, never meteor identification. */
final class ShortEventDetector {
    static final int W=320,H=240,N=W*H;
    static final class Probe {
        final String hint;
        final double length,elongation,peak,brightness;
        Probe(String h,double l,double e,double p,double b){hint=h;length=l;elongation=e;peak=p;brightness=b;}
    }
    private final int[] histogram=new int[511],absHist=new int[256],queue=new int[N];
    private final boolean[] mask=new boolean[N];
    private final int[] delta=new int[N];
    private static int median(int[] hist,int count){
        int sum=0;for(int i=0;i<hist.length;i++){sum+=hist[i];if(sum>count/2)return i;}
        return hist.length-1;
    }
    private boolean shape(byte[] a){return a!=null&&a.length==N;}
    Probe probe(byte[] now,byte[] previous,byte[] older){
        if(!shape(now)||!shape(previous)||!shape(older))return null;
        Arrays.fill(absHist,0);Arrays.fill(histogram,0);
        int priorChange=0;
        for(int i=0;i<N;i++){
            int p=previous[i]&255,d=p-(older[i]&255);
            absHist[p]++;histogram[d+255]++;
            if(Math.abs(d)>15)priorChange++;
        }
        if(median(absHist,N)>100||Math.abs(median(histogram,N)-255)>8||priorChange>N*.12)return null;
        Arrays.fill(histogram,0);int positive=0,peak=0;
        for(int i=0;i<N;i++){
            int d=(now[i]&255)-(previous[i]&255);
            delta[i]=d;histogram[d+255]++;if(d>=18)positive++;peak=Math.max(peak,d);
        }
        int med=median(histogram,N)-255;
        if(med>=24&&positive>=N*.65)return new Probe("flash_onset",0,0,peak,med);
        if(Math.abs(med)>8)return null;
        Arrays.fill(absHist,0);
        for(int d:delta)absHist[Math.min(255,Math.abs(d-med))]++;
        double noise=Math.max(1.,1.4826*median(absHist,N));
        if(noise>8)return null;
        double gate=Math.max(18.,6*noise);
        int changed=0;
        for(int i=0;i<N;i++){
            if(Math.abs(delta[i]-med)>=gate)changed++;
            mask[i]=delta[i]-med>=gate&&(now[i]&255)-(older[i]&255)>=gate;
        }
        if(changed>N*.04)return null;
        Probe best=null;double bestFlux=0,secondFlux=0;int count=0;
        for(int i=0;i<N;i++){
            if(!mask[i])continue;
            if(++count>100)return null;
            int head=0,tail=1,minX=W,maxX=0,minY=H,maxY=0,maxDelta=0;queue[0]=i;mask[i]=false;
            double sx=0,sy=0,sxx=0,syy=0,sxy=0,flux=0;
            while(head<tail){
                int j=queue[head++],x=j%W,y=j/W;
                sx+=x;sy+=y;sxx+=(double)x*x;syy+=(double)y*y;sxy+=(double)x*y;
                flux+=delta[j];maxDelta=Math.max(maxDelta,delta[j]);
                minX=Math.min(minX,x);maxX=Math.max(maxX,x);minY=Math.min(minY,y);maxY=Math.max(maxY,y);
                for(int yy=Math.max(0,y-1);yy<=Math.min(H-1,y+1);yy++)for(int xx=Math.max(0,x-1);xx<=Math.min(W-1,x+1);xx++){
                    int k=yy*W+xx;if(mask[k]){mask[k]=false;queue[tail++]=k;}
                }
            }
            int w=maxX-minX+1,h=maxY-minY+1;
            if(tail<8||tail>420||Math.max(w,h)<10||Math.max(w,h)>130||minX<2||minY<2||maxX>W-3||maxY>H-3||flux<350)continue;
            double vx=(sxx-sx*sx/tail)/(tail-1),vy=(syy-sy*sy/tail)/(tail-1),cov=(sxy-sx*sy/tail)/(tail-1);
            double root=Math.hypot(vx-vy,2*cov);
            double length=4*Math.sqrt(Math.max(0,(vx+vy+root)/2));
            double width=4*Math.sqrt(Math.max(.16,(vx+vy-root)/2));
            double elongation=length/Math.max(1,width);
            if(length<12||length>150||elongation<4||width>8)continue;
            Probe value=new Probe("brief_streak_candidate",length,Math.min(100,elongation),maxDelta,0);
            if(flux>bestFlux){secondFlux=bestFlux;bestFlux=flux;best=value;}
            else secondFlux=Math.max(secondFlux,flux);
        }
        return best!=null&&secondFlux<.7*bestFlux?best:null;
    }
    boolean returned(byte[] now,byte[] reference){
        if(!shape(now)||!shape(reference))return false;
        Arrays.fill(histogram,0);int change=0;
        for(int i=0;i<N;i++){int d=(now[i]&255)-(reference[i]&255);histogram[d+255]++;if(Math.abs(d)>15)change++;}
        return Math.abs(median(histogram,N)-255)<=8&&change<=N*.1;
    }
}
