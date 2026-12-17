package com.nightscanners.android;

import java.util.ArrayDeque;
import java.util.ArrayList;
import java.util.List;

/** In-memory, time- and byte-bounded context history. No network or camera control. */
final class CoordinationBuffer {
    static final long HISTORY_MS=360000L;
    static final int MAX_BYTES=8*1024*1024, MAX_FRAMES=360, MAX_JPEG=32768;
    static final int WIDTH=320, HEIGHT=240;
    static final class Window {
        final long id,start,end;
        Window(long id,long start,long end){
            if(id<=0||start<=0||end<=start||end-start>90000L)throw new IllegalArgumentException("invalid advisory");
            this.id=id;this.start=start;this.end=end;
        }
    }
    static final class Frame {
        final long utc,mono;
        final byte[] jpeg;
        Frame(long utc,long mono,byte[] jpeg){this.utc=utc;this.mono=mono;this.jpeg=jpeg;}
    }
    private final ArrayDeque<Frame> history=new ArrayDeque<>();
    private int bytes;
    synchronized void clear(){history.clear();bytes=0;}
    private void evict(){bytes-=history.removeFirst().jpeg.length;}
    synchronized void add(long utc,long mono,byte[] jpeg){
        if(utc<=0||mono<0||jpeg==null||jpeg.length<16||jpeg.length>MAX_JPEG)return;
        Frame last=history.peekLast();
        if(last!=null){
            if(mono<=last.mono)return;
            if(Math.abs((utc-last.utc)-(mono-last.mono))>2000L||utc<=last.utc)clear();
            else if(mono-last.mono<900L)return;
        }
        history.addLast(new Frame(utc,mono,jpeg));bytes+=jpeg.length;
        while(!history.isEmpty()&&(history.size()>MAX_FRAMES||bytes>MAX_BYTES||mono-history.peekFirst().mono>HISTORY_MS))evict();
    }
    synchronized List<Frame> select(Window w){
        ArrayList<Frame> selected=new ArrayList<>();
        for(Frame f:history)if(f.utc>=w.start&&f.utc<=w.end)selected.add(f);
        if(selected.size()<=90)return selected;
        ArrayList<Frame> limited=new ArrayList<>();
        for(int i=0;i<90;i++)limited.add(selected.get((int)Math.round(i*(selected.size()-1)/89.0)));
        return limited;
    }
    synchronized int size(){return history.size();}
    synchronized int bytes(){return bytes;}
}
