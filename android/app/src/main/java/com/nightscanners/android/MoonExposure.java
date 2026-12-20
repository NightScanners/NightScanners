package com.nightscanners.android;

/** Bounded, localized lunar-glare metering; never changes original data. */
final class MoonExposure {
    static int direction(byte[] gray,int w,int h) {
        if(w<80||h<60||gray.length<(long)w*h)return 0;
        int[] all=new int[256],tiles=new int[96];
        int stride=Math.max(2,Math.min(w,h)/150),n=0,bright=0;
        for(int y=0;y<h;y+=stride)for(int x=0;x<w;x+=stride){
            int v=gray[y*w+x]&255;all[v]++;n++;
            if(v>=210){tiles[Math.min(7,y*8/h)*12+Math.min(11,x*12/w)]++;bright++;}
        }
        if(n==0||quantile(all,n,.5)>75||bright<3||bright>n*.06)return 0;
        int max=0;
        for(int i=1;i<tiles.length;i++)if(tiles[i]>tiles[max])max=i;
        if(tiles[max]<2)return 0;
        int cx=max%12,cy=max/12,cluster=0;
        for(int i=0;i<tiles.length;i++)if(Math.abs(i%12-cx)<=1&&Math.abs(i/12-cy)<=1)cluster+=tiles[i];
        if(cluster<bright*.50)return 0; // widely distributed brightness is not compact lunar glare
        int[] clean=new int[256];int m=0,sat=0;
        for(int y=0;y<h;y+=stride)for(int x=0;x<w;x+=stride){
            if(Math.abs(x*12./w-(cx+.5))<=1.5&&Math.abs(y*8./h-(cy+.5))<=1.5)continue;
            int v=gray[y*w+x]&255;clean[v]++;m++;if(v>=235)sat++;
        }
        if(m<.65*n)return 0;
        int med=quantile(clean,m,.5),p95=quantile(clean,m,.95);
        if(sat>m*.015||med>50||p95>100)return -1;
        if(med<22&&p95<55)return 1;
        return 2; // stable masked exposure, hold current
    }
    private static int quantile(int[] histogram,int n,double fraction){
        int count=0;for(int v=0;v<histogram.length;v++){count+=histogram[v];if(count>=n*fraction)return v;}return 255;
    }
    static int next(int current,int direction,int low,int high,double evStep){
        if(!(evStep>0)||Double.isNaN(evStep)||Double.isInfinite(evStep)||low>0||high<0)return current;
        int cap=Math.max(0,(int)Math.floor(1.0/evStep+1e-8));
        low=Math.max(low,-cap);high=Math.min(high,cap);
        int step=direction==2?0:direction==0?Integer.compare(0,current):Integer.compare(direction,0);
        return Math.max(low,Math.min(high,current+step));
    }
}

