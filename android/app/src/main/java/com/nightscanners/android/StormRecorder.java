package com.nightscanners.android;

import java.io.File;
import java.io.FileOutputStream;
import java.time.Instant;
import java.util.ArrayDeque;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.List;
import java.util.Comparator;
import java.util.UUID;
import java.util.concurrent.ArrayBlockingQueue;
import java.util.concurrent.RejectedExecutionException;
import java.util.concurrent.ThreadPoolExecutor;
import java.util.concurrent.TimeUnit;

/** Records the frames already delivered by the rear camera, without a second camera session. */
final class StormRecorder {
    private static final int BUFFER_BYTES=3*1024*1024, SEGMENT_BYTES=4*1024*1024;
    private static final long LIMIT=1024L*1024*1024;
    private final File directory;
    private final ArrayDeque<RearCamera.Frame> before=new ArrayDeque<>();
    private final ThreadPoolExecutor writer=new ThreadPoolExecutor(1,1,0,TimeUnit.SECONDS,new ArrayBlockingQueue<>(2));
    private ArrayList<RearCamera.Frame> segment=new ArrayList<>();
    private int buffered,bytes;
    private boolean recording,closed;
    private volatile String error="";
    StormRecorder(File directory){this.directory=directory;}
    String status(){return !error.isEmpty()?error:recording?"Recording tornado warning":"Armed for tornado warnings";}
    synchronized void frame(RearCamera.Frame f,boolean armed,boolean warning){
        if(closed)return;
        if(!armed){finish();before.clear();buffered=0;recording=false;return;}
        if(warning){
            if(!recording){
                while(!before.isEmpty())append(before.removeFirst());
                buffered=0;
            }
            recording=true;append(f);
        }else{
            if(recording)finish();
            recording=false;before.addLast(f);buffered+=f.jpeg.length;
            while(!before.isEmpty()&&(f.monoMs-before.peekFirst().monoMs>2000||buffered>BUFFER_BYTES))
                buffered-=before.removeFirst().jpeg.length;
        }
    }
    private void append(RearCamera.Frame f){
        if(!segment.isEmpty()){
            RearCamera.Frame first=segment.get(0);
            if(f.monoMs-segment.get(segment.size()-1).monoMs>2000||f.width!=first.width||f.height!=first.height||segment.size()>=90||
               bytes+f.jpeg.length>SEGMENT_BYTES||f.monoMs-first.monoMs>=8000)finish();
        }
        segment.add(f);bytes+=f.jpeg.length;
    }
    private void finish(){
        List<RearCamera.Frame> batch=segment;segment=new ArrayList<>();bytes=0;
        if(batch.size()<3)return;
        try{writer.execute(()->save(batch));}
        catch(RejectedExecutionException e){error="Storm recording writer busy; segment skipped";}
    }
    synchronized void close(){if(closed)return;closed=true;finish();before.clear();writer.shutdown();}
    private void save(List<RearCamera.Frame> batch){
        File tmp=null;
        try{
            if(!directory.isDirectory()&&!directory.mkdirs())throw new java.io.IOException();
            File[] old=directory.listFiles((d,n)->n.endsWith(".avi"));
            if(old==null)throw new java.io.IOException();
            Arrays.sort(old,Comparator.comparingLong(File::lastModified));
            long used=0;for(File file:old)used+=file.length();
            for(File file:old){
                if(used+SEGMENT_BYTES+32768<=LIMIT&&directory.getUsableSpace()>128L*1024*1024)break;
                long size=file.length();if(file.delete())used-=size;
            }
            if(directory.getUsableSpace()<=128L*1024*1024||used+SEGMENT_BYTES+32768>LIMIT)throw new java.io.IOException();
            RearCamera.Frame first=batch.get(0),last=batch.get(batch.size()-1);
            int fps=(int)Math.max(1,Math.min(CaptureTiming.TARGET_FPS,Math.round((batch.size()-1)*1000.0/Math.max(1,last.monoMs-first.monoMs))));
            ArrayList<byte[]> frames=new ArrayList<>();for(RearCamera.Frame frame:batch)frames.add(frame.jpeg);
            byte[] data=MjpegAvi.encode(frames,first.width,first.height,fps);
            String name="storm-"+Instant.ofEpochMilli(first.utcMs).toString().replace(':','-')+"-"+UUID.randomUUID().toString().substring(0,8)+".avi";
            tmp=File.createTempFile(".segment-",".part",directory);
            try(FileOutputStream out=new FileOutputStream(tmp)){out.write(data);}
            File saved=new File(directory,name);
            if(!tmp.renameTo(saved)||saved.length()!=data.length)throw new java.io.IOException();
            File receipt=new File(directory,name+".receipt");
            File staging=File.createTempFile(".receipt-",".part",directory);
            try{
                try(FileOutputStream out=new FileOutputStream(staging)){
                    String text="["+first.utcMs+","+(first.utcMs+last.monoMs-first.monoMs)+","+batch.size()+"]";
                    out.write(text.getBytes(java.nio.charset.StandardCharsets.US_ASCII));
                }
                if(!staging.renameTo(receipt))throw new java.io.IOException();
            }finally{staging.delete();}
            error="";
        }catch(Exception e){error="Storm clip could not be saved; check available storage";}
        finally{if(tmp!=null)tmp.delete();}
    }
}
