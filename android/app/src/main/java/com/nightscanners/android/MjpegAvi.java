package com.nightscanners.android;
import java.io.ByteArrayOutputStream;
import java.nio.charset.StandardCharsets;
import java.util.List;
final class MjpegAvi {
    private static void u16(ByteArrayOutputStream b,int v){b.write(v&255);b.write((v>>>8)&255);}
    private static void u32(ByteArrayOutputStream b,long v){for(int i=0;i<4;i++)b.write((int)(v>>>(i*8))&255);}
    private static void tag(ByteArrayOutputStream b,String s){put(b,s.getBytes(StandardCharsets.US_ASCII));}
    private static void put(ByteArrayOutputStream b,byte[] v){b.write(v,0,v.length);}
    private static byte[] chunk(String id,byte[] p){ByteArrayOutputStream b=new ByteArrayOutputStream();tag(b,id);u32(b,p.length);put(b,p);if((p.length&1)!=0)b.write(0);return b.toByteArray();}
    private static byte[] list(String id,byte[] p){ByteArrayOutputStream b=new ByteArrayOutputStream();tag(b,id);put(b,p);return chunk("LIST",b.toByteArray());}
    static byte[] encode(List<byte[]> frames,int w,int h,int fps){
        if(frames.size()<3||frames.size()>90||w<16||h<16||w>1920||h>1080||fps<1||fps>CaptureTiming.TARGET_FPS)throw new IllegalArgumentException("video dimensions or count");
        int max=0;long total=0;
        for(byte[] f:frames){if(f.length<16||f.length>512*1024||(f[0]&255)!=255||(f[1]&255)!=216||(f[f.length-2]&255)!=255||(f[f.length-1]&255)!=217)throw new IllegalArgumentException("invalid JPEG");max=Math.max(max,f.length);total+=f.length+32;}
        if(total>8*1024*1024-8192)throw new IllegalArgumentException("clip too large");
        ByteArrayOutputStream av=new ByteArrayOutputStream();u32(av,1000000/fps);u32(av,(long)max*fps);u32(av,0);u32(av,0x10);u32(av,frames.size());u32(av,0);u32(av,1);u32(av,max);u32(av,w);u32(av,h);for(int i=0;i<4;i++)u32(av,0);
        ByteArrayOutputStream sh=new ByteArrayOutputStream();tag(sh,"vids");tag(sh,"MJPG");u32(sh,0);u16(sh,0);u16(sh,0);u32(sh,0);u32(sh,1);u32(sh,fps);u32(sh,0);u32(sh,frames.size());u32(sh,max);u32(sh,0xffffffffL);u32(sh,0);u16(sh,0);u16(sh,0);u16(sh,w);u16(sh,h);
        ByteArrayOutputStream sf=new ByteArrayOutputStream();u32(sf,40);u32(sf,w);u32(sf,h);u16(sf,1);u16(sf,24);tag(sf,"MJPG");u32(sf,(long)w*h*3);u32(sf,0);u32(sf,0);u32(sf,0);u32(sf,0);
        ByteArrayOutputStream sl=new ByteArrayOutputStream();put(sl,chunk("strh",sh.toByteArray()));put(sl,chunk("strf",sf.toByteArray()));
        ByteArrayOutputStream hd=new ByteArrayOutputStream();put(hd,chunk("avih",av.toByteArray()));put(hd,list("strl",sl.toByteArray()));
        ByteArrayOutputStream mov=new ByteArrayOutputStream();ByteArrayOutputStream ix=new ByteArrayOutputStream();
        for(byte[] f:frames){tag(ix,"00dc");u32(ix,0x10);u32(ix,mov.size()+4);u32(ix,f.length);put(mov,chunk("00dc",f));}
        ByteArrayOutputStream all=new ByteArrayOutputStream();tag(all,"AVI ");put(all,list("hdrl",hd.toByteArray()));put(all,list("movi",mov.toByteArray()));put(all,chunk("idx1",ix.toByteArray()));
        byte[] result=chunk("RIFF",all.toByteArray());
        if(result.length>8*1024*1024)throw new IllegalArgumentException("clip too large");
        return result;
    }
}
