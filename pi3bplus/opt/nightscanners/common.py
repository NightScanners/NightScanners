import os, json, math, re, tempfile, datetime, urllib.request, urllib.error
from pathlib import Path
ROOT=Path("/var/lib/nightscanners")
CONFIG=ROOT/"config.json"
STATUS=ROOT/"status.json"
EVENTS=ROOT/"events"
VERSION="0.2.0-alpha"
DEFAULT={"enabled":False,"device":"/dev/video0","width":640,"height":480,"fps":6,"sensitivity":25,"azimuth":0.0,"elevation":60.0,"hfov":80.0,"roll":0.0,"share":False,"auto_calibrate":True,"calibrated":False,"token":"","quota_mb":1024}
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
def validate(d):
    if not re.fullmatch(r"/dev/video[0-9]{1,3}",d["device"]):raise ValueError("Use the correct /dev/videoN device.")
    for k,lo,hi in [("fps",3,10),("sensitivity",12,60),("azimuth",0,359.999),("elevation",20,90),("hfov",25,120),("roll",-180,180),("quota_mb",128,4096)]:
        x=float(d[k])
        if not math.isfinite(x) or not lo<=x<=hi:raise ValueError("Invalid "+k)
        d[k]=int(x) if k in ("fps","sensitivity","quota_mb") else x
    if d["token"] and not re.fullmatch(r"ns_[A-Za-z0-9_-]{48}",d["token"]):raise ValueError("Invalid station token.")
    if d["share"] and not d["token"]:raise ValueError("Enter a station token before enabling network reporting.")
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
class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,*a,**k):return None
def send(path,token,body):
    if path not in ("station/heartbeat","observations","calibrations") and not re.fullmatch(r"calibrations/[0-9]+",path):raise ValueError("bad endpoint")
    req=urllib.request.Request("https://nightscanners.com/api/v1/"+path,data=json.dumps(body).encode() if body is not None else None,headers={"Authorization":"Bearer "+token,"Content-Type":"application/json","User-Agent":"NightScanners/"+VERSION})
    try:
        with urllib.request.build_opener(NoRedirect).open(req,timeout=7) as response:
            return json.loads(response.read(32768))
    except urllib.error.HTTPError as e:
        try:return json.loads(e.read(32768))
        except (ValueError,OSError):return {"error":"HTTP "+str(e.code)}
    except (OSError,ValueError):return {"error":"secure connection unavailable"}

