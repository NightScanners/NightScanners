import os, json, math, re, tempfile, datetime, urllib.request, urllib.error
from pathlib import Path
ROOT=Path("/var/lib/nightscanners")
CONFIG=ROOT/"config.json"
STATUS=ROOT/"status.json"
EVENTS=ROOT/"events"
VERSION="0.6.21-alpha"
DEFAULT={"sensor_upload":False,"sensor_only":False,"ultimate_modules":{},"air_quality_enabled":False,"sensors_enabled":False,"enabled":False,"device":"/dev/video0","camera_format":"MJPG","width":640,"height":480,"fps":6,"fast_capture":True,"sensitivity":25,"azimuth":0.0,"elevation":60.0,"hfov":80.0,"roll":0.0,"share":False,"preview_share":False,"clip_share":False,"media_epoch":"","media_started":0,"enroll":False,"name":"","country":"","latitude":None,"longitude":None,"public_map":False,"claim":"","auto_calibrate":True,"auto_camera":True,"night_focus":None,"calibrated":False,"token":"","quota_mb":1024}
def read_json(path,default=None):
    try:return json.loads(path.read_text())
    except (OSError,ValueError):return default
def atomic_json(path,value):
    path.parent.mkdir(parents=True,exist_ok=True)
    fd,name=tempfile.mkstemp(dir=path.parent,prefix=".tmp-")
    try:
        with os.fdopen(fd,"w") as f:json.dump(value,f,separators=(",",":"));f.flush()
        os.replace(name,path)
    finally:
        if os.path.exists(name):os.unlink(name)
def config():
    data=read_json(CONFIG,{})
    return dict(DEFAULT,**(data if isinstance(data,dict) else {}))
def set_media_flags(d,preview,clips,renew=False):
    import secrets,time
    preview=bool(preview and d.get("enabled") and d.get("share"))
    clips=bool(clips and d.get("enabled") and d.get("share"))
    changed=(preview!=bool(d.get("preview_share")) or clips!=bool(d.get("clip_share")))
    if preview or clips:
        if changed or renew or not d.get("media_epoch"):
            d["media_epoch"]=secrets.token_hex(16)
            d["media_started"]=time.time()
    else:
        d["media_epoch"]="";d["media_started"]=0
    d["preview_share"]=preview;d["clip_share"]=clips
    return d
def validate(d):
    modules=d.get("ultimate_modules",{})
    if type(modules) is not dict or any(k not in MODULES or type(v) is not bool for k,v in modules.items()):raise ValueError("Invalid Ultimate sensor preference.")
    if type(d.get("sensor_upload",False)) is not bool or type(d.get("sensor_only",False)) is not bool:raise ValueError("Invalid sensor reporting preference.")
    if d.get("sensor_upload") and not d.get("token"):raise ValueError("Sensor upload requires an approved station token.")
    if type(d.get("sensors_enabled",False)) is not bool or type(d.get("air_quality_enabled",False)) is not bool:raise ValueError("Invalid sensor preference.")
    if not re.fullmatch(r"/dev/video[0-9]{1,3}",d["device"]):raise ValueError("Use the correct /dev/videoN device.")
    for k,lo,hi in [("fps",3,15),("sensitivity",12,60),("azimuth",0,359.999),("elevation",20,90),("hfov",25,120),("roll",-180,180),("quota_mb",128,4096)]:
        x=float(d[k])
        if not math.isfinite(x) or not lo<=x<=hi:raise ValueError("Invalid "+k)
        d[k]=int(x) if k in ("fps","sensitivity","quota_mb") else x
    if d.get("camera_format") not in ("MJPG","YUYV"):raise ValueError("Invalid camera capture format.")
    if type(d.get("fast_capture")) is not bool:raise ValueError("Invalid fast capture preference.")
    if not d.get("enabled") or not d.get("share"):set_media_flags(d,False,False)
    if d.get("preview_share") or d.get("clip_share"):
        if not re.fullmatch(r"[a-f0-9]{32}",str(d.get("media_epoch",""))):raise ValueError("Run nightscanners-media to confirm upload consent.")
        if not math.isfinite(float(d.get("media_started",0))) or float(d.get("media_started",0))<=0:raise ValueError("Invalid media consent timestamp.")
    if d.get("night_focus") is not None:
        x=float(d["night_focus"])
        if not math.isfinite(x) or not 0<=x<=100000:raise ValueError("Invalid manual night focus.")
        d["night_focus"]=int(x)
    if d["token"] and not re.fullmatch(r"ns_[A-Za-z0-9_-]{48}",d["token"]):raise ValueError("Invalid station token.")
    if d["share"] and not d["token"]:raise ValueError("Use automatic station enrollment or enter a station token before enabling reporting.")
    if d.get("enroll"):
        if not re.fullmatch(r"nsc_[A-Za-z0-9_-]{32}",d.get("claim","")):raise ValueError("Invalid private station claim code.")
        if not 2<=len(d.get("name",""))<=70 or not 1<=len(d.get("country",""))<=80:raise ValueError("Enter a station name and country.")
        if not re.fullmatch(r"[A-Za-z0-9 .,'()/_-]+",d["country"]):raise ValueError("Enter a country using letters, numbers or spaces.")
        lat,lon=d.get("latitude"),d.get("longitude")
        if (lat is None)!=(lon is None):raise ValueError("Enter both coordinates or neither.")
        if lat is not None:
            lat,lon=float(lat),float(lon)
            if not all(map(math.isfinite,(lat,lon))) or not(-90<=lat<=90 and -180<=lon<=180):raise ValueError("Invalid coordinates.")
            d["latitude"],d["longitude"]=lat,lon
    return d
