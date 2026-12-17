#!/usr/bin/python3
import math,time, collections, subprocess, secrets, shutil, signal, threading, queue
from datetime import datetime,timezone
from common import ROOT, STATUS, EVENTS, VERSION, LINK, config, validate, read_json, atomic_json, angles
from calibration_client import Calibration
from auto_camera import AutoCamera
from event_metrics import summarize, screen_recording, short_probe, flash_returned
import cv2
import numpy as np
cv2.setNumThreads(1)
stop=threading.Event()
signal.signal(signal.SIGTERM,lambda *a:stop.set())
signal.signal(signal.SIGINT,lambda *a:stop.set())
EVENTS.mkdir(parents=True,exist_ok=True)
for abandoned in EVENTS.glob(".*"):
    if abandoned.is_dir():shutil.rmtree(abandoned,ignore_errors=True)
def utc():return datetime.now(timezone.utc).isoformat()
def clock_ok():
    try:return subprocess.check_output(["timedatectl","show","-p","NTPSynchronized","--value"],timeout=3,text=True).strip()=="yes"
    except (OSError,subprocess.SubprocessError):return False
def prune(quota):
    entries=[]
    for p in EVENTS.iterdir():
        if p.is_dir() and not p.name.startswith("."):
            try:entries.append((p.stat().st_mtime,p,sum(f.stat().st_size for f in p.iterdir() if f.is_file())))
            except OSError:pass
    total=sum(x[2] for x in entries)
    for _,p,n in sorted(entries):
        if total<=quota*1024**2 and shutil.disk_usage(ROOT).free>512*1024**2:break
        shutil.rmtree(p,ignore_errors=True);total-=n
    return total
def status(state,**kw):
    link=read_json(LINK,{}) or {}
    public_link={k:v for k,v in link.items() if k not in ("token_hash","profile_hash")}
    atomic_json(STATUS,dict(version=VERSION,state=state,time=utc(),network=public_link,**kw))
def motion(gray,bg,threshold,night=False):
    diff=gray.astype(np.float32)-bg
    med=float(np.median(diff));noise=max(1.,float(np.median(np.abs(diff-med)))*1.4826)
    # Lower only the intensity floor for genuinely dark, low-noise frames.
    # Keep the global-shift and five-sigma noise gates at all times.
    floor=max(6.,threshold*.65) if night and float(np.median(gray))<=60 else threshold
    gate=max(floor,5*noise)
    if abs(med)>8 or float((np.abs(diff-med)>gate).mean())>.10:return None
    mask=((diff-med)>gate).astype(np.uint8)*255
    n,labels,stats,centers=cv2.connectedComponentsWithStats(mask,8)
    candidates=[]
    for i in range(1,n):
        x,y,w,h,area=stats[i]
        if 3<=area<=500 and w<=70 and h<=70 and x>1 and y>1 and x+w<gray.shape[1]-1 and y+h<gray.shape[0]-1:
            candidates.append((area,tuple(map(float,centers[i]))))
    return max(candidates,key=lambda t:t[0])[1] if candidates else None
