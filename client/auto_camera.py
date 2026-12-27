"""Conservative, camera-supported automatic exposure. No guessed V4L2 controls."""
import datetime,math,queue,re,subprocess,threading,time
from pathlib import Path
from star_extract import single_sources
import cv2
import numpy as np

def solar_altitude(when,lat,lon):
    if lat is None or lon is None:return None
    # NOAA-style fractional year approximation, enough for day/night switching.
    t=when.astimezone(datetime.timezone.utc)
    g=2*math.pi/365*(t.timetuple().tm_yday-1+(t.hour+t.minute/60-12)/24)
    eq=229.18*(.000075+.001868*math.cos(g)-.032077*math.sin(g)-.014615*math.cos(2*g)-.040849*math.sin(2*g))
    dec=.006918-.399912*math.cos(g)+.070257*math.sin(g)-.006758*math.cos(2*g)+.000907*math.sin(2*g)-.002697*math.cos(3*g)+.00148*math.sin(3*g)
    ha=math.radians(((t.hour*60+t.minute+t.second/60+eq+4*lon)%1440)/4-180)
    p=math.radians(lat)
    return math.degrees(math.asin(max(-1,min(1,math.sin(p)*math.sin(dec)+math.cos(p)*math.cos(dec)*math.cos(ha)))))
def profile(sun,mean,p95,previous=None):
    if sun is not None:
        if sun>=-3:return "day"
        if sun<=-12:return "night"
        return "twilight"
    if mean>100 or p95>220:return "day"
    if mean<28 and p95<70:return "night"
    return previous or "twilight"
def controls(device):
    r=subprocess.run(["/usr/bin/v4l2-ctl","-d",device,"--list-ctrls-menus"],capture_output=True,text=True,timeout=4,check=True)
    out={};current=None
    for line in r.stdout.splitlines():
        m=re.match(r"\s*([a-z0-9_]+)\s+0x[0-9a-f]+\s+\(([^)]+)\)\s*:\s*(.*)",line,re.I)
        if m:
            name,kind,tail=m.groups();current={"kind":kind,"menus":{}}
            for key,val in re.findall(r"(min|max|step|value)=(-?\d+)",tail):current[key]=int(val)
            out[name]=current
        else:
            m=re.match(r"\s*(\d+):\s*(.+)",line)
            if m and current is not None:current["menus"][int(m[1])]=m[2].lower()
    return out
def advertised_rates(report,width,height):
    """Only advertised MJPG/YUYV discrete rates for the configured dimensions."""
    mode=None;size=None;out={}
    for line in report[:64000].splitlines():
        m=re.match(r"^\s*\[\d+\]\s*:\s*'([^']+)'",line)
        if m:
            mode=m[1];size=None;continue
        m=re.match(r"^\s*Size:\s*Discrete\s+(\d+)x(\d+)",line)
        if m:
            size=tuple(map(int,m.groups()));continue
        if re.match(r"^\s*Size:",line):
            size=None;continue
        m=re.match(r"^\s*Interval:\s*Discrete\s+[^()]+\((\d+(?:\.\d+)?)\s+fps\)",line)
        if m and mode in ("MJPG","YUYV") and size==(width,height):
            rate=float(m[1])
            if 0.1<=rate<=240:out[mode]=max(out.get(mode,0),rate)
    return out

def usb_link_speed(device,sysroot=Path("/sys")):
    """Read the USB speed for this V4L2 device, not identifiers or serials."""
    try:
        name=Path(device).resolve().name
        if not re.fullmatch(r"video\d+",name):return None
        dev=(sysroot/"class/video4linux"/name/"device").resolve(strict=True)
        for p in (dev,*dev.parents):
            if (p/"speed").is_file():
                val=float((p/"speed").read_text()[:32].strip())
                if math.isfinite(val) and 0.1<=val<=80000:return val
    except (OSError,ValueError):pass
    return None

def hardware_diagnostics(device,width,height):
    out={}
    try:
        r=subprocess.run(["/usr/bin/v4l2-ctl","-d",device,"--list-formats-ext"],capture_output=True,text=True,timeout=4,check=True)
        rates=advertised_rates(r.stdout,width,height)
        if rates:
            out["camera_mode_width"]=width;out["camera_mode_height"]=height
            for fmt,rate in rates.items():out["advertised_"+fmt.lower()+"_max_fps"]=rate
    except (OSError,ValueError,subprocess.SubprocessError):pass
    speed=usb_link_speed(device)
    if speed is not None:out["camera_usb_speed_mbps"]=speed
    return out

