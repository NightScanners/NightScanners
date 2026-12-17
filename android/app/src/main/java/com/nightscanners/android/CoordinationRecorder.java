package com.nightscanners.android;

import android.graphics.Bitmap;
import java.io.ByteArrayOutputStream;
import java.time.Instant;
import java.util.ArrayList;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.concurrent.ArrayBlockingQueue;
import java.util.concurrent.ThreadPoolExecutor;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.RejectedExecutionException;
import org.json.JSONArray;
import org.json.JSONObject;

/** Voluntary, foreground-only local preservation of low-rate context frames. */
final class CoordinationRecorder {
    private final Reporter reporter;
    private final SkyScience.Listener listener;
    private final CoordinationBuffer buffer=new CoordinationBuffer();
    private final ThreadPoolExecutor worker=new ThreadPoolExecutor(1,1,0L,TimeUnit.MILLISECONDS,new ArrayBlockingQueue<>(1));
    private final LinkedHashSet<Long> handled=new LinkedHashSet<>();
    private final java.util.ArrayDeque<Long> savedTimes=new java.util.ArrayDeque<>();
    private volatile boolean active=true;
    private long last=-1000L;
    CoordinationRecorder(Reporter reporter,SkyScience.Listener listener){this.reporter=reporter;this.listener=listener;}
    void stop(){active=false;worker.shutdownNow();buffer.clear();}
    void onFrame(RearCamera.Frame f){
        if(!active||f.monoMs-last<1000L)return;
        last=f.monoMs;
        try{worker.execute(()->{
            if(!active)return;
            if(!reporter.coordinationReady()){buffer.clear();return;}
            try{
                byte[] image=sample(f);
                if(!active||!reporter.coordinationReady()){buffer.clear();return;}
                if(image!=null)buffer.add(f.utcMs,f.monoMs,image);
                preserve(f);
            }catch(Exception ignored){/* Optional context must not interrupt ordinary UAP detection. */}
        });}catch(RejectedExecutionException ignored){}
    }
    private static byte[] sample(RearCamera.Frame f){
        if(f.width<16||f.height<16||f.luma==null||f.luma.length<(long)f.width*f.height)return null;
        int w=CoordinationBuffer.WIDTH,h=CoordinationBuffer.HEIGHT;
        double scale=Math.min(w/(double)f.width,h/(double)f.height);
        int sw=Math.max(1,(int)Math.round(f.width*scale)),sh=Math.max(1,(int)Math.round(f.height*scale));
        int dx=(w-sw)/2,dy=(h-sh)/2;
        int[] pixels=new int[w*h];java.util.Arrays.fill(pixels,0xff000000);
        for(int y=0;y<sh;y++){
            int sy=Math.min(f.height-1,(int)((y+.5)*f.height/sh));
            for(int x=0;x<sw;x++){
                int sx=Math.min(f.width-1,(int)((x+.5)*f.width/sw));
                int g=f.luma[sy*f.width+sx]&255;
                pixels[(y+dy)*w+x+dx]=0xff000000|(g<<16)|(g<<8)|g;
            }
        }
        Bitmap b=Bitmap.createBitmap(pixels,w,h,Bitmap.Config.ARGB_8888);
        try{
            for(int q:new int[]{75,55,35}){
                ByteArrayOutputStream out=new ByteArrayOutputStream();
                if(b.compress(Bitmap.CompressFormat.JPEG,q,out)&&out.size()<=CoordinationBuffer.MAX_JPEG)return out.toByteArray();
            }
            return null;
        }finally{b.recycle();}
    }
    private void remember(long id){handled.add(id);while(handled.size()>64)handled.remove(handled.iterator().next());}
    private void preserve(RearCamera.Frame f)throws Exception{
        while(!savedTimes.isEmpty()&&f.monoMs-savedTimes.peekFirst()>=3600000L)savedTimes.removeFirst();
        for(CoordinationBuffer.Window window:reporter.coordinationWindows()){
            if(!active||!reporter.coordinationReady()||savedTimes.size()>=5)return;
            if(handled.contains(window.id)||window.end>f.utcMs)continue;
            if(f.utcMs-window.end>CoordinationBuffer.HISTORY_MS){remember(window.id);continue;}
            List<CoordinationBuffer.Frame> frames=buffer.select(window);
            if(frames.size()<3){if(f.utcMs-window.end>5000L)remember(window.id);continue;}
            ArrayList<byte[]> jpegs=new ArrayList<>();
            JSONArray offsets=new JSONArray();
            long first=frames.get(0).utc,end=frames.get(frames.size()-1).utc,previous=first,gap=0;
            for(CoordinationBuffer.Frame frame:frames){
                jpegs.add(frame.jpeg);offsets.put(frame.utc-first);
                gap=Math.max(gap,frame.utc-previous);previous=frame.utc;
            }
            byte[] avi=MjpegAvi.encode(jpegs,CoordinationBuffer.WIDTH,CoordinationBuffer.HEIGHT,1);
            boolean partial=first-window.start>2500L||window.end-end>2500L||gap>2500L;
            String id="android_"+StationIdentity.randomUrl(12);
            JSONObject metrics=new JSONObject().put("kind","insufficient_track").put("sample_count",0)
                .put("screening","no_consistent_track").put("transient_hint","coordinated_context");
            JSONObject meta=new JSONObject().put("event_id",id).put("observed_at",Instant.ofEpochMilli(first).toString())
                .put("image_metrics",metrics).put("duration_seconds",(end-first)/1000.0)
                .put("coordination_window_id",window.id).put("requested_start_utc",Instant.ofEpochMilli(window.start).toString())
                .put("requested_end_utc",Instant.ofEpochMilli(window.end).toString())
                .put("last_frame_utc",Instant.ofEpochMilli(end).toString())
                .put("frame_offsets_ms",offsets).put("max_frame_gap_ms",gap).put("playback_fps",1)
                .put("context_partial",partial).put("coordination_local_only",true)
                .put("timing","Host-receipt timestamps; sampled grayscale context; not original full-rate video or evidence of motion.");
            if(active&&reporter.coordinationReady()&&listener.event(new SkyScience.Event(id,first,(end-first)/1000.0,
                avi,metrics,null,null,meta,jpegs.get(0))))savedTimes.addLast(f.monoMs);
            remember(window.id);
        }
    }
}