def save_event(frames,c,first,center,duration,aspect,calibration,samples=None,transient=None):
    if not frames:return
    prune(c["quota_mb"])
    if shutil.disk_usage(ROOT).free<512*1024**2:return
    ident=datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S")+"_"+secrets.token_hex(6)
    tmp=EVENTS/("."+ident);tmp.mkdir()
    dst=EVENTS/ident
    try:
        # AVI/MJPEG is widely playable and light enough for a Pi 3B+.
        h,w=frames[0].shape[:2]
        writer=cv2.VideoWriter(str(tmp/"clip.avi"),cv2.VideoWriter_fourcc(*"MJPG"),float(c["fps"]),(w,h))
        if not writer.isOpened():raise RuntimeError("video encoder unavailable")
        try:
            for frame in frames:writer.write(frame)
        finally:writer.release()
        if (tmp/"clip.avi").stat().st_size<1024:raise RuntimeError("empty recording")
        trigger_index=int(transient["trigger_index"]) if transient else len(frames)//2
        if not 0<=trigger_index<len(frames):raise ValueError("invalid trigger frame")
        cv2.imwrite(str(tmp/"thumbnail.jpg"),frames[trigger_index],[cv2.IMWRITE_JPEG_QUALITY,80])
        if transient:
            # Single-frame evidence must never be promoted to an angular track.
            # The saved clip includes surrounding frames, not the measured duration of the object.
            hint=transient["hint"]
            if hint not in ("brief_streak_candidate","brief_brightness_flash"):raise ValueError("invalid short event")
            metrics={"kind":"insufficient_track","sample_count":1 if hint=="brief_streak_candidate" else 0,
                     "screening":"no_consistent_track","transient_hint":hint}
            for k in ("streak_length_px","streak_elongation","peak_delta"):
                if k in transient:metrics[k]=transient[k]
            current=config()
            report=(hint=="brief_streak_candidate" and c["share"] and c["token"]
                    and current.get("enabled") and current.get("share") and current.get("token")==c["token"])
            metadata={"event_id":ident,"observed_at":first,"duration_seconds":0,
                "recording_span_seconds":round(len(frames)/float(c["fps"]),2),
                "classification":hint.replace("_"," "),"transient":transient,
                "azimuth_estimate":None,"elevation_estimate":None,"calibration":"not measured",
                "timing":"host frame receipt; event duration unknown",
                "motion_metrics":metrics,"image_track":[],"video_uploaded":False,
                "metadata_delivery":"queued; short streak metadata only" if report else "local only; brief event"}
            atomic_json(tmp/"event.json",metadata)
            if report:
                import hashlib
                body={"event_id":ident,"observed_at":first,"duration_seconds":0,"image_metrics":metrics}
                atomic_json(tmp/"report.json",{"token_hash":hashlib.sha256(c["token"].encode()).hexdigest(),"motion":body,"observation":None})
            # No media upload marker, even if private clip sharing is on.
            tmp.rename(dst)
            prune(c["quota_mb"])
            return
        a,e=angles(center[0],center[1],320,240,c,aspect)
        metadata={"event_id":ident,"observed_at":first,"duration_seconds":round(duration,2),"classification":"motion candidate","azimuth_estimate":round(a,3),"elevation_estimate":round(e,3),"calibration":"operator-confirmed approximation" if c["calibrated"] else "unverified","timing":"host UTC, not sensor timestamp","video_uploaded":False,"metadata_delivery":"queued" if c["share"] else "local only"}
        if c.get("auto_calibrate"):
            metadata["calibration"]="star solution available" if calibration else "no fresh star solution"
            metadata["azimuth_estimate"]=None
            metadata["elevation_estimate"]=None
            if calibration:
                metadata["calibration_id"]=calibration["id"]
                metadata["calibration_fit_rms_deg"]=calibration["fit_rms_deg"]
                metadata["pixel_x"]=max(1,min(calibration["width"],(center[0]+.5)*calibration["width"]/320+.5))
                metadata["pixel_y"]=max(1,min(calibration["height"],(center[1]+.5)*calibration["height"]/240+.5))
        metadata["motion_metrics"]=summarize(samples or [])
        metadata["motion_metrics"].update(screen_recording(frames,metadata["motion_metrics"]))
        metadata["image_track"]=(samples or [])[:40]
        atomic_json(tmp/"event.json",metadata)
        tmp.rename(dst)
        metrics=metadata["motion_metrics"]
        vetted=(metrics.get("screening")=="compact_moving_source" and
                metrics.get("sample_count",0)>=4 and metrics.get("linearity",0)>=.65 and
                metrics.get("displacement_px",0)>=3 and metrics.get("global_change_fraction",1)<=.3)
        if c["share"] and c["token"] and not vetted:
            metadata["metadata_delivery"]="local only; insufficient compact track"
            atomic_json(dst/"event.json",metadata)
        if c["share"] and c["token"] and vetted:
            body={"event_id":ident,"observed_at":first,"duration_seconds":min(duration,600),"image_metrics":metadata["motion_metrics"]}
            obs=dict(body)
            if c.get("auto_calibrate") and calibration:
                obs.update(calibration_id=calibration["id"],camera_key=calibration["camera_key"],
                    pixel_x=max(1,min(calibration["width"],(center[0]+.5)*calibration["width"]/320+.5)),
                    pixel_y=max(1,min(calibration["height"],(center[1]+.5)*calibration["height"]/240+.5)))
            elif not c.get("auto_calibrate") and c["calibrated"] and e>=0:
                obs.update(azimuth=a,elevation=e)
            if "calibration_id" not in obs and "azimuth" not in obs:obs=None
            metrics=metadata["motion_metrics"]
            if calibration and c.get("auto_calibrate") and samples and len(samples)>=3 and metrics.get("screening")=="compact_moving_source" and metrics.get("linearity",0)>=.65 and metrics.get("displacement_px",0)>=3:
                # Only upload a sampled trace for a recent, star-solved, same-camera sky event.
                points=[[t,max(1,min(calibration["width"],(x+.5)*calibration["width"]/320+.5)),max(1,min(calibration["height"],(y+.5)*calibration["height"]/240+.5))] for t,x,y in samples[:40]]
                body["sky_samples"]={"calibration_id":calibration["id"],"camera_key":calibration["camera_key"],"samples":points}

            import hashlib
            atomic_json(dst/"report.json",{"token_hash":hashlib.sha256(c["token"].encode()).hexdigest(),"motion":body,"observation":obs})
            if c.get("clip_share") and c.get("media_epoch"):
                current=config()
                if current.get("clip_share") and current.get("media_epoch")==c["media_epoch"] and current.get("share") and current.get("enabled") and current.get("token")==c["token"]:
                    atomic_json(dst/"media.json",{"token_hash":hashlib.sha256(c["token"].encode()).hexdigest(),"media_epoch":c["media_epoch"],"event_id":ident})

        prune(c["quota_mb"])
    except Exception:
        shutil.rmtree(tmp,ignore_errors=True)
        raise