def angles(px,py,w,h,c,aspect=None):
    # Approximate rectilinear projection; not valid for fisheye lenses.
    a,e,r=map(math.radians,[c["azimuth"],c["elevation"],c["roll"]])
    f=(w/2)/math.tan(math.radians(c["hfov"])/2)
    x=(px-w/2)/f;y=(h/2-py)/f
    if aspect:y*=w/h/aspect
    x,y=x*math.cos(r)-y*math.sin(r),x*math.sin(r)+y*math.cos(r)
    forward=(math.sin(a)*math.cos(e),math.cos(a)*math.cos(e),math.sin(e))
    right=(math.cos(a),-math.sin(a),0)
    up=(-math.sin(a)*math.sin(e),-math.cos(a)*math.sin(e),math.cos(e))
    E,N,U=[forward[i]+x*right[i]+y*up[i] for i in range(3)]
    return math.degrees(math.atan2(E,N))%360,math.degrees(math.atan2(U,math.hypot(E,N)))
import http.client, ssl, socket
DEVICE_HOST="device.nightscanners.com"
DEVICE_IP="107.161.22.118"
DEVICE_CA=Path(__file__).with_name("device-ca.crt")
class DeviceConnection(http.client.HTTPSConnection):
    def connect(self):
        self.sock=socket.create_connection((DEVICE_IP,443),self.timeout)
        try:self.sock=self._context.wrap_socket(self.sock,server_hostname=DEVICE_HOST)
        except BaseException:
            self.sock.close()
            raise
def send(path,token,body):
    if path not in ("health","station/heartbeat","station/sensors","observations","calibrations","device/enroll","device/telemetry","device/motion") and not re.fullmatch(r"calibrations/[0-9]+",path):raise ValueError("bad endpoint")
    conn=None
    try:
        ctx=ssl.create_default_context(cafile=str(DEVICE_CA))
        ctx.minimum_version=ssl.TLSVersion.TLSv1_2
        conn=DeviceConnection(DEVICE_HOST,timeout=8,context=ctx)
        h={"Content-Type":"application/json","User-Agent":"NightScanners/"+VERSION,"Accept":"application/json"}
        if token:h["Authorization"]="Bearer "+token
        conn.request("GET" if body is None else "POST","/api/v1/"+path,body=None if body is None else json.dumps(body).encode(),headers=h)
        r=conn.getresponse()
        raw=r.read(32769)
        if len(raw)>32768:return {"error":"oversized response"}
        try:result=json.loads(raw)
        except ValueError:return {"error":"HTTP "+str(r.status)}
        if not isinstance(result,dict):return {"error":"invalid response"}
        if r.status>=400 and "error" not in result:result["error"]="HTTP "+str(r.status)
        return result
    except (OSError,ValueError,http.client.HTTPException):return {"error":"secure device connection unavailable"}
    finally:
        if conn:conn.close()
