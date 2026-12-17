package com.nightscanners.android;

/** Bounded retry rules; a retry delay never grants permission to send media. */
final class RetryPolicy {
    static final int MAX_CAMERA_RETRIES=5;
    static final long METADATA_LIFETIME_MS=300000L;
    static final int MAX_PENDING_METADATA=12;
    static long cameraDelay(int attempt){
        if(attempt<1||attempt>MAX_CAMERA_RETRIES)throw new IllegalArgumentException("camera retry");
        return Math.min(30000L,2000L<<(attempt-1));
    }
    static boolean transientHttp(int code){
        return code==401||code==408||code==425||code==429||code>=500&&code<=599;
    }
    static long delay(int code,String reason,long hintSeconds,long fallbackSeconds){
        long seconds=Math.max(1,fallbackSeconds);
        if(code==429){
            seconds=Math.max(seconds,60);
            if("station_storage_limit".equals(reason)||"network_storage_limit".equals(reason)||"daily_station_limit".equals(reason))seconds=Math.max(seconds,3600);
        }
        if(code==401||code==403)seconds=Math.max(seconds,300);
        if(hintSeconds>0)seconds=Math.max(seconds,Math.min(86400,hintSeconds));
        return Math.min(86400,seconds)*1000L;
    }
    static boolean freshMetadata(long observed,long now){
        return observed>0&&now-observed>=0&&now-observed<=METADATA_LIFETIME_MS;
    }
}
