package com.nightscanners.android;

import android.Manifest;
import android.annotation.SuppressLint;
import android.content.Context;
import android.content.pm.PackageManager;
import android.location.Location;
import android.location.LocationListener;
import android.location.LocationManager;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.os.SystemClock;

/** A single fresh foreground GPS fix. Never reads a location history or sends it anywhere. */
final class StationGps implements LocationListener {
    static final long TIMEOUT_MS=30000L;
    static final long MAX_AGE_MS=30000L;
    static final float MAX_ACCURACY_M=100f;
    interface Result {
        void located(double latitude,double longitude,float accuracy);
        void unavailable(String reason);
    }
    private final Context context;
    private final Handler main=new Handler(Looper.getMainLooper());
    private LocationManager manager;
    private Result callback;
    private boolean active;
    private final Runnable timeout=()->fail("No fresh GPS fix within 30 seconds. Use manual coordinates or report without calibration.");

    StationGps(Context c){context=c;}
    static boolean usable(double lat,double lon,float accuracy,long ageMs,boolean mock){
        return !mock&&Double.isFinite(lat)&&Double.isFinite(lon)&&lat>=-90&&lat<=90&&lon>=-180&&lon<=180
            &&Float.isFinite(accuracy)&&accuracy>0&&accuracy<=MAX_ACCURACY_M&&ageMs>=0&&ageMs<=MAX_AGE_MS;
    }

    @SuppressLint("MissingPermission")
    void start(Result result){
        cancel();
        callback=result;active=true;
        if(context.checkSelfPermission(Manifest.permission.ACCESS_FINE_LOCATION)!=PackageManager.PERMISSION_GRANTED){
            fail("Precise location is not granted. Approximate coordinates are not used for GPS calibration.");return;
        }
        try{
            manager=(LocationManager)context.getSystemService(Context.LOCATION_SERVICE);
            if(manager==null||!manager.isProviderEnabled(LocationManager.GPS_PROVIDER)){
                fail("GPS is off or unavailable. Enable device location, or enter coordinates manually.");return;
            }
            main.postDelayed(timeout,TIMEOUT_MS);
            manager.requestLocationUpdates(LocationManager.GPS_PROVIDER,1000L,0f,this,Looper.getMainLooper());
        }catch(SecurityException|IllegalArgumentException e){fail("GPS is unavailable. No location was collected.");}
        catch(RuntimeException e){fail("Could not obtain GPS location.");}
    }
    @Override public void onLocationChanged(Location fix){
        if(!active||fix==null||!fix.hasAccuracy()||!LocationManager.GPS_PROVIDER.equals(fix.getProvider()))return;
        if(context.checkSelfPermission(Manifest.permission.ACCESS_FINE_LOCATION)!=PackageManager.PERMISSION_GRANTED){
            fail("Location permission was revoked.");return;
        }
        long age=(SystemClock.elapsedRealtimeNanos()-fix.getElapsedRealtimeNanos())/1000000L;
        if(!usable(fix.getLatitude(),fix.getLongitude(),fix.getAccuracy(),age,fix.isFromMockProvider()))return;
        Result r=callback;
        cancel();
        if(r!=null)r.located(fix.getLatitude(),fix.getLongitude(),fix.getAccuracy());
    }
    @Override public void onProviderDisabled(String provider){if(LocationManager.GPS_PROVIDER.equals(provider))fail("GPS was disabled.");}
    @Override public void onProviderEnabled(String provider){}
    @Override public void onStatusChanged(String provider,int status,Bundle extras){}
    private void fail(String reason){
        if(!active)return;
        Result r=callback;cancel();if(r!=null)r.unavailable(reason);
    }
    void cancel(){
        active=false;callback=null;main.removeCallbacks(timeout);
        if(manager!=null){try{manager.removeUpdates(this);}catch(RuntimeException ignored){}manager=null;}
    }
}