LINK=ROOT/"link.json"
def enrollment_profile(c):
    return {k:c.get(k) for k in ("name","country","latitude","longitude","public_map")}
def prepare_link(c):
    import secrets
    if c.get("enroll"):
        if not c.get("token"):c["token"]="ns_"+secrets.token_urlsafe(36)
        if not c.get("claim"):c["claim"]="nsc_"+secrets.token_urlsafe(24)
    return validate(c)
def clock_ok():
    import subprocess
    try:return subprocess.check_output(["timedatectl","show","-p","NTPSynchronized","--value"],timeout=3,text=True).strip()=="yes"
    except (OSError,subprocess.SubprocessError):return False



# Optional instrumentation: station_sensors
"""Optional, local-only Waveshare Sense HAT (B) measurements.
No dependencies are imported or I2C opened until the operator opts in.
"""
import math, threading, time, importlib

SENSOR_STATUS=ROOT/"sensors.json"

def finite(value):
    if isinstance(value,(tuple,list)):
        return [finite(x) for x in value]
    x=float(value)
    if not math.isfinite(x):raise ValueError("nonfinite sensor result")
    return round(x,4)

def vibration_proxy(acceleration):
    if len(acceleration)!=3:raise ValueError("expected 3 axes")
    return abs(math.sqrt(sum(float(x)**2 for x in acceleration))-9.80665)

def particulate_values(raw):
    """Ambient mass concentration, not CF=1 standard calibration or AQI."""
    fields={"pm1_ug_m3":"pm10 env","pm25_ug_m3":"pm25 env","pm10_ug_m3":"pm100 env"}
    result={k:finite(raw[v]) for k,v in fields.items()}
    if any(v<0 for v in result.values()):raise ValueError("negative particulate concentration")
    return result

def open_hat(hat=True,air=False):
    import board, busio
    bus=busio.I2C(board.SCL,board.SDA)
    readers={};errors={}
    for name,mod,cls,fields in (
        ("motion","adafruit_icm20x","ICM20948",{"acceleration_m_s2":"acceleration","gyro_rad_s":"gyro","magnetic_ut":"magnetic"}),
        ("environment","adafruit_shtc3","SHTC3",{"temperature_c":"temperature","humidity_pct":"relative_humidity"}),
        ("pressure","adafruit_lps2x","LPS22",{"pressure_hpa":"pressure"}),
        ("light","adafruit_tcs34725","TCS34725",{"light_lux":"lux","rgba_raw":"color_raw"}),
    ):
        if not hat:continue
        try:
            klass=getattr(importlib.import_module(mod),cls)
            if name=="motion":
                try:obj=klass(bus,address=0x68)
                except Exception:obj=klass(bus,address=0x69)
            elif name=="pressure":
                try:obj=klass(bus,address=0x5c)
                except Exception:obj=klass(bus,address=0x5d)
            else:obj=klass(bus)
            readers[name]=(obj,fields)
        except Exception as e:errors[name]=type(e).__name__
    if air:
        try:
            from adafruit_pm25.i2c import PM25_I2C
            readers["air"]=(PM25_I2C(bus,None),{
                "pm1_ug_m3":None,"pm25_ug_m3":None,"pm10_ug_m3":None})
        except Exception as e:errors["air"]=type(e).__name__
    return bus,readers,errors