def clamp(v,c):
    lo,hi=c.get("min",0),c.get("max",1)
    step=max(1,c.get("step",1))
    return max(lo,min(hi,lo+round((v-lo)/step)*step))
def dark_sky_needs_photons(mean,p95,sat):
    # Meter the clear, moon-excluded field. Do not increase if broad clipping exists.
    return mean < 5.0 and p95 < 12.0 and sat <= .01

def night_dark_exposure(control,mean,p95,sat):
    if dark_sky_needs_photons(mean,p95,sat):
        return clamp(control["max"],control)
    return None

def daylight_exposure(value, minimum, maximum, step, mean, p95, sat):
    """Bounded correction for clipped daylight images on supported cameras."""
    if sat>.08 or mean>180:
        return max(minimum,min(maximum,value*.65))
    if mean<45 and p95<130:
        return min(maximum,max(minimum,value+step,value*1.35))
    return max(minimum,min(maximum,value))

def lunar_glare_meter(gray):
    """Exclude localized luminous glow from dusk/night metering, not raw evidence.
    No claim that any bright blob is the Moon; it is a local glare fallback.
    """
    a=np.asarray(gray,dtype=np.uint8)
    h,w=a.shape
    raw=(float(a.mean()),float(np.percentile(a,95)),float((a>=250).mean()))
    if min(h,w)<30 or float(np.median(a))>=70:return (*raw,None)
    threshold=max(95.,float(np.median(a))+70.)
    bright=(a>=threshold).astype(np.uint8)
    if not 0<bright.mean()<.06:return (*raw,None)
    n,labels,stats,centers=cv2.connectedComponentsWithStats(bright,8)
    mask=np.zeros_like(bright)
    for k in range(1,n):
        x,y,ww,hh,area=map(int,stats[k])
        if area<2 or area>h*w*.025 or max(ww,hh)>min(h,w)*.35:continue
        if a[labels==k].max()<190:continue
        cx,cy=map(int,np.round(centers[k]))
        rad=max(5,round(min(h,w)*.10),2*max(ww,hh))
        cv2.circle(mask,(cx,cy),min(rad,round(min(h,w)*.20)),1,-1)
    if not mask.any() or mask.mean()>.25:return (*raw,None)
    clean=a[mask==0]
    return float(clean.mean()),float(np.percentile(clean,95)),float((clean>=250).mean()),mask

