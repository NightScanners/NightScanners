package com.nightscanners.android;

import android.app.PendingIntent;
import android.app.job.*;
import android.content.*;
import android.content.pm.*;
import android.os.Build;
import java.io.*;
import java.net.URL;
import java.security.MessageDigest;
import java.util.Arrays;
import java.util.Locale;
import javax.net.ssl.HttpsURLConnection;
import org.json.JSONObject;

public final class UpdateJob extends JobService {
    static final int PERIODIC=9101, IMMEDIATE=9102;
    private static final Object LOCK=new Object();
    static SharedPreferences prefs(Context c){return c.getSharedPreferences("website_updates",MODE_PRIVATE);}
    static boolean enabled(Context c){return prefs(c).getBoolean("enabled",false)&&!ReleaseNotice.installedFromPlay(c);}
    static void status(Context c,String value){prefs(c).edit().putString("status",value).apply();}
    static boolean schedule(Context c,boolean periodic){
        try{
        JobInfo.Builder b=new JobInfo.Builder(periodic?PERIODIC:IMMEDIATE,new ComponentName(c,UpdateJob.class));
        b.setRequiredNetworkType(JobInfo.NETWORK_TYPE_ANY);
        if(periodic)b.setPeriodic(6*60*60*1000L).setPersisted(true);else b.setMinimumLatency(0);
        if(c.getSystemService(JobScheduler.class).schedule(b.build())==JobScheduler.RESULT_SUCCESS)return true;
        }catch(RuntimeException ignored){}
        status(c,"Android could not schedule updates. Reopen Automatic updates and try again.");
        return false;
    }
    @Override public boolean onStartJob(JobParameters params){
        new Thread(()->{boolean retry=false;
            try{synchronized(LOCK){check();}}
            catch(Exception e){status(this,"Update check failed. Android will retry.");retry=true;}
            jobFinished(params,retry);
        },"NightScannersUpdater").start();return true;
    }
    @Override public boolean onStopJob(JobParameters p){return enabled(this);}
    private static byte[] fetch(String address,int limit)throws Exception{
        HttpsURLConnection c=(HttpsURLConnection)new URL(address).openConnection();
        c.setInstanceFollowRedirects(false);c.setConnectTimeout(8000);c.setReadTimeout(12000);
        try{
            if(c.getResponseCode()!=200||c.getContentLengthLong()>limit)throw new IOException("release response");
            try(InputStream in=c.getInputStream(); ByteArrayOutputStream out=new ByteArrayOutputStream()){
                byte[] buffer=new byte[8192];int n;
                while((n=in.read(buffer))!=-1){if(n>limit-out.size())throw new IOException("release size");out.write(buffer,0,n);}
                return out.toByteArray();
            }
        }finally{c.disconnect();}
    }
    private static String digest(byte[] data)throws Exception{
        StringBuilder s=new StringBuilder();for(byte b:MessageDigest.getInstance("SHA-256").digest(data))
            s.append(String.format(Locale.ROOT,"%02x",b&255));return s.toString();
    }
    @SuppressWarnings("deprecation")
    private void check()throws Exception{
        if(!enabled(this))return;
        if(!getPackageManager().canRequestPackageInstalls()){status(this,"Allow NightScanners to install its own updates in Android Settings.");return;}
        PackageInstaller installer=getPackageManager().getPackageInstaller();
        int previous=prefs(this).getInt("session",-1);
        if(previous>=0&&installer.getSessionInfo(previous)!=null){
            if(System.currentTimeMillis()-prefs(this).getLong("started",0)<24*3600000L)return;
            installer.abandonSession(previous);
        }
        JSONObject m=new JSONObject(new String(fetch(ReleaseNotice.MANIFEST,8192),"UTF-8"));
        if(ReleaseNotice.availableVersion(m,ReleaseNotice.installedVersion(this))==null){status(this,"You have the latest website release.");return;}
        byte[] bytes=fetch("https://nightscanners.com/releases/"+m.getString("file"),8*1024*1024);
        if(!digest(bytes).equals(m.getString("sha256")))throw new IOException("checksum mismatch");
        File file=File.createTempFile("ns-update-",".apk",getCacheDir());
        try{
            try(FileOutputStream out=new FileOutputStream(file)){out.write(bytes);}
            PackageManager pm=getPackageManager();
            PackageInfo candidate=pm.getPackageArchiveInfo(file.getAbsolutePath(),PackageManager.GET_SIGNATURES);
            PackageInfo installed=pm.getPackageInfo(getPackageName(),PackageManager.GET_SIGNATURES);
            if(candidate==null||!getPackageName().equals(candidate.packageName)||candidate.versionCode!=m.getLong("version_code")
                ||!m.getString("version_name").equals(candidate.versionName)||candidate.signatures==null||candidate.signatures.length!=1
                ||!Arrays.equals(candidate.signatures,installed.signatures))throw new IOException("release identity");
        }finally{file.delete();}
        if(!enabled(this))return;
        PackageInstaller.SessionParams params=new PackageInstaller.SessionParams(PackageInstaller.SessionParams.MODE_FULL_INSTALL);
        params.setAppPackageName(getPackageName());params.setSize(bytes.length);
        if(Build.VERSION.SDK_INT>=31)params.setRequireUserAction(PackageInstaller.SessionParams.USER_ACTION_NOT_REQUIRED);
        int id=installer.createSession(params);
        try(PackageInstaller.Session session=installer.openSession(id)){
            try(OutputStream out=session.openWrite("base.apk",0,bytes.length)){out.write(bytes);session.fsync(out);}
            if(!enabled(this)){session.abandon();return;}
            Intent callback=new Intent(this,UpdateResult.class).setAction("com.nightscanners.android.UPDATE_RESULT");
            int flags=PendingIntent.FLAG_UPDATE_CURRENT|(Build.VERSION.SDK_INT>=31?PendingIntent.FLAG_MUTABLE:0);
            prefs(this).edit().putInt("session",id).putLong("started",System.currentTimeMillis()).commit();
            status(this,"Handed signed update to Android.");
            session.commit(PendingIntent.getBroadcast(this,id,callback,flags).getIntentSender());
        }catch(Exception e){try{installer.abandonSession(id);}catch(RuntimeException ignored){}throw e;}
    }
}