def run_camera(c):
    cap=cv2.VideoCapture(c["device"],cv2.CAP_V4L2)
    if not cap.isOpened():cap.release();raise RuntimeError("camera not available")
    cap.set(cv2.CAP_PROP_FOURCC,cv2.VideoWriter_fourcc(*"MJPG"))
    cap.set(cv2.CAP_PROP_FRAME_WIDTH,c["width"]);cap.set(cv2.CAP_PROP_FRAME_HEIGHT,c["height"])
    cap.set(cv2.CAP_PROP_FPS,c["fps"]);cap.set(cv2.CAP_PROP_BUFFERSIZE,1)
    auto=AutoCamera(c)
    calibration=Calibration()
    bg=None;ring=collections.deque(maxlen=c["fps"]*2);event=None
    start=time.monotonic();last_status=0;last_check=0;last_event=-100;hit=0;fail=0;count=0;last_digest=None;unchanged_since=start;previous_center=None
    previous_gray=None;short=None;last_short=-100.;short_count=0
    try:
        while not stop.is_set():
            tick=time.monotonic()
            if tick-last_check>3:
                if config()!=c:break
                last_check=tick
            ok,frame=cap.read()
            if not ok:
                fail+=1
                if fail>=8:raise RuntimeError("camera disconnected or capture failed")
                stop.wait(.3);continue
            fail=0
            # Timestamp the receipt after the camera read, not before it.
            received=time.monotonic();received_utc=utc()
            auto.sample(frame,clock_ok)
            calibration.sample(frame,c,clock_ok,auto.state)
            aspect=frame.shape[1]/frame.shape[0]
            frame=cv2.resize(frame,(640,480),interpolation=cv2.INTER_AREA)
            gray=cv2.cvtColor(cv2.resize(frame,(320,240)),cv2.COLOR_BGR2GRAY)
            if bg is None:bg=gray.astype("float32")
            changed=cv2.countNonZero(cv2.threshold(cv2.absdiff(gray,cv2.convertScaleAbs(bg)),c["sensitivity"],255,cv2.THRESH_BINARY)[1])/gray.size
            if changed>.25 and calibration.solution:
                calibration.invalidate("scene changed; recalibration required")
            night=auto.state.get("mode")=="night" and float(gray.mean())<=60
            # Independent short-event lane with one active capture and a
            # conservative cooldown. No new trigger during exposure adjustments.
            stable=received-start>10 and received-auto.last_change>=3
            if short is not None:
                if not stable:
                    short=None
                else:
                    short["frames"].append(frame.copy())
                    age=received-short["start"]
                    if short["info"]["hint"]=="flash_onset":
                        if age<=1.2 and flash_returned(gray,short["reference"]):
                            short["info"]["hint"]="brief_brightness_flash"
                        elif age>1.2:
                            short=None
                    if short is not None and (age>=1.2 or len(short["frames"])>=c["fps"]*4):
                        if short["info"]["hint"]!="flash_onset":
                            save_event(short["frames"],c,short["utc"],(160,120),0,short["aspect"],None,transient=short["info"])
                            short_count+=1
                        short=None
            elif stable and received-last_short>=15:
                candidate=short_probe(gray,previous_gray,bg,c["sensitivity"])
                if candidate:
                    before=list(ring)
                    candidate["trigger_index"]=len(before)
                    short={"frames":before+[frame.copy()],"start":received,"utc":received_utc,
                           "aspect":aspect,"info":candidate,"reference":previous_gray.copy() if candidate["hint"]=="flash_onset" else None}
                    last_short=received
            previous_gray=gray.copy()
            center=motion(gray,bg,c["sensitivity"],night=night)
            if changed>.10 or time.monotonic()-auto.last_change<2.5:center=None

            cv2.accumulateWeighted(gray,bg,.035)
            if center is None:hit=0
            elif previous_center is None or math.hypot(center[0]-previous_center[0],center[1]-previous_center[1])>45:hit=1
            else:hit+=1
            previous_center=center
            if event and center and len(event["samples"])<40 and (not event["samples"] or tick-event["start"]-event["samples"][-1][0]>=.18):
                last_point=event["samples"][-1]
                dt=tick-event["start"]-last_point[0]
                if dt<=2 and ((center[0]-last_point[1])**2+(center[1]-last_point[2])**2)**.5<=max(6,65*dt):
                    event["samples"].append([round(tick-event["start"],3),round(center[0],2),round(center[1],2)])
            if event:
                event["frames"].append(frame.copy())
                if tick-event["start"]>=8 or len(event["frames"])>=c["fps"]*11:
                    save_event(event["frames"],c,event["utc"],event["center"],tick-event["start"],event["aspect"],event["solution"] if event["key"]==calibration.key else None,event["samples"])
                    count+=1;event=None;last_event=tick
            elif tick-start>10 and tick-last_event>12 and hit>=(3 if night else 2):
                event={"frames":list(ring)+[frame.copy()],"start":tick,"utc":utc(),"center":center,"aspect":aspect,"solution":calibration.event_solution(utc()),"key":calibration.key,"samples":[[0.,round(center[0],2),round(center[1],2)]]}
            ring.append(frame.copy())
            if tick-last_status>2:
                ok,buf=cv2.imencode(".jpg",frame,[cv2.IMWRITE_JPEG_QUALITY,75])
                if ok:
                    p=ROOT/".preview.tmp";p.write_bytes(buf.tobytes());p.replace(ROOT/"preview.jpg")
                import hashlib
                digest=hashlib.sha256(gray.tobytes()).digest()
                if digest!=last_digest:unchanged_since=tick;last_digest=digest
                profile=dict(auto.state)
                profile.update(mean=round(float(gray.mean()),2),contrast=round(float(gray.std()),2),unchanged_seconds=min(86400,round(tick-unchanged_since,1)))
                status("scanning",camera=c["device"],events_this_session=count,short_events_this_session=short_count,recording=bool(event or short),calibration=calibration.snapshot(),camera_profile=profile,actual_width=int(cap.get(cv2.CAP_PROP_FRAME_WIDTH)),actual_height=int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT)))
                last_status=tick
            stop.wait(max(0,1/c["fps"]-(time.monotonic()-tick)))
    finally:calibration.close();auto.close();cap.release()
while not stop.is_set():
    try:
        c=validate(config())
        if not c["enabled"]:
            (ROOT/"preview.jpg").unlink(missing_ok=True);status("waiting for setup");stop.wait(3);continue
        run_camera(c)
    except Exception as e:
        (ROOT/"preview.jpg").unlink(missing_ok=True);status("camera/setup error",detail=str(e)[:160]);stop.wait(5)

