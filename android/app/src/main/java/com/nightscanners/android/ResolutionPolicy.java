package com.nightscanners.android;

/** Supported-size ranking and conservative, bounded performance fallback. */
final class ResolutionPolicy {
    static final int FULL_HD=0,HD=1,STANDARD=2,MAX_TIER=STANDARD;
    static final int JPEG_LIMIT=320*1024;
    static long score(int w,int h,long frameNs,int tier){
        if(w<320||h<240||(w&1)!=0||(h&1)!=0||w/(double)h<1||w/(double)h>2.5||frameNs<0)return Long.MIN_VALUE;
        int maxW=tier==STANDARD?640:tier==HD?1280:1920;
        int maxH=tier==STANDARD?480:tier==HD?960:1080;
        if(w>maxW||h>maxH)return Long.MIN_VALUE;
        long pixels=(long)w*h;
        // Favor sizes whose advertised minimum frame duration permits 15 FPS.
        // Unknown minimum duration is allowed; actual capture speed is measured.
        long slow=frameNs>70_000_000L?4_000_000L:0;
        return pixels-slow;
    }
    static boolean shouldLower(int tier,double fps,long processed,long drops,long previousProcessed,long previousDrops,
                               long elapsedMs,boolean busy){
        if(tier>=MAX_TIER||busy||elapsedMs<20000||!Double.isFinite(fps)||fps<=0)return false;
        long n=processed-previousProcessed,d=drops-previousDrops;
        if(n<15||d<0)return false;
        // Require persistent low effective throughput AND processing pressure.
        // Low light alone is not a reason to force shorter exposures.
        return fps<8.5&&d>=8&&d/(double)(n+d)>.25;
    }
}
