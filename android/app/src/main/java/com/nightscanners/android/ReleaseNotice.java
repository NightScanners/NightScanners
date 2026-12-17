package com.nightscanners.android;

import android.content.Context;
import android.content.pm.PackageInfo;
import android.os.Build;
import java.io.ByteArrayOutputStream;
import java.io.InputStream;
import java.net.URL;
import java.nio.charset.StandardCharsets;
import javax.net.ssl.HttpsURLConnection;
import org.json.JSONObject;

/** Read-only release notification. Never installs packages or accesses station data. */
final class ReleaseNotice {
    static final String PACKAGE="com.nightscanners.android";
    static final String WEB_PAGE="https://nightscanners.com/android";
    static final String PLAY_PAGE="https://play.google.com/store/apps/details?id="+PACKAGE;
    static final String MANIFEST="https://nightscanners.com/releases/nightscanners-android-latest.json";
    static final int LIMIT=8192;

    static boolean installedFromPlay(Context c){
        try {
            String installer;
            if(Build.VERSION.SDK_INT>=30)installer=c.getPackageManager().getInstallSourceInfo(c.getPackageName()).getInstallingPackageName();
            else installer=c.getPackageManager().getInstallerPackageName(c.getPackageName());
            return "com.android.vending".equals(installer);
        } catch(Exception e){return false;}
    }
    static long installedVersion(Context c)throws Exception{
        PackageInfo p=c.getPackageManager().getPackageInfo(c.getPackageName(),0);
        return Build.VERSION.SDK_INT>=28?p.getLongVersionCode():p.versionCode;
    }
    static String availableVersion(JSONObject j,long installed)throws Exception{
        if(!PACKAGE.equals(j.optString("package"))||j.optInt("format")!=1)throw new IllegalArgumentException("Release channel");
        long code=j.getLong("version_code");
        String version=j.getString("version_name");
        if(code<1||code>2100000000L||!version.matches("[0-9]{1,4}\\.[0-9]{1,4}\\.[0-9]{1,4}"))throw new IllegalArgumentException("Release version");
        String expected="nightscanners-android-"+version+"-beta.apk";
        if(!expected.equals(j.getString("file"))||!j.getString("sha256").matches("[a-f0-9]{64}"))throw new IllegalArgumentException("Release metadata");
        return code>installed?version:null;
    }
    static String check(Context c)throws Exception{
        if(installedFromPlay(c))return null;
        HttpsURLConnection con=(HttpsURLConnection)new URL(MANIFEST).openConnection();
        con.setInstanceFollowRedirects(false);con.setConnectTimeout(5000);con.setReadTimeout(5000);
        con.setRequestProperty("Accept","application/json");
        con.setRequestProperty("User-Agent","NightScanners-Android-Release-Check");
        try{
            if(con.getResponseCode()!=200)throw new IllegalStateException("Release service");
            ByteArrayOutputStream out=new ByteArrayOutputStream();
            try(InputStream in=con.getInputStream()){
                byte[] b=new byte[2048];int n;
                while((n=in.read(b))!=-1){if(out.size()+n>LIMIT)throw new IllegalArgumentException("Release size");out.write(b,0,n);}
            }
            return availableVersion(new JSONObject(new String(out.toByteArray(),StandardCharsets.UTF_8)),installedVersion(c));
        }finally{con.disconnect();}
    }
}
