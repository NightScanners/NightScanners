#!/usr/bin/python3
import time, collections, subprocess, secrets, shutil, signal, threading, queue
from datetime import datetime,timezone
from common import *
from calibration_client import Calibration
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
netq=queue.Queue(maxsize=40)
net={"state":"not connected"}
def network():
    last=0
    while not stop.is_set():
        c=config()
        if c["share"] and c["token"] and time.monotonic()-last>60:
            r=send("station/heartbeat",c["token"],{})
            net["state"]=str(r.get("state",r.get("error","connected")))
            last=time.monotonic()
        elif not c["share"]:net["state"]="local only"
        try:item=netq.get(timeout=2)
        except queue.Empty:continue
        if c["share"] and c["token"] and item["token"]==c["token"] and clock_ok() and net["state"]=="approved" and (("calibration_id" in item["body"] and c.get("auto_calibrate")) or ("calibration_id" not in item["body"] and c["calibrated"] and not c.get("auto_calibrate"))):
            result=send("observations",c["token"],item["body"])
            net["last_report"]="accepted (pending review)" if result.get("ok") else str(result.get("error","not accepted"))
        netq.task_done()
threading.Thread(target=network,daemon=True).start()
def status(state,**kw):atomic_json(STATUS,dict(version=VERSION,state=state,time=utc(),network=net.copy(),**kw))
def motion(gray,bg,threshold):
    diff=cv2.absdiff(gray,cv2.convertScaleAbs(bg))
    mask=cv2.threshold(diff,threshold,255,cv2.THRESH_BINARY)[1]
    # Reject global changes such as exposure adjustments.
    fraction=cv2.countNonZero(mask)/mask.size
    if fraction>.10:return None
    n,labels,stats,centers=cv2.connectedComponentsWithStats(mask,8)
    candidates=[]
    for i in range(1,n):
        x,y,w,h,area=stats[i]
        if 3<=area<=500 and w<=70 and h<=70 and x>1 and y>1 and x+w<gray.shape[1]-1 and y+h<gray.shape[0]-1:
            candidates.append((area,tuple(map(float,centers[i]))))
    return max(candidates,key=lambda t:t[0])[1] if candidates else None
def save_event(frames,c,first,center,duration,aspect,calibration):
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
        cv2.imwrite(str(tmp/"thumbnail.jpg"),frames[len(frames)//2],[cv2.IMWRITE_JPEG_QUALITY,80])
        a,e=angles(center[0],center[1],320,240,c,aspect)
        metadata={"event_id":ident,"observed_at":first,"duration_seconds":round(duration,2),"classification":"motion candidate","azimuth_estimate":round(a,3),"elevation_estimate":round(e,3),"calibration":"operator-confirmed approximation" if c["calibrated"] else "unverified","timing":"host UTC, not sensor timestamp","video_uploaded":False,"metadata_delivery":"not tracked locally"}
        if c.get("auto_calibrate"):
            metadata["calibration"]="star solution available" if calibration else "no fresh star solution"
            metadata["azimuth_estimate"]=None
            metadata["elevation_estimate"]=None
            if calibration:
                metadata["calibration_id"]=calibration["id"]
                metadata["calibration_fit_rms_deg"]=calibration["fit_rms_deg"]
                metadata["pixel_x"]=max(1,min(calibration["width"],(center[0]+.5)*calibration["width"]/320+.5))
                metadata["pixel_y"]=max(1,min(calibration["height"],(center[1]+.5)*calibration["height"]/240+.5))
        atomic_json(tmp/"event.json",metadata)
        tmp.rename(dst)
        if c["share"] and c["token"]:
            body={"event_id":ident,"observed_at":first,"duration_seconds":min(duration,600)}
            if c.get("auto_calibrate") and calibration:
                # Source positions use FITS 1-based coordinates at the original aspect ratio.
                body.update(calibration_id=calibration["id"],camera_key=calibration["camera_key"],
                    pixel_x=max(1,min(calibration["width"],(center[0]+.5)*calibration["width"]/320+.5)),
                    pixel_y=max(1,min(calibration["height"],(center[1]+.5)*calibration["height"]/240+.5)))
            elif not c.get("auto_calibrate") and c["calibrated"] and e>=0:
                body.update(azimuth=a,elevation=e)
            if "calibration_id" in body or "azimuth" in body:
                try:netq.put_nowait({"token":c["token"],"body":body})
                except queue.Full:pass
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
    calibration=Calibration()
    bg=None;ring=collections.deque(maxlen=c["fps"]*2);event=None
    start=time.monotonic();last_status=0;last_check=0;last_event=-100;hit=0;fail=0;count=0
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
            calibration.sample(frame,c,clock_ok)
            aspect=frame.shape[1]/frame.shape[0]
            frame=cv2.resize(frame,(640,480),interpolation=cv2.INTER_AREA)
            gray=cv2.cvtColor(cv2.resize(frame,(320,240)),cv2.COLOR_BGR2GRAY)
            if bg is None:bg=gray.astype("float32")
            changed=cv2.countNonZero(cv2.threshold(cv2.absdiff(gray,cv2.convertScaleAbs(bg)),c["sensitivity"],255,cv2.THRESH_BINARY)[1])/gray.size
            if changed>.25 and calibration.solution:
                calibration.invalidate("scene changed; recalibration required")
            center=motion(gray,bg,c["sensitivity"])
            cv2.accumulateWeighted(gray,bg,.035)
            hit=hit+1 if center else 0
            if event:
                event["frames"].append(frame.copy())
                if tick-event["start"]>=8 or len(event["frames"])>=c["fps"]*11:
                    save_event(event["frames"],c,event["utc"],event["center"],tick-event["start"],event["aspect"],event["solution"] if event["key"]==calibration.key else None)
                    count+=1;event=None;last_event=tick
            elif tick-start>10 and tick-last_event>12 and hit>=2:
                event={"frames":list(ring)+[frame.copy()],"start":tick,"utc":utc(),"center":center,"aspect":aspect,"solution":calibration.event_solution(utc()),"key":calibration.key}
            ring.append(frame.copy())
            if tick-last_status>2:
                ok,buf=cv2.imencode(".jpg",frame,[cv2.IMWRITE_JPEG_QUALITY,75])
                if ok:
                    p=ROOT/".preview.tmp";p.write_bytes(buf.tobytes());p.replace(ROOT/"preview.jpg")
                status("scanning",camera=c["device"],events_this_session=count,recording=bool(event),calibration=calibration.snapshot(),actual_width=int(cap.get(cv2.CAP_PROP_FRAME_WIDTH)),actual_height=int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT)))
                last_status=tick
            stop.wait(max(0,1/c["fps"]-(time.monotonic()-tick)))
    finally:calibration.close();cap.release()
while not stop.is_set():
    try:
        c=validate(config())
        if not c["enabled"]:
            (ROOT/"preview.jpg").unlink(missing_ok=True);status("waiting for setup");stop.wait(3);continue
        run_camera(c)
    except Exception as e:
        (ROOT/"preview.jpg").unlink(missing_ok=True);status("camera/setup error",detail=str(e)[:160]);stop.wait(5)

