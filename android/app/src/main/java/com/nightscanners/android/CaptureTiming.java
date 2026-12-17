package com.nightscanners.android;

import java.util.ArrayDeque;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.List;

/** Host-receipt timing and bounded compressed-frame history, independent of Android APIs. */
final class CaptureTiming {
    static final int TARGET_FPS=15;
    static final long SAMPLE_INTERVAL_MS=65;
    static final int MAX_CLIP_FRAMES=90,MAX_CLIP_BYTES=7*1024*1024;
    static final class Timed {
        final long time; final byte[] jpeg;
        Timed(long time,byte[] jpeg){this.time=time;this.jpeg=jpeg;}
    }
    static final class Ring {
        private final ArrayDeque<Timed> frames=new ArrayDeque<>();
        private long bytes;
        void add(long t,byte[] jpeg){
            if(jpeg==null||jpeg.length==0||jpeg.length>ResolutionPolicy.JPEG_LIMIT)return;
            trim(t);
            if(!frames.isEmpty()&&t<=frames.peekLast().time)return;
            frames.addLast(new Timed(t,jpeg));bytes+=jpeg.length;
            while(frames.size()>32||bytes>5*1024*1024L)remove();
        }
        private void remove(){bytes-=frames.removeFirst().jpeg.length;}
        void trim(long now){while(!frames.isEmpty()&&now-frames.peekFirst().time>2000)remove();}
        List<Timed> before(long now,boolean fullRate){
            trim(now);
            ArrayList<Timed> selected=new ArrayList<>();long total=0,last=Long.MAX_VALUE;
            // Prefer the newest pre-event frames; retain at most 2.5 MiB before the trigger.
            java.util.Iterator<Timed> it=frames.descendingIterator();
            while(it.hasNext()){
                Timed f=it.next();
                if(f.time>=now||(!fullRate&&last!=Long.MAX_VALUE&&last-f.time<110))continue;
                if(total+f.jpeg.length>2560*1024L||selected.size()>=30)break;
                selected.add(f);total+=f.jpeg.length;last=f.time;
            }
            java.util.Collections.reverse(selected);return selected;
        }
    }
    static final class Clip {
        final ArrayList<byte[]> frames=new ArrayList<>();
        final ArrayList<Long> times=new ArrayList<>();
        private long bytes;
        boolean add(long time,byte[] jpeg){
            if(jpeg==null||jpeg.length==0||jpeg.length>ResolutionPolicy.JPEG_LIMIT||frames.size()>=MAX_CLIP_FRAMES||
                    bytes+jpeg.length>MAX_CLIP_BYTES||(!times.isEmpty()&&time<=times.get(times.size()-1)))return false;
            frames.add(jpeg);times.add(time);bytes+=jpeg.length;return true;
        }
        void seed(List<Timed> before){for(Timed f:before)if(!add(f.time,f.jpeg))break;}
        int size(){return frames.size();}
        int playbackFps(){
            if(times.size()<2)return 1;
            long span=times.get(times.size()-1)-times.get(0);
            if(span<=0)return 1;
            return Math.max(1,Math.min(TARGET_FPS,(int)Math.round((times.size()-1)*1000.0/span)));
        }
        long[] offsets(){
            long[] out=new long[times.size()];
            for(int i=0;i<out.length;i++)out[i]=times.get(i)-times.get(0);
            return out;
        }
        long maxGap(){
            long gap=0;for(int i=1;i<times.size();i++)gap=Math.max(gap,times.get(i)-times.get(i-1));return gap;
        }
    }
    static final class Rate {
        private final ArrayDeque<Long> times=new ArrayDeque<>();
        private long previous=-1,processed,late;
        void accept(long t){
            if(previous>=0&&t<=previous)return;
            if(previous>=0&&t-previous>Math.round(2500.0/TARGET_FPS))late++;
            previous=t;processed++;times.addLast(t);
            while(times.size()>90||(!times.isEmpty()&&t-times.peekFirst()>8000))times.removeFirst();
        }
        Snapshot snapshot(){
            long[] a=new long[times.size()];int i=0;for(Long t:times)a[i++]=t;
            double fps=a.length>1?1000.0*(a.length-1)/(a[a.length-1]-a[0]):0;
            long[] gaps=new long[Math.max(0,a.length-1)];
            for(i=0;i<gaps.length;i++)gaps[i]=a[i+1]-a[i];
            Arrays.sort(gaps);
            long p95=gaps.length==0?0:gaps[Math.max(0,(int)Math.ceil(.95*gaps.length)-1)];
            return new Snapshot(Math.min(120,fps),p95,processed,late);
        }
    }
    static final class Snapshot {
        final double measuredFps;final long gapP95,processed,late;
        Snapshot(double f,long g,long p,long l){measuredFps=f;gapP95=g;processed=p;late=l;}
    }
}