class SensorMonitor:
    def __init__(self,conf=config,opener=open_hat,path=SENSOR_STATUS):
        self.conf=conf;self.opener=opener;self.path=path
        self.done=threading.Event();self.thread=None
    def start(self):
        self.thread=threading.Thread(target=self.run,name="optional-sensors",daemon=True);self.thread.start()
    def close(self):
        self.done.set()
        if self.thread:self.thread.join(timeout=2)
    def publish(self,data):
        try:atomic_json(self.path,data)
        except OSError:pass
    def run(self):
        bus=None;readers={};errors={};values={};peak=0;next_slow=next_write=next_open=0;mode=(False,False);air_ready=0
        try:
            while not self.done.is_set():
                c=self.conf()
                enabled=c.get("enabled") is True
                requested=(enabled and c.get("sensors_enabled") is True,enabled and c.get("air_quality_enabled") is True)
                if requested!=mode:
                    if bus is not None:
                        try:bus.deinit()
                        except Exception:pass
                    bus=None;readers={};errors={};values={};peak=0;next_open=next_write=next_slow=0
                    mode=requested
                    try:self.path.unlink(missing_ok=True)
                    except OSError:pass
                if not any(mode):
                    if bus is not None:
                        try:bus.deinit()
                        except Exception:pass
                    bus=None;readers={};errors={};values={};peak=0;next_open=0
                    try:self.path.unlink(missing_ok=True)
                    except OSError:pass
                    self.done.wait(1);continue
                now=time.monotonic()
                if bus is None and now>=next_open:
                    next_open=now+30
                    try:
                        bus,readers,errors=self.opener(*mode)
                        air_ready=now+30
                    except Exception as e:errors={"hat":type(e).__name__}
                for name,(obj,fields) in readers.items():
                    if name!="motion" and now<next_slow:continue
                    if name=="air" and now<air_ready:continue
                    try:
                        result={}
                        if name=="air":
                            result=particulate_values(obj.read())
                        elif name=="environment":
                            result["temperature_c"],result["humidity_pct"]=finite(obj.measurements)
                        else:
                            result={k:finite(getattr(obj,v)) for k,v in fields.items()}
                        values.update(result);errors.pop(name,None)
                        if name=="motion":peak=max(peak,vibration_proxy(result["acceleration_m_s2"]))
                    except Exception as e:
                        errors[name]=type(e).__name__
                        for key in fields:values.pop(key,None)
                if now>=next_slow:next_slow=now+2
                if now>=next_write:
                    self.publish({"utc_unix":time.time(),"state":"experimental local sensors","values":values.copy(),
                                  "vibration_proxy_peak_m_s2":round(peak,4) if "acceleration_m_s2" in values else None,
                                  "errors":errors.copy(),
                                  "air_quality_state":("off" if not mode[1] else "unavailable" if "air" in errors or "hat" in errors else "warming up" if now<air_ready else "sampling" if "pm25_ug_m3" in values else "waiting")})
                    peak=0;next_write=now+2
                self.done.wait(.1)
        finally:
            if bus is not None:
                try:bus.deinit()
                except Exception:pass
            try:self.path.unlink(missing_ok=True)
            except OSError:pass


# Optional instrumentation: ultimate_sensors
"""Ultimate optional sensors. Draft; local status snapshots only."""
import json, math, time, threading, os, stat
NATIVE={"co2":"True CO2 (SCD41)","ir_sky":"Infrared sky temperature (MLX90614)",
        "uv":"Experimental UV (LTR390)","sen55":"Particles / VOC / NOx (SEN55)",
        "gas":"Raw gas resistance (BME688)","load_power":"Fused load power (INA260)"}
BRIDGE={
 "weather":("Wind / rain / snow",{"wind_m_s":(0,150),"gust_m_s":(0,200),"direction_deg":(0,360),"rain_mm":(0,100000),"snow_depth_mm":(0,100000)}),
 "ground":("Ground motion / geophone",{"ground_velocity_mm_s":(-100000,100000),"ground_peak_mm_s":(0,100000)}),
 "infrasound":("Infrasound",{"pressure_fluctuation_pa":(-100000,100000),"infrasound_rms_pa":(0,100000)}),
 "sound":("Local audio features (no recordings)",{"sound_dbfs":(-200,0),"sound_peak_hz":(0,100000)}),
 "radiation":("Radiation counts",{"counts_per_minute":(0,10000000)}),
 "irradiance":("Solar irradiance",{"solar_w_m2":(0,2000)}),
 "sky_quality":("Calibrated sky brightness",{"sky_mag_arcsec2":(-10,35)}),
 "lightning":("Optical lightning candidate counts",{"flash_candidates":(0,1000000)}),
 "battery":("Battery and charging telemetry",{"battery_v":(0,80),"battery_a":(-500,500),"battery_soc_pct":(0,100),"solar_w":(0,2000)}),
}
MODULES=dict(NATIVE,**{k:v[0] for k,v in BRIDGE.items()})
def selections(c):
    raw=c.get("ultimate_modules",{})
    if not isinstance(raw,dict):return {}
    return {k:True for k in MODULES if raw.get(k) is True}
