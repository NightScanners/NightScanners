package com.nightscanners.android;

import android.content.Context;
import android.hardware.Sensor;
import android.hardware.SensorEvent;
import android.hardware.SensorEventListener;
import android.hardware.SensorManager;
import android.os.Handler;
import android.os.Looper;
import android.os.SystemClock;
import org.json.JSONObject;
import android.widget.TextView;
import java.util.Arrays;
import java.util.LinkedHashMap;
import java.util.Locale;
import java.util.Map;

/** Experimental station instrumentation. No network, no permission requests, no background collection. */
final class StationSensors implements SensorEventListener {
    private static final int[] TYPES = {
        Sensor.TYPE_ACCELEROMETER, Sensor.TYPE_LINEAR_ACCELERATION, Sensor.TYPE_GYROSCOPE,
        Sensor.TYPE_MAGNETIC_FIELD, Sensor.TYPE_GRAVITY, Sensor.TYPE_ROTATION_VECTOR,
        Sensor.TYPE_PRESSURE, Sensor.TYPE_LIGHT, Sensor.TYPE_PROXIMITY,
        Sensor.TYPE_AMBIENT_TEMPERATURE, Sensor.TYPE_RELATIVE_HUMIDITY
    };
    private final SensorManager manager;
    private final TextView view;
    private final Handler handler = new Handler(Looper.getMainLooper());
    private final Map<Integer,float[]> readings = new LinkedHashMap<>();
    private final Map<Integer,Long> times = new LinkedHashMap<>();
    private final Map<Integer,String> labels = new LinkedHashMap<>();
    private boolean active;
    private double peak,reportPeak;
    private final Runnable redraw = new Runnable() {
        @Override public void run() {
            if (!active) return;
            StringBuilder b = new StringBuilder("Experimental local sensors");
            if (labels.isEmpty()) b.append("\nNo supported sensors available.");
            for (Map.Entry<Integer,String> item:labels.entrySet()) {
                b.append("\n").append(item.getValue()).append(": ");
                float[] v=readings.get(item.getKey());
                if(v==null)b.append("waiting");
                else for(int i=0;i<v.length;i++)b.append(i==0?"":" / ").append(String.format(Locale.ROOT,"%.2f",v[i]));
            }
            b.append(String.format(Locale.ROOT,"\nRecent vibration proxy (m/s²): %.3f",peak));
            peak=0;
            view.setText(b.toString());
            handler.postDelayed(this,1000);
        }
    };
    StationSensors(Context c,TextView v){manager=(SensorManager)c.getSystemService(Context.SENSOR_SERVICE);view=v;}
    void start(){
        if(active)return;
        active=true; peak=0;reportPeak=0;
        if(manager!=null) for(int type:TYPES) try{
            Sensor s=manager.getDefaultSensor(type);
            if(s!=null && manager.registerListener(this,s,
                type==Sensor.TYPE_ACCELEROMETER||type==Sensor.TYPE_LINEAR_ACCELERATION?50000:200000))
                labels.put(type,label(type));
        }catch(RuntimeException ignored){ }
        handler.post(redraw);
    }
    void stop(){
        active=false;handler.removeCallbacks(redraw);
        if(manager!=null)manager.unregisterListener(this);
        readings.clear();times.clear();labels.clear();peak=0;reportPeak=0;
    }
    @Override public void onSensorChanged(SensorEvent event){
        if(!active||!labels.containsKey(event.sensor.getType()))return;
        float[] v=Arrays.copyOf(event.values,event.values.length);
        for(float x:v)if(Float.isNaN(x)||Float.isInfinite(x))return;
        int type=event.sensor.getType();
        readings.put(type,v);times.put(type,SystemClock.elapsedRealtime());
        if(type==Sensor.TYPE_LINEAR_ACCELERATION&&v.length>=3)
            peak=Math.max(peak,Math.sqrt(v[0]*v[0]+v[1]*v[1]+v[2]*v[2]));
        else if(type==Sensor.TYPE_ACCELEROMETER&&v.length>=3&&!labels.containsKey(Sensor.TYPE_LINEAR_ACCELERATION))
            peak=Math.max(peak,Math.abs(Math.sqrt(v[0]*v[0]+v[1]*v[1]+v[2]*v[2])-9.80665));
        reportPeak=Math.max(reportPeak,peak);
    }
    private float[] current(int type){
        Long at=times.get(type);return at!=null&&SystemClock.elapsedRealtime()-at<120000?readings.get(type):null;
    }
    private void scalar(JSONObject j,int type,String name){
        float[] v=current(type);if(v!=null&&v.length>0)SensorPayload.put(j,name,v[0]);
    }
    private void axes(JSONObject j,int type,String prefix,String suffix){
        float[] v=current(type);if(v==null||v.length<3)return;
        for(int i=0;i<3;i++)SensorPayload.put(j,prefix+"_"+"xyz".charAt(i)+suffix,v[i]);
    }
    JSONObject snapshot(){
        JSONObject j=new JSONObject();if(!active)return j;
        scalar(j,Sensor.TYPE_PRESSURE,"pressure_hpa");scalar(j,Sensor.TYPE_LIGHT,"light_lux");
        scalar(j,Sensor.TYPE_PROXIMITY,"proximity_cm");scalar(j,Sensor.TYPE_AMBIENT_TEMPERATURE,"temperature_c");
        scalar(j,Sensor.TYPE_RELATIVE_HUMIDITY,"humidity_pct");
        axes(j,Sensor.TYPE_ACCELEROMETER,"acceleration","_m_s2");axes(j,Sensor.TYPE_LINEAR_ACCELERATION,"linear_acceleration","_m_s2");
        axes(j,Sensor.TYPE_GYROSCOPE,"gyro","_rad_s");axes(j,Sensor.TYPE_MAGNETIC_FIELD,"magnetic","_ut");
        int[] types={Sensor.TYPE_MAGNETIC_FIELD,Sensor.TYPE_GYROSCOPE,Sensor.TYPE_GRAVITY};
        String[] names={"magnetic_ut","gyro_rad_s","gravity_m_s2"};
        for(int i=0;i<types.length;i++){float[] v=current(types[i]);if(v!=null&&v.length>=3)SensorPayload.put(j,names[i],Math.sqrt(v[0]*v[0]+v[1]*v[1]+v[2]*v[2]));}
        float[] rot=current(Sensor.TYPE_ROTATION_VECTOR);if(rot!=null)for(int i=0;i<Math.min(4,rot.length);i++)SensorPayload.put(j,"rotation_"+"xyzw".charAt(i),rot[i]);
        if(current(Sensor.TYPE_ACCELEROMETER)!=null||current(Sensor.TYPE_LINEAR_ACCELERATION)!=null)SensorPayload.put(j,"vibration_peak_m_s2",reportPeak);
        reportPeak=0;
        return j;
    }
    @Override public void onAccuracyChanged(Sensor s,int accuracy){}
    private static String label(int t){
        switch(t){
            case Sensor.TYPE_ACCELEROMETER:return "Acceleration (m/s²)";
            case Sensor.TYPE_LINEAR_ACCELERATION:return "Linear acceleration (m/s²)";
            case Sensor.TYPE_GYROSCOPE:return "Gyroscope (rad/s)";
            case Sensor.TYPE_MAGNETIC_FIELD:return "Magnetic field (µT)";
            case Sensor.TYPE_GRAVITY:return "Gravity (m/s²)";
            case Sensor.TYPE_ROTATION_VECTOR:return "Rotation vector";
            case Sensor.TYPE_PRESSURE:return "Pressure (hPa)";
            case Sensor.TYPE_LIGHT:return "Light (lux)";
            case Sensor.TYPE_PROXIMITY:return "Proximity (cm)";
            case Sensor.TYPE_AMBIENT_TEMPERATURE:return "Ambient temperature (°C)";
            case Sensor.TYPE_RELATIVE_HUMIDITY:return "Humidity (% RH)";
            default:return "Sensor";
        }
    }
}
