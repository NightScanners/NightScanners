package com.nightscanners.android;
import java.io.*;
import java.util.*;
import java.nio.charset.StandardCharsets;
final class LocalRecordings {
    static boolean eventFile(File f){return f.isFile()&&f.getName().matches("android_[A-Za-z0-9_-]{16}\\.(avi|jpg|json)");}
    private static void writeLocal(File file,byte[] bytes)throws java.io.IOException{
        File temp=new File(file.getParentFile(),"."+file.getName()+".tmp");
        try{
            try(FileOutputStream out=new FileOutputStream(temp)){out.write(bytes);}
            if(!temp.renameTo(file))throw new java.io.IOException("recording rename failed");
        }finally{temp.delete();}
    }
    static synchronized boolean save(File filesDir,SkyScience.Event e,java.util.function.BooleanSupplier allowed){
        if(!allowed.getAsBoolean()||!e.id.matches("android_[A-Za-z0-9_-]{16}")||
                (e.avi==null&&e.trigger==null)||e.avi!=null&&e.avi.length>8*1024*1024||
                e.trigger!=null&&e.trigger.length>ResolutionPolicy.JPEG_LIMIT||e.recording==null)return false;
        File dir=new File(filesDir,"recordings");if(!dir.exists()&&!dir.mkdirs())return false;
        File avi=new File(dir,e.id+".avi"),jpg=new File(dir,e.id+".jpg"),json=new File(dir,e.id+".json");
        try{
            if(e.avi!=null)writeLocal(avi,e.avi);
            if(e.trigger!=null)writeLocal(jpg,e.trigger);
            byte[] meta=e.recording.toString().getBytes(StandardCharsets.UTF_8);
            if(meta.length>32768)throw new java.io.IOException("metadata limit");
            writeLocal(json,meta);
        }catch(Exception ignored){avi.delete();jpg.delete();json.delete();return false;}
        if(!allowed.getAsBoolean()){avi.delete();jpg.delete();json.delete();return false;}
        File[] files=dir.listFiles(LocalRecordings::eventFile);
        if(files!=null){
            Arrays.sort(files,Comparator.comparingLong(File::lastModified).reversed());
            Map<String,Long> totals=new LinkedHashMap<>();
            for(File f:files){
                String id=f.getName().substring(0,f.getName().lastIndexOf('.'));
                totals.put(id,totals.getOrDefault(id,0L)+f.length());
            }
            long total=0;int i=0;
            for(Map.Entry<String,Long> row:totals.entrySet()){
                total+=row.getValue();
                if(i++>=20||total>64L*1024*1024){
                    for(String ext:new String[]{".avi",".jpg",".json"})new File(dir,row.getKey()+ext).delete();
                }
            }
        }
        return json.isFile()&&(avi.isFile()||jpg.isFile());
    }
}