def focus_point(frame):
    """Measure the concentration of a compact light source away from the edges."""
    h, w = frame.shape[:2]
    crop = frame[h//10:h-h//10, w//10:w-w//10]
    gray = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
    smooth = cv2.GaussianBlur(gray.astype(np.float32), (5, 5), 1)
    high = smooth - cv2.GaussianBlur(smooth, (15, 15), 3)
    _, peak, _, (x, y) = cv2.minMaxLoc(high[8:-8, 8:-8])
    x += 8
    y += 8
    patch = gray[y-5:y+6, x-5:x+6].astype(np.float32)
    excess = np.maximum(patch - np.median(patch), 0)
    if peak < 5 or np.count_nonzero(excess > peak*.3) < 3 or patch.max() >= 250:
        return None
    score = peak * float(excess[4:7, 4:7].sum()) / max(1., float(excess.sum()))
    return (x/w, y/h, score)

class NightFocus:
    """Compare stable, repeated samples at nearby lens positions."""
    def __init__(self):
        self.steps = []
        self.retry = 0
        self.status = "waiting"
        self.locked = None

    def restore(self, a, write, now):
        changed = False
        if self.steps:
            changed |= write("focus_absolute", self.origin, a)
            changed |= write("focus_automatic_continuous", self.original_auto, a)
        self.steps = []
        self.retry = now + 180
        self.status = "locked" if self.locked is not None else "waiting"
        return changed

    def tick(self, a, write, point, now, eligible):
        lens = a.get("focus_absolute", {})
        auto = a.get("focus_automatic_continuous", {})
        if not eligible:
            return self.restore(a, write, now) if self.steps else False
        if not {"value","min","max"} <= lens.keys() or "value" not in auto:
            return False
        if not self.steps:
            if now < self.retry or point is None:
                return False
            self.origin = lens["value"]
            self.original_auto = auto["value"]
            step = max(lens.get("step", 1), 5)
            values = (self.origin, self.origin-step, self.origin+step,
                      self.origin-2*step, self.origin+2*step)
            self.steps = list(dict.fromkeys(clamp(v,lens) for v in values))
            self.samples = []
            self.results = {}
            self.index = 0
            self.misses = 0
            self.previous = point
            self.confirm = False
            self.status = "measuring"
            return write("focus_automatic_continuous", 0, a)
        if auto["value"] or lens["value"] != self.steps[self.index]:
            return self.restore(a,write,now)
        if point is None or math.hypot(point[0]-self.previous[0],point[1]-self.previous[1]) > .045:
            self.misses += 1
            if self.misses < 2:
                return False
            if self.index == 0 or self.confirm:
                return self.restore(a,write,now)
            score = 0.
        else:
            self.previous = point
            self.samples.append(point[2])
            if len(self.samples) < 3:
                return False
            score = float(np.median(self.samples))
        self.misses = 0
        self.samples = []
        val = self.steps[self.index]
        if self.confirm:
            if score < .8*self.results[val]:
                return self.restore(a,write,now)
            self.locked = val
            self.steps = []
            self.status = "locked"
            self.retry = now + 1800
            return False
        self.results[val] = score
        self.index += 1
        if self.index == len(self.steps):
            best = max(self.results,key=self.results.get)
            if self.results[best] < self.results[self.origin]*1.12:
                best = self.origin
            self.steps.append(best)
            self.confirm = True
        return write("focus_absolute", self.steps[self.index], a)

class NightExposure:
    """Compare repeated compact detail at supported shutter settings with fixed gain."""
    def __init__(self):
        self.settings=[]
        self.hold_until=0.
        self.best=None

    def choose(self, control, points, now):
        current=control["value"]
        if now<self.hold_until:return self.best
        if not self.settings:
            self.settings=list(dict.fromkeys(clamp(v,control) for v in
                (current,current*.65,current*.35,current*1.5,current*2)))
            self.origin=current
            self.index=0
            self.scores={}
            self.previous=None
            self.attempts=0
        target=self.settings[self.index]
        if current!=target:
            self.previous=None
            self.attempts+=1
            if self.attempts>=3:
                self.settings=[]
                self.best=current
                self.hold_until=now+600
                return current
            return target
        self.attempts=0
        xy=np.array([p[:2] for p in points],dtype=float).reshape(-1,2)
        if self.previous is None:
            self.previous=xy
            return target
        # Isolated flashes do not improve the exposure score.
        distances=np.linalg.norm(xy[:,None,:]-self.previous[None,:,:],axis=2)
        matches=set()
        for row in distances:
            if len(row) and row.min()<=3:matches.add(int(row.argmin()))
        self.scores[target]=len(matches)
        self.previous=None
        self.index+=1
        if self.index<len(self.settings):return self.settings[self.index]
        best=max(self.scores,key=self.scores.get)
        self.best=best if self.scores[best]>=self.scores[self.origin]+2 else self.origin
        self.settings=[]
        self.hold_until=now+600
        return self.best

class AutoCamera:
    def __init__(self,c):
        self.c=c;self.device=c["device"];self.active=True;self.last=0.;self.mode=None
        self.q=queue.Queue(maxsize=1);self.state={"mode":"initializing"};self.last_change=0.;self.day_clipped=0;self.day_manual=False
        self.bracket=None;self.restore_exposure=None
        self.last_format_query=0.;self.capture_format={};self.hardware_checked=False;self.hardware={}
        self.focus=NightFocus();self.exposure=NightExposure()
        self.thread=threading.Thread(target=self._work,daemon=True);self.thread.start()
    def close(self):
        self.active=False
        self.thread.join(timeout=5)
    def sample(self,frame,utc_synced):
        if not self.c.get("auto_camera",True):
            self.state={"mode":"manual controls preserved"};return
        now=time.monotonic()
        if now-self.last<12:return
        self.last=now
        g=cv2.cvtColor(cv2.resize(frame,(160,120),interpolation=cv2.INTER_AREA),cv2.COLOR_BGR2GRAY)
        mean=float(g.mean());p95=float(np.percentile(g,95));sat=float((g>=250).mean())
        sun=solar_altitude(datetime.datetime.now(datetime.timezone.utc),self.c.get("latitude"),self.c.get("longitude")) if utc_synced() else None
        glare=None
        if profile(sun,mean,p95,self.mode)!="day":
            mean,p95,sat,glare=lunar_glare_meter(g)
        point = focus_point(frame) if self.c.get("night_focus") is None and profile(sun,mean,p95,self.mode) == "night" and now >= self.focus.retry and min(frame.shape[:2]) >= 64 else None
        points=single_sources(cv2.cvtColor(cv2.resize(frame,(480,360)),cv2.COLOR_BGR2GRAY)) if profile(sun,mean,p95,self.mode)=="night" else []
        if glare is not None:
            points=[p for p in points if not glare[min(119,max(0,int((p[1]-1)/3))),min(159,max(0,int((p[0]-1)/3)))]]
        try:self.q.put_nowait((mean,p95,sat,sun,point,points,0. if glare is None else float(glare.mean())))
        except queue.Full:pass
    def set(self,name,val,available,restoring=False):
        if (not self.active and not restoring) or name not in available:return False
        ctl=available[name]
        if ctl.get("menus"):
            if val not in ctl["menus"]:return False
        else:val=clamp(val,ctl)
        if val==ctl.get("value"):return False
        r=subprocess.run(["/usr/bin/v4l2-ctl","-d",self.device,"--set-ctrl="+name+"="+str(val)],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=4)
        if r.returncode==0:ctl["value"]=val;return True
        return False
    def _work(self):
        while self.active:
            try:mean,p95,sat,sun,point,points,glare_fraction=self.q.get(timeout=1)
            except queue.Empty:continue
            try:
                a=controls(self.device)
                # Read-only negotiated format / frame interval, collected off capture thread.
                now=time.monotonic()
                if now-self.last_format_query>300:
                    self.last_format_query=now
                    try:
                        r=subprocess.run(["/usr/bin/v4l2-ctl","-d",self.device,"--get-parm","--get-fmt-video"],capture_output=True,text=True,timeout=4,check=True)
                        self.capture_format={"driver_report":r.stdout[:1500]}
                    except (OSError,ValueError,subprocess.SubprocessError):
                        self.capture_format={"driver_report":"unavailable"}
                if not self.hardware_checked:
                    self.hardware_checked=True
                    self.hardware=hardware_diagnostics(self.device,self.c["width"],self.c["height"])
                desired=profile(sun,mean,p95,self.mode)
                changed=False
                if not self.active:break
                auto=a.get("auto_exposure",{})
                modes=auto.get("menus",{})
                normal=next((k for k,v in modes.items() if "aperture priority" in v),None)
                if normal is None:normal=next((k for k,v in modes.items() if "auto mode" in v or "automatic" in v),None)
                manual=next((k for k,v in modes.items() if "manual" in v),None)
                bracket=self.bracket
                e=a.get("exposure_time_absolute",{})
                if desired=="night" and bracket and manual is not None and e:
                    target=clamp(bracket[0]*bracket[1],e)
                    changed=self.set("exposure_time_absolute",target,a)
                    actual=controls(self.device)
                    if changed:self.last_change=time.monotonic()
                    observed={k:v.get("value") for k,v in actual.items() if k in self.state.get("controls",{})}
                    ready=(observed.get("exposure_time_absolute")==target and observed.get("auto_exposure")==manual
                           and observed.get("focus_automatic_continuous",0)==0)
                    self.state=dict(self.state,controls=observed,bracket_ready=bracket if ready else None)
                    continue
                if self.restore_exposure is not None:
                    if desired=="night" and self.set("exposure_time_absolute",self.restore_exposure,a):
                        self.last_change=time.monotonic()
                    self.restore_exposure=None
                if desired != "night" and self.focus.steps:
                    changed |= self.focus.restore(a,self.set,time.monotonic())
                if desired != "night":
                    self.focus.locked = None
                if desired!="night" or sat>.06 or mean>110 or p95>245:self.exposure=NightExposure()
                if desired!="day":
                    self.day_clipped=0;self.day_manual=False
                if desired=="day":
                    # Persistent clipping may indicate that the automatic mode is ineffective.
                    e=a.get("exposure_time_absolute")
                    if self.mode!="day":
                        self.day_clipped=0;self.day_manual=False
                    self.day_clipped=self.day_clipped+1 if sat>.25 and mean>190 else 0
                    usable=manual is not None and e and "min" in e and "max" in e
                    if usable and self.day_clipped>=2:self.day_manual=True
                    if self.day_manual and not usable:self.day_manual=False
                    changed|=self.set("exposure_dynamic_framerate",0,a)
                    if self.day_manual:
                        changed|=self.set("auto_exposure",manual,a)
                        # Read back real firmware state rather than assuming a requested mode.
                        a=controls(self.device)
                        e=a.get("exposure_time_absolute")
                        if a.get("auto_exposure",{}).get("value")==manual and e and "min" in e and "max" in e:
                            gain=a.get("gain")
                            if gain and "min" in gain:changed|=self.set("gain",gain["min"],a)
                            ev=daylight_exposure(e.get("value",e["min"]),e["min"],e["max"],e.get("step",1),mean,p95,sat)
                            changed|=self.set("exposure_time_absolute",ev,a)
                        else:
                            self.day_manual=False
                            if normal is not None:changed|=self.set("auto_exposure",normal,a)
                    elif normal is not None:
                        changed|=self.set("auto_exposure",normal,a)
                    if self.c.get("night_focus") is None:changed|=self.set("focus_automatic_continuous",1,a)
                elif desired in ("night","twilight") and manual is not None:
                    changed|=self.set("exposure_dynamic_framerate",1,a)
                    changed|=self.set("auto_exposure",manual,a)
                    e=a.get("exposure_time_absolute");g=a.get("gain")
                    if e and "min" in e and "max" in e:
                        ev=e.get("value",e["min"])
                        probe=(desired=="night" and not self.focus.steps and not (sat>.06 or mean>110 or p95>245)
                               and (self.exposure.settings or self.exposure.best is not None or
                                    (ev==e["max"] and (not g or g.get("value")==g.get("max")))))
                        dark_target=night_dark_exposure(e,mean,p95,sat) if desired=="night" else None
                        if dark_target is not None:
                            self.exposure=NightExposure()
                            ev=dark_target
                        elif probe:ev=self.exposure.choose(e,points,time.monotonic())
                        elif sat>.06 or mean>110 or p95>245:ev=max(e["min"],ev*.65)
                        elif mean<26 and p95<110:ev=min(e["max"],max(ev+e.get("step",1),ev*1.6))
                        changed|=self.set("exposure_time_absolute",ev,a)
                    if g and "min" in g and "max" in g:
                        gv=g.get("value",g["min"]);step=max(1,round((g["max"]-g["min"])*.15))
                        if sat>.06 or mean>110 or p95>245:gv-=step
                        elif mean<24 and p95<100:gv+=step
                        changed|=self.set("gain",gv,a)
                    focus=self.c.get("night_focus")
                    if focus is not None and "focus_absolute" in a:
                        changed|=self.set("focus_automatic_continuous",0,a)
                        changed|=self.set("focus_absolute",int(focus),a)
                if self.c.get("night_focus") is None and desired == "night":
                    changed |= self.focus.tick(a,self.set,point,time.monotonic(),not changed and not self.exposure.settings)
                self.mode=desired
                # Read actual driver state: requests may be clamped by camera firmware.
                if changed:
                    self.last_change=time.monotonic()
                    a=controls(self.device)
                self.state={"mode":desired,"daylight_manual_fallback":bool(self.day_manual),"mean":round(mean,2),"p95":round(p95,1),"saturated_fraction":round(sat,4),
                            "sun_elevation":round(sun,2) if sun is not None else None,"moon_glare_fraction":round(glare_fraction,4),
                            "controls":{k:v.get("value") for k,v in a.items() if k in ("gain","auto_exposure","exposure_time_absolute","focus_absolute","focus_automatic_continuous","exposure_dynamic_framerate")},
                            "night_focus_state":self.focus.status if self.c.get("night_focus") is None else "manual",
                            "capture_format":self.capture_format,**self.hardware,"exposure_supported_range":{k:a.get("exposure_time_absolute",{}).get(k) for k in ("min","max","step","value")}}
            except (OSError,ValueError,subprocess.SubprocessError):
                self.state={"mode":"controls unavailable; preserving camera defaults"}
            finally:self.q.task_done()
        if self.focus.steps:
            try:
                current = controls(self.device)
                self.focus.restore(current, lambda k,v,a: self.set(k,v,a,restoring=True), time.monotonic())
            except (OSError, ValueError, subprocess.SubprocessError):
                pass