def ultimate_sensors_num(v):
    if isinstance(v,bool) or not isinstance(v,(int,float)) or not math.isfinite(v):
        raise ValueError("invalid measurement")
    return round(v,5)
def bridge_values(key,payload,now=None):
    now=time.time() if now is None else now
    if type(payload) is not dict or set(payload)!={"utc_unix","values"}:raise ValueError("invalid envelope")
    ts=ultimate_sensors_num(payload["utc_unix"])
    if not -5<=now-ts<=120:raise ValueError("stale/future time")
    schema=BRIDGE[key][1];raw=payload["values"]
    if type(raw) is not dict or not raw or not set(raw)<=set(schema):raise ValueError("invalid field")
    data={}
    for field,value in raw.items():
        lo,hi=schema[field];v=ultimate_sensors_num(value)
        if not lo<=v<=hi:raise ValueError("outside range")
        data[field]=v
    return {"utc_unix":ts,"values":data,"source":"external adapter; unverified"}
def read_bridge(key,root=ROOT):
    path=root/"sensor-bridge"/(key+".json")
    fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
    with os.fdopen(fd,"rb") as f:
        if not stat.S_ISREG(os.fstat(f.fileno()).st_mode):raise ValueError("not regular file")
        b=f.read(16385)
    if len(b)>16384:raise ValueError("bridge too large")
    return bridge_values(key,json.loads(b))

def open_native(key):
    # I2C devices are optional; their hardware addresses and wiring must be verified.
    bus=None;close_extra=lambda:None
    try:
        if key=="sen55":
            from sensirion_i2c_driver import I2cConnection,LinuxI2cTransceiver
            from sensirion_i2c_sen5x import Sen5xI2cDevice
            trans=LinuxI2cTransceiver("/dev/i2c-1");trans.__enter__()
            close_extra=lambda:trans.__exit__(None,None,None)
            d=Sen5xI2cDevice(I2cConnection(trans));d.start_measurement()
            def stop():
                try:d.stop_measurement()
                finally:trans.__exit__(None,None,None)
            close_extra=stop
            def read():
                if not d.read_data_ready():return None
                m=d.read_measured_values()
                fields={"pm1_ug_m3":("mass_concentration_1p0","physical"),"pm25_ug_m3":("mass_concentration_2p5","physical"),
                    "pm4_ug_m3":("mass_concentration_4p0","physical"),"pm10_ug_m3":("mass_concentration_10p0","physical"),
                    "relative_humidity_pct":("ambient_humidity","percent_rh"),"temperature_c":("ambient_temperature","degrees_celsius"),
                    "voc_index":("voc_index","scaled"),"nox_index":("nox_index","scaled")}
                result={}
                for k,(a,b) in fields.items():
                    prop=getattr(m,a)
                    if prop.available:result[k]=ultimate_sensors_num(getattr(prop,b))
                return result or None
            return read,close_extra
        import board,busio
        bus=busio.I2C(board.SCL,board.SDA)
        if key=="co2":
            import adafruit_scd4x
            d=adafruit_scd4x.SCD4X(bus);d.start_low_periodic_measurement()
            close_extra=d.stop_periodic_measurement
            def read():
                return {"co2_ppm":ultimate_sensors_num(d.CO2),"temperature_c":ultimate_sensors_num(d.temperature),"humidity_pct":ultimate_sensors_num(d.relative_humidity)} if d.data_ready else None
        elif key=="ir_sky":
            import adafruit_mlx90614
            d=adafruit_mlx90614.MLX90614(bus)
            def read():return {"apparent_sky_c":ultimate_sensors_num(d.object_temperature),"detector_c":ultimate_sensors_num(d.ambient_temperature)}
        elif key=="uv":
            import adafruit_ltr390
            d=adafruit_ltr390.LTR390(bus)
            def read():return {"uv_raw_counts":ultimate_sensors_num(d.uvs),"estimated_uv_index":ultimate_sensors_num(d.uvi),"light_lux":ultimate_sensors_num(d.lux)}
        elif key=="gas":
            import adafruit_bme680
            try:d=adafruit_bme680.Adafruit_BME680_I2C(bus,address=0x77)
            except Exception:d=adafruit_bme680.Adafruit_BME680_I2C(bus,address=0x76)
            def read():return {"gas_resistance_ohm":ultimate_sensors_num(d.gas),"temperature_c":ultimate_sensors_num(d.temperature),"humidity_pct":ultimate_sensors_num(d.humidity),"pressure_hpa":ultimate_sensors_num(d.pressure)}
        elif key=="load_power":
            import adafruit_ina260
            d=adafruit_ina260.INA260(bus)
            def read():return {"load_v":ultimate_sensors_num(d.voltage),"load_a":ultimate_sensors_num(d.current/1000),"load_w":ultimate_sensors_num(d.power/1000)}
        else:raise ValueError("unknown native sensor")
        def close():
            try:close_extra()
            finally:bus.deinit()
        return read,close
    except Exception:
        try:close_extra()
        finally:
            if bus is not None:bus.deinit()
        raise

