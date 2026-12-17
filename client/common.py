import os, json, math, re, tempfile, datetime, urllib.request, urllib.error
from pathlib import Path
ROOT=Path("/var/lib/nightscanners")
CONFIG=ROOT/"config.json"
STATUS=ROOT/"status.json"
EVENTS=ROOT/"events"
VERSION="0.6.10-alpha"
DEFAULT={"enabled":False,"device":"/dev/video0","width":640,"height":480,"fps":6,"fast_capture":True,"sensitivity":25,"azimuth":0.0,"elevation":60.0,"hfov":80.0,"roll":0.0,"share":False,"preview_share":False,"clip_share":False,"media_epoch":"","media_started":0,"enroll":False,"name":"","country":"","latitude":None,"longitude":None,"public_map":False,"claim":"","auto_calibrate":True,"auto_camera":True,"night_focus":None,"calibrated":False,"token":"","quota_mb":1024}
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
    if not re.fullmatch(r"/dev/video[0-9]{1,3}",d["device"]):raise ValueError("Use the correct /dev/videoN device.")
    for k,lo,hi in [("fps",3,15),("sensitivity",12,60),("azimuth",0,359.999),("elevation",20,90),("hfov",25,120),("roll",-180,180),("quota_mb",128,4096)]:
        x=float(d[k])
        if not math.isfinite(x) or not lo<=x<=hi:raise ValueError("Invalid "+k)
        d[k]=int(x) if k in ("fps","sensitivity","quota_mb") else x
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
    if path not in ("health","station/heartbeat","observations","calibrations","device/enroll","device/telemetry","device/motion") and not re.fullmatch(r"calibrations/[0-9]+",path):raise ValueError("bad endpoint")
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

