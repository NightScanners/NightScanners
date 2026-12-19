package com.nightscanners.android;
import org.json.JSONObject;
import java.util.*;
import java.time.Instant;
import java.io.*;
import android.content.ContentResolver;
import android.net.Uri;
final class SensorPayload {
    private static final Map<String,double[]> limits=new HashMap<>();
    static {
        limits.put("temperature_c",new double[]{-100,100});
        limits.put("humidity_pct",new double[]{0,100});
        limits.put("pressure_hpa",new double[]{300,1200});
        limits.put("pm25_ug_m3",new double[]{0,10000});
        limits.put("pm10_ug_m3",new double[]{0,10000});
        limits.put("pm1_ug_m3",new double[]{0,10000});
        limits.put("co2_ppm",new double[]{0,100000});
        limits.put("voc_index",new double[]{0,500});
        limits.put("nox_index",new double[]{0,500});
        limits.put("magnetic_ut",new double[]{0,5000});
        limits.put("acceleration_rms_m_s2",new double[]{0,200});
        limits.put("ground_peak_mm_s",new double[]{0,100000});
        limits.put("infrasound_rms_pa",new double[]{0,100000});
        limits.put("radiation_cpm",new double[]{0,10000000});
        limits.put("solar_w_m2",new double[]{0,2000});
        limits.put("wind_m_s",new double[]{0,150});
        limits.put("gust_m_s",new double[]{0,200});
        limits.put("rain_mm",new double[]{0,100000});
        limits.put("snow_depth_mm",new double[]{0,100000});
        limits.put("uv_index",new double[]{0,50});
        limits.put("sky_mag_arcsec2",new double[]{-10,35});
        limits.put("apparent_sky_c",new double[]{-150,100});
        limits.put("battery_v",new double[]{0,80});
        limits.put("battery_soc_pct",new double[]{0,100});
        limits.put("sound_dbfs",new double[]{-200,0});
        limits.put("pm4_ug_m3",new double[]{0,10000});
        limits.put("light_lux",new double[]{0,250000});
        limits.put("proximity_cm",new double[]{0,1000});
        limits.put("vibration_peak_m_s2",new double[]{0,200});
        limits.put("gyro_rad_s",new double[]{0,100});
        limits.put("gravity_m_s2",new double[]{0,200});
        limits.put("acceleration_x_m_s2",new double[]{-200,200});
        limits.put("acceleration_y_m_s2",new double[]{-200,200});
        limits.put("acceleration_z_m_s2",new double[]{-200,200});
        limits.put("magnetic_x_ut",new double[]{-5000,5000});
        limits.put("magnetic_y_ut",new double[]{-5000,5000});
        limits.put("magnetic_z_ut",new double[]{-5000,5000});
        limits.put("gyro_x_rad_s",new double[]{-100,100});
        limits.put("gyro_y_rad_s",new double[]{-100,100});
        limits.put("gyro_z_rad_s",new double[]{-100,100});
        limits.put("linear_acceleration_x_m_s2",new double[]{-200,200});
        limits.put("linear_acceleration_y_m_s2",new double[]{-200,200});
        limits.put("linear_acceleration_z_m_s2",new double[]{-200,200});
        limits.put("rotation_x",new double[]{-1,1});
        limits.put("rotation_y",new double[]{-1,1});
        limits.put("rotation_z",new double[]{-1,1});
        limits.put("rotation_w",new double[]{-1,1});
        limits.put("ground_velocity_mm_s",new double[]{-100000,100000});
        limits.put("pressure_fluctuation_pa",new double[]{-100000,100000});
        limits.put("sound_peak_hz",new double[]{0,100000});
        limits.put("flash_candidates",new double[]{0,1000000});
        limits.put("wind_direction_deg",new double[]{0,360});
        limits.put("gas_resistance_ohm",new double[]{0,10000000000.0});
        limits.put("detector_c",new double[]{-100,150});
        limits.put("uv_raw_counts",new double[]{0,10000000000.0});
        limits.put("load_v",new double[]{0,80});
        limits.put("load_a",new double[]{-100,100});
        limits.put("load_w",new double[]{-8000,8000});
        limits.put("battery_a",new double[]{-500,500});
        limits.put("solar_w",new double[]{0,2000});
        limits.put("device_battery_temp_c",new double[]{-50,100});
    }
    static void put(JSONObject j,String k,double v){
        double[] r=limits.get(k);
        if(r!=null&&Double.isFinite(v)&&v>=r[0]&&v<=r[1])try{j.put(k,v);}catch(Exception ignored){}
    }
    static JSONObject external(ContentResolver resolver,Uri uri){
        JSONObject out=new JSONObject();if(uri==null)return out;
        try(InputStream in=resolver.openInputStream(uri);ByteArrayOutputStream buf=new ByteArrayOutputStream()){
            if(in==null)return out;byte[] b=new byte[1024];int n;
            while((n=in.read(b))!=-1){if(buf.size()+n>8192)return out;buf.write(b,0,n);}
            JSONObject sample=new JSONObject(buf.toString("UTF-8"));
            long age=System.currentTimeMillis()-Instant.parse(sample.getString("observed_at")).toEpochMilli();
            if(age< -5000||age>120000)return out;
            JSONObject values=sample.getJSONObject("values");
            Iterator<String> keys=values.keys();while(keys.hasNext()){String k=keys.next();Object v=values.get(k);if(v instanceof Number)put(out,k,((Number)v).doubleValue());}
        }catch(Exception ignored){}
        return out;
    }
}