class UltimateMonitor:
    def __init__(self,conf=config,opener=open_native,path=ROOT/"ultimate-sensors.json",bridge=read_bridge):
        self.conf=conf;self.opener=opener;self.path=path;self.bridge=bridge;self.end=threading.Event();self.thread=None
    def start(self):
        self.thread=threading.Thread(target=self.run,daemon=True,name="ultimate-sensors")
        self.thread.start()
    def close(self):
        self.end.set()
        if self.thread:self.thread.join(timeout=3)
    def run(self):
        handles={};retry={};samples={};errors={}
        def drop(k):
            if k in handles:
                try:handles.pop(k)[1]()
                except Exception:pass
            retry.pop(k,None);samples.pop(k,None);errors.pop(k,None)
        try:
            while not self.end.is_set():
                c=self.conf();active=selections(c) if c.get("enabled") is True else {}
                for k in set(handles)|set(retry)|set(samples)|set(errors):
                    if k not in active:drop(k)
                if not active:
                    try:self.path.unlink(missing_ok=True)
                    except OSError:pass
                    self.end.wait(1);continue
                for k in active:
                    try:
                        if k in BRIDGE:
                            samples[k]=self.bridge(k);errors.pop(k,None);continue
                        if k not in handles:
                            if time.monotonic()<retry.get(k,0):continue
                            handles[k]=self.opener(k)
                        vals=handles[k][0]()
                        if vals:
                            samples[k]={"utc_unix":time.time(),"values":vals,"source":"experimental native sensor"}
                            errors.pop(k,None)
                        elif k in samples and time.time()-samples[k]["utc_unix"]>120:
                            samples.pop(k,None)
                    except Exception as e:
                        drop(k);errors[k]=type(e).__name__;retry[k]=time.monotonic()+30
                try:atomic_json(self.path,{"utc_unix":time.time(),"samples":samples,"errors":errors,"selected":list(active)})
                except OSError:pass
                self.end.wait(5)
        finally:
            for k in list(handles):drop(k)
            try:self.path.unlink(missing_ok=True)
            except OSError:pass


# Optional instrumentation: sensor_upload
"""Optional independently authorized station sensor uploads; no camera/media data."""
import datetime,math,time,threading
ALIASES={"relative_humidity_pct":"humidity_pct","estimated_uv_index":"uv_index","direction_deg":"wind_direction_deg","counts_per_minute":"radiation_cpm"}
# Keep the wire names aligned with the server's typed numeric schema.
FIELDS=set("temperature_c humidity_pct pressure_hpa pm1_ug_m3 pm25_ug_m3 pm4_ug_m3 pm10_ug_m3 co2_ppm voc_index nox_index magnetic_ut acceleration_rms_m_s2 ground_peak_mm_s infrasound_rms_pa radiation_cpm solar_w_m2 wind_m_s gust_m_s rain_mm snow_depth_mm uv_index sky_mag_arcsec2 apparent_sky_c battery_v battery_soc_pct sound_dbfs light_lux proximity_cm vibration_peak_m_s2 gyro_rad_s gravity_m_s2 acceleration_x_m_s2 acceleration_y_m_s2 acceleration_z_m_s2 magnetic_x_ut magnetic_y_ut magnetic_z_ut gyro_x_rad_s gyro_y_rad_s gyro_z_rad_s ground_velocity_mm_s pressure_fluctuation_pa sound_peak_hz flash_candidates wind_direction_deg gas_resistance_ohm detector_c uv_raw_counts load_v load_a load_w battery_a solar_w device_battery_temp_c".split())
def fresh(v,now,age=15):
    try:return isinstance(v,dict) and -5<=now-float(v.get("utc_unix",0))<=age
    except (TypeError,ValueError):return False
def sensor_upload_num(v):return isinstance(v,(int,float)) and not isinstance(v,bool) and math.isfinite(v)
def collect(c,hat,ultimate,now=None):
    now=time.time() if now is None else now;out={}
    def add(d):
        if not isinstance(d,dict):return
        for k,v in d.items():
            k=ALIASES.get(k,k)
            if k in FIELDS and sensor_upload_num(v):out[k]=v
            elif k in ("magnetic_ut","acceleration_m_s2","gyro_rad_s") and isinstance(v,(list,tuple)) and len(v)==3 and all(sensor_upload_num(x) for x in v):
                prefix={"magnetic_ut":"magnetic","acceleration_m_s2":"acceleration","gyro_rad_s":"gyro"}[k]
                suffix={"magnetic_ut":"ut","acceleration_m_s2":"m_s2","gyro_rad_s":"rad_s"}[k]
                for axis,x in zip("xyz",v):out[prefix+"_"+axis+"_"+suffix]=x
                if k!="acceleration_m_s2":out[k]=math.sqrt(sum(x*x for x in v))
    if (c.get("sensors_enabled") or c.get("air_quality_enabled")) and fresh(hat,now):
        vals=hat.get("values",{})
        if c.get("sensors_enabled"):add({k:v for k,v in vals.items() if not k.startswith("pm")})
        if c.get("air_quality_enabled"):add({k:v for k,v in vals.items() if k.startswith("pm")})
        if c.get("sensors_enabled") and sensor_upload_num(hat.get("vibration_proxy_peak_m_s2")):out["vibration_peak_m_s2"]=hat["vibration_proxy_peak_m_s2"]
    if fresh(ultimate,now):
        for k,v in ultimate.get("samples",{}).items():
            if c.get("ultimate_modules",{}).get(k) is True and fresh(v,now,120):add(v.get("values",{}))
    return out
def allowed(c):
    return bool(c.get("enabled") and c.get("sensor_upload") is True and c.get("token"))
class SensorReporter:
    def __init__(self,conf=config,sender=send):
        self.conf=conf;self.sender=sender;self.end=threading.Event();self.thread=None
    def start(self):
        self.thread=threading.Thread(target=self.run,daemon=True,name="sensor-reporting");self.thread.start()
    def close(self):
        self.end.set()
        if self.thread:self.thread.join(timeout=2)
    def run(self):
        next_send=0
        while not self.end.is_set():
            try:
                c=self.conf()
                if not allowed(c):
                    (ROOT/"sensor-upload.json").unlink(missing_ok=True);next_send=0
                elif time.monotonic()>=next_send:
                    vals=collect(c,read_json(ROOT/"sensors.json",{}),read_json(ROOT/"ultimate-sensors.json",{}))
                    if vals:
                        latest=self.conf()
                        if allowed(latest) and latest.get("token")==c.get("token") and latest.get("ultimate_modules")==c.get("ultimate_modules") and latest.get("sensors_enabled")==c.get("sensors_enabled") and latest.get("air_quality_enabled")==c.get("air_quality_enabled"):
                            next_send=time.monotonic()+65
                            body={"observed_at":datetime.datetime.now(datetime.timezone.utc).isoformat(),"values":vals}
                            r=self.sender("station/sensors",c["token"],body)
                            atomic_json(ROOT/"sensor-upload.json",{"utc_unix":time.time(),"state":"accepted" if r.get("ok") else "not accepted; check station owner consent and connection"})
            except Exception:next_send=time.monotonic()+65
            self.end.wait(2)
