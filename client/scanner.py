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
def capture_target(c):
    return min(15,max(int(c["fps"]),12 if c.get("fast_capture",True) else 3))

def recording_timing(times,requested):
    if not times or len(times)<2:return float(requested),[],0.
    offsets=[float(t-times[0]) for t in times]
    if any(not math.isfinite(v) for v in offsets) or any(b<=a for a,b in zip(offsets,offsets[1:])):
        raise ValueError("invalid recording timestamps")
    gaps=[b-a for a,b in zip(offsets,offsets[1:])]
    fps=max(.5,min(30.,(len(times)-1)/offsets[-1]))
    return fps,[round(v,4) for v in offsets],max(gaps)

def normal_preframes(ring,now):
    # Keep a two-second history sampled at about 8 FPS for ordinary video.
    # Short-event captures retain every frame instead.
    out=[];deadline=0.
    for t,f in ring:
        if now-t>2.0:continue
        if not out or t>=deadline:
            out.append((t,f));deadline=t+.105
    return out[-18:]

class ClipRecorder:
    """One active encode and at most one queued clip. No unbounded memory growth."""
    def __init__(self):
        self.q=queue.Queue(maxsize=1);self.done=threading.Event()
        self.lock=threading.Lock();self.saved=0;self.dropped=0;self.failed=0
        self.worker=threading.Thread(target=self._run,daemon=True)
        self.worker.start()
    def submit(self,records,c,first,center,duration,aspect,calibration,samples=None,transient=None):
        # Camera frames are immutable after resize. Share references, do not clone raw buffers.
        if not records or len(records)>100 or self.done.is_set():return False
        try:
            self.q.put_nowait((list(records),dict(c),first,center,duration,aspect,
                               dict(calibration) if calibration else None,list(samples or []),
                               dict(transient) if transient else None))
            return True
        except queue.Full:
            with self.lock:self.dropped+=1
            return False
    def _run(self):
        while not self.done.is_set() or not self.q.empty():
            try:job=self.q.get(timeout=.2)
            except queue.Empty:continue
            try:
                records,c,first,center,duration,aspect,calibration,samples,transient=job
                times,frames=zip(*records)
                if save_event(frames,c,first,center,duration,aspect,calibration,samples,transient,frame_times=times):
                    with self.lock:self.saved+=1
                else:
                    with self.lock:self.failed+=1
            except Exception:
                # A disk or encoder failure is visible in telemetry, but does not stop capture.
                with self.lock:self.failed+=1
            finally:
                self.q.task_done()
                job=records=frames=times=None
    def snapshot(self):
        with self.lock:return {"recordings_saved":self.saved,"recordings_dropped":self.dropped,
                               "recording_failures":self.failed,"recording_queue_depth":self.q.qsize()}
    def close(self):
        self.done.set();self.worker.join(timeout=8)

class ClockMonitor:
    def __init__(self):
        self.good=False;self.done=threading.Event()
        self.worker=threading.Thread(target=self._run,daemon=True);self.worker.start()
    def _run(self):
        while not self.done.is_set():
            self.good=clock_ok()
            self.done.wait(20)
    def synced(self):return self.good and not self.done.is_set()
    def close(self):self.done.set();self.worker.join(timeout=4)

def save_event(frames,c,first,center,duration,aspect,calibration,samples=None,transient=None,frame_times=None):
    if not frames:return False
    prune(c["quota_mb"])
    if shutil.disk_usage(ROOT).free<512*1024**2:return False
    if frame_times is not None and len(frame_times)!=len(frames):raise ValueError("timestamp count mismatch")
    playback,offsets,max_gap=recording_timing(frame_times,c["fps"])
    timing_meta={"recording_frame_count":len(frames),"recording_playback_fps":round(playback,3),
                 "recording_frame_offsets_seconds":offsets,"recording_max_gap_seconds":round(max_gap,4),
                 "recording_timing":"Host frame receipt; AVI uses average playback FPS, offsets preserve observed gaps."}

    ident=datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S")+"_"+secrets.token_hex(6)
    tmp=EVENTS/("."+ident);tmp.mkdir()
    dst=EVENTS/ident
    try:
        # AVI/MJPEG is widely playable and light enough for a Pi 3B+.
        h,w=frames[0].shape[:2]
        writer=cv2.VideoWriter(str(tmp/"clip.avi"),cv2.VideoWriter_fourcc(*"MJPG"),float(playback),(w,h))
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
                "recording_span_seconds":round(offsets[-1],3) if offsets else None,
                "classification":hint.replace("_"," "),"transient":transient,
                "azimuth_estimate":None,"elevation_estimate":None,"calibration":"not measured",
                "timing":"host frame receipt; event duration unknown",
                "motion_metrics":metrics,"image_track":[],"video_uploaded":False,
                "metadata_delivery":"queued; short streak metadata only" if report else "local only; brief event"}
            metadata.update(timing_meta)
            atomic_json(tmp/"event.json",metadata)
            if report:
                import hashlib
                body={"event_id":ident,"observed_at":first,"duration_seconds":0,"image_metrics":metrics}
                atomic_json(tmp/"report.json",{"token_hash":hashlib.sha256(c["token"].encode()).hexdigest(),"motion":body,"observation":None})
            # No media upload marker, even if private clip sharing is on.
            tmp.rename(dst)
            prune(c["quota_mb"])
            return True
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
        metadata.update(timing_meta)
        atomic_json(tmp/"event.json",metadata)
        tmp.rename(dst)
        metrics=metadata["motion_metrics"]
        vetted=(metrics.get("screening")=="compact_moving_source" and
                metrics.get("sample_count",0)>=4 and metrics.get("linearity",0)>=.65 and
                metrics.get("displacement_px",0)>=3 and metrics.get("global_change_fraction",1)<=.3)
        if c["share"] and c["token"] and not vetted:
            metadata["metadata_delivery"]="local only; insufficient compact track"
            atomic_json(dst/"event.json",metadata)
        current=config()
        if c["share"] and c["token"] and vetted and current.get("share") and current.get("enabled") and current.get("token")==c["token"] and all(current.get(k)==c.get(k) for k in ("latitude","longitude","device")):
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
        return True
    except Exception:
        shutil.rmtree(tmp,ignore_errors=True)
        raise
class StormVideo:
    """Write local MJPEG AVI on a separate thread using the scanner's existing frames."""
    def __init__(self, config):
        self.folder = ROOT / "storm-recordings"
        self.enabled = bool(config.get("share") and config.get("preview_share"))
        self.token_hash = __import__("hashlib").sha256(config["token"].encode()).hexdigest()
        self.limit = min(config.get("quota_mb", 1024), 1024) * 1024**2
        self.queue = queue.Queue(maxsize=40)
        self.last_check = self.end = self.lease = 0.
        self.recording = False
        self.seq = self.dropped = 0
        self.error = ""
        self.worker = None

    def sample(self, frame, now, history, fps):
        if not self.enabled:
            return
        if now-self.last_check >= 1:
            self.last_check = now
            cmd = read_json(ROOT/"storm-command.json", {}) or {}
            self.lease=self.end=0.
            try:
                with open("/proc/sys/kernel/random/boot_id") as boot:
                    valid=isinstance(cmd,dict) and cmd.get("token_hash")==self.token_hash and cmd.get("boot")==boot.read().strip()
                if valid:
                    self.lease=float(cmd.get("lease",0))
                    self.end=float(cmd.get("end",0))
            except (OSError,ValueError,TypeError):
                self.lease=self.end=0.
        active = now < self.end and self.end-now <= 7201 and now < self.lease <= now+100
        if active and not self.recording:
            self.seq += 1
            if self.worker is None:
                self.worker = threading.Thread(target=self.write,daemon=True)
                self.worker.start()
            for when, prior in history:
                if now-when <= 2:
                    self.offer((self.seq,when,prior,fps))
        if active:
            self.offer((self.seq,now,frame,fps))
        self.recording = active

    def offer(self, item):
        try:self.queue.put_nowait(item)
        except queue.Full:self.dropped += 1

    def prune(self):
        self.folder.mkdir(mode=0o700,parents=True,exist_ok=True)
        files=sorted(self.folder.glob("storm-*.avi"),key=lambda p:p.stat().st_mtime)
        used=sum(p.stat().st_size for p in files)
        for p in files:
            if used<self.limit-16*1024**2 and shutil.disk_usage(self.folder).free>256*1024**2:break
            size=p.stat().st_size;p.unlink();used-=size
        if shutil.disk_usage(self.folder).free<=256*1024**2:raise OSError("storage full")

    def write(self):
        out=None;path=None;sequence=None;first=last=0;count=wall_start=0
        def finish():
            nonlocal out,path
            if out is not None:
                out.release();out=None
                if path.is_file() and path.stat().st_size>0:
                    dest=self.folder/path.name[1:]
                    path.rename(dest)
                    if count>=2 and last>first:
                        check=cv2.VideoCapture(str(dest))
                        try:
                            if check.isOpened() and check.read()[0] and int(check.get(cv2.CAP_PROP_FRAME_COUNT))==count:
                                atomic_json(dest.with_suffix(".receipt"),[wall_start,wall_start+round((last-first)*1000),count])
                        finally:check.release()
                path=None
        try:
            while True:
                try:item=self.queue.get(timeout=1)
                except queue.Empty:
                    finish();continue
                if item is None:break
                seq,when,frame,fps=item
                try:
                    if out is None or sequence!=seq or when-first>=8 or when-last>2:
                        finish();self.prune()
                        first=when;sequence=seq;count=0;wall_start=round((time.time()-time.monotonic()+when)*1000)
                        stamp=datetime.fromtimestamp(time.time()-(time.monotonic()-when),timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
                        path=self.folder/(".storm-"+stamp+".avi")
                        out=cv2.VideoWriter(str(path),cv2.VideoWriter_fourcc(*"MJPG"),max(1,min(30,fps)),(frame.shape[1],frame.shape[0]))
                        if not out.isOpened():out=None;raise OSError("video encoder unavailable")
                    out.write(frame);count+=1;last=when;self.error=""
                except (OSError,cv2.error) as e:
                    self.error=str(e)[:90];finish()
        finally:finish()

    def close(self):
        if self.worker and self.worker.is_alive():
            try:self.queue.put(None,timeout=3)
            except queue.Full:return
            self.worker.join(timeout=4)

def encode_preview(source, fallback, night):
    if night:
        height, width = source.shape[:2]
        scale = min(1., 1920 / width, 1080 / height)
        if scale < 1:
            source = cv2.resize(source, (max(1, round(width * scale)), max(1, round(height * scale))), interpolation=cv2.INTER_AREA)
        for quality in (100, 95):
            ok, encoded = cv2.imencode(".jpg", source, [cv2.IMWRITE_JPEG_QUALITY, quality])
            if ok and encoded.nbytes <= 200 * 1024:
                return True, encoded
    return cv2.imencode(".jpg", fallback, [cv2.IMWRITE_JPEG_QUALITY, 75])

def open_camera(c,requested):
    target=capture_target(c)
    for fmt in (("YUYV","MJPG") if requested=="YUYV" else ("MJPG",)):
        cap=cv2.VideoCapture(c["device"],cv2.CAP_V4L2)
        try:
            if not cap.isOpened():raise RuntimeError("camera not available")
            fourcc=cv2.VideoWriter_fourcc(*fmt)
            cap.set(cv2.CAP_PROP_FOURCC,fourcc)
            cap.set(cv2.CAP_PROP_FRAME_WIDTH,c["width"]);cap.set(cv2.CAP_PROP_FRAME_HEIGHT,c["height"])
            cap.set(cv2.CAP_PROP_FPS,min(target,10) if fmt=="YUYV" else target)
            cap.set(cv2.CAP_PROP_BUFFERSIZE,1)
            if fmt=="YUYV":
                if int(cap.get(cv2.CAP_PROP_FOURCC))!=fourcc:raise RuntimeError("YUYV not negotiated")
                ok,probe=cap.read()
                if not ok or probe is None or probe.ndim!=3:raise RuntimeError("YUYV frame unavailable")
            return cap,fmt
        except Exception:
            cap.release()
            if fmt=="MJPG":raise
    raise RuntimeError("camera not available")

class CapturePump:
    """One camera reader, capped backlog; timestamps mark actual receipt."""
    def __init__(self,cap):
        self.cap=cap
        self.q=queue.Queue(maxsize=3)
        self.halt=threading.Event()
        self.lock=threading.Lock()
        self.receipts=collections.deque(maxlen=90)
        self.read_times=collections.deque(maxlen=90)
        self.grab_times=collections.deque(maxlen=90);self.retrieve_times=collections.deque(maxlen=90)
        self.drops=0;self.failures=0;self.total=0;self.error=None
        self.thread=threading.Thread(target=self._run,name="nightscanners-camera-reader",daemon=True)
    def start(self):self.thread.start()
    def _run(self):
        consecutive=0
        try:
            while not self.halt.is_set() and not stop.is_set():
                started=time.monotonic()
                # OpenCV read is grab followed by retrieve. Keep existing
                # receipt timestamps, additionally measure both stages.
                grabbed_ok=self.cap.grab()
                grabbed=time.monotonic()
                ok,frame=self.cap.retrieve() if grabbed_ok else (False,None)
                received=time.monotonic()
                if not ok or frame is None:
                    consecutive+=1
                    with self.lock:self.failures+=1
                    if consecutive>=8:raise RuntimeError("camera disconnected or capture failed")
                    self.halt.wait(.3);continue
                consecutive=0;received_utc=utc()
                with self.lock:
                    self.receipts.append(received);self.read_times.append(received-started);self.total+=1
                    self.grab_times.append(grabbed-started);self.retrieve_times.append(received-grabbed)
                item=(received,received_utc,frame)
                while not self.halt.is_set():
                    try:self.q.put_nowait(item);break
                    except queue.Full:
                        try:self.q.get_nowait();self.q.task_done()
                        except queue.Empty:continue
                        with self.lock:self.drops+=1
        except Exception as e:
            self.error=str(e)[:160]
        finally:
            self.cap.release()
    def get(self):
        try:
            item=self.q.get(timeout=.5);self.q.task_done();return item
        except queue.Empty:
            if self.error or not self.thread.is_alive():
                raise RuntimeError(self.error or "camera reader ended")
            return None
    def snapshot(self):
        with self.lock:
            t=list(self.receipts);read=list(self.read_times)
            fps=(len(t)-1)/(t[-1]-t[0]) if len(t)>=2 and t[-1]>t[0] else 0.
            return dict(capture_receipt_fps=round(min(120.,fps),2),capture_queue_drops=self.drops,
                        frames_received=self.total,capture_read_p95_ms=round(float(np.percentile(read,95))*1000,1) if read else 0.,
                        capture_grab_p95_ms=round(float(np.percentile(self.grab_times,95))*1000,1) if self.grab_times else 0.,
                        capture_retrieve_p95_ms=round(float(np.percentile(self.retrieve_times,95))*1000,1) if self.retrieve_times else 0.,
                        capture_read_failures=self.failures)
    def close(self):
        self.halt.set()
        self.thread.join(timeout=10)
        # Never open another handle while a stuck driver still owns this one.
        # systemd will restart the scanner process on exit.
        if self.thread.is_alive():raise SystemExit("camera reader did not stop")

def run_camera(c,recorder,clock,requested="MJPG"):
    cap,active_format=open_camera(c,requested)
    target=min(capture_target(c),10) if active_format=="YUYV" else capture_target(c)
    auto=AutoCamera(c)
    calibration=Calibration()
    exposure_index=0
    bracket_until=0.
    bracket_start=None
    storm=StormVideo(c)
    bg=None;ring=collections.deque(maxlen=32);event=None
    receipt_window=collections.deque(maxlen=90);last_receipt=None;late_frames=0;frame_count=0
    start=time.monotonic();last_status=0;last_check=0;last_event=-100;hit=0;fail=0;count=0;last_digest=None;unchanged_since=start;previous_center=None
    previous_gray=None;short=None;last_short=-100.;short_count=0
    capture_width=int(cap.get(cv2.CAP_PROP_FRAME_WIDTH));capture_height=int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
    negotiated_fps=round(cap.get(cv2.CAP_PROP_FPS),2)
    processing_times=collections.deque(maxlen=90);last_delivery=time.monotonic()
    pump=CapturePump(cap)
    pump.start()
    try:
        while not stop.is_set():
            tick=time.monotonic()
            if tick-last_check>3:
                if config()!=c:break
                last_check=tick
            item=pump.get()
            if item is None:
                if time.monotonic()-last_delivery>12:raise RuntimeError("camera reader timed out")
                continue
            last_delivery=time.monotonic()
            received,received_utc,frame=item
            processing_started=time.monotonic()
            if last_receipt is not None and received-last_receipt>2.5/target:late_frames+=1
            last_receipt=received;receipt_window.append(received);frame_count+=1
            eligible = (c.get("auto_camera",True) and c.get("auto_calibrate",True)
                        and c.get("share") and c.get("token") and auto.state.get("mode")=="night"
                        and auto.state.get("night_focus_state") in ("manual","locked")
                        and auto.state.get("controls",{}).get("exposure_time_absolute",0)>0)
            due=max(calibration.next_attempt,calibration.burst_due)
            if eligible and not calibration.frames and auto.bracket is None and received>=max(due,bracket_until) and not calibration.solution:
                bracket_start=auto.state["controls"]["exposure_time_absolute"]
                # Very dark sky: do not spend two thirds of calibration attempts
                # on shorter exposures. The driver clamps every request.
                dark=(auto.state.get("mean",255)<110 and auto.state.get("p95",255)<245
                      and auto.state.get("saturated_fraction",1)<=.01)
                auto.bracket=(bracket_start,(1.,1.25,1.5)[exposure_index%3] if dark else (1.,.5,.25)[exposure_index%3])
                auto.last=0.
                bracket_until=received+(85 if dark else 45)
                calibration.try_single=False
            bracket=auto.bracket
            ready=(bracket is None or (auto.state.get("bracket_ready")==bracket and received-auto.last_change>=2))
            had_frames=bool(calibration.frames)
            if ready and (bracket or not eligible or calibration.solution) and (had_frames or auto.q.unfinished_tasks==0):
                calibration.sample(frame,c,clock.synced,auto.state)
            if bracket and (not eligible or received>=bracket_until or (had_frames and not calibration.frames)):
                if had_frames and not calibration.frames:
                    exposure_index+=1
                calibration.frames.clear()
                calibration.scene=None
                auto.restore_exposure=bracket_start
                auto.bracket=None
                auto.last=0.
                bracket_until=received+(2 if had_frames and not calibration.frames else 30)
            if not calibration.frames:
                auto.sample(frame,clock.synced)
            preview_source=frame if tick-last_status>2 else None
            aspect=frame.shape[1]/frame.shape[0]
            if frame.shape[:2]!=(480,640):frame=cv2.resize(frame,(640,480),interpolation=cv2.INTER_AREA)
            rate=(len(receipt_window)-1)/(received-receipt_window[0]) if len(receipt_window)>1 and received>receipt_window[0] else target
            storm.sample(frame,received,ring,rate)
            gray=cv2.cvtColor(cv2.resize(frame,(320,240)),cv2.COLOR_BGR2GRAY)
            if bg is None:bg=gray.astype("float32")
            changed=cv2.countNonZero(cv2.threshold(cv2.absdiff(gray,cv2.convertScaleAbs(bg)),c["sensitivity"],255,cv2.THRESH_BINARY)[1])/gray.size
            if changed>.25 and calibration.solution:
                calibration.invalidate("scene changed; recalibration required")
            night=auto.state.get("mode")=="night" and float(gray.mean())<=60
            # Independent short-event lane with one active capture and a
            # conservative cooldown. No new trigger during exposure adjustments.
            stable=received-start>10 and received-auto.last_change>=3
            while ring and received-ring[0][0]>2.:ring.popleft()
            if short is not None:
                if not stable:
                    short=None
                else:
                    short["frames"].append((received,frame))
                    age=received-short["start"]
                    if short["info"]["hint"]=="flash_onset":
                        if age<=1.2 and flash_returned(gray,short["reference"]):
                            short["info"]["hint"]="brief_brightness_flash"
                        elif age>1.2:
                            short=None
                    if short is not None and (age>=1.2 or len(short["frames"])>=54):
                        if short["info"]["hint"]!="flash_onset":
                            if recorder.submit(short["frames"],c,short["utc"],(160,120),0,short["aspect"],None,transient=short["info"]):
                                short_count+=1
                        short=None
            elif stable and received-last_short>=15:
                candidate=short_probe(gray,previous_gray,bg,c["sensitivity"])
                if candidate:
                    before=list(ring)
                    candidate["trigger_index"]=len(before)
                    short={"frames":before+[(received,frame)],"start":received,"utc":received_utc,
                           "aspect":aspect,"info":candidate,"reference":previous_gray.copy() if candidate["hint"]=="flash_onset" else None}
                    last_short=received
            previous_gray=gray  # each loop creates a new, immutable grayscale frame
            center=motion(gray,bg,c["sensitivity"],night=night)
            if changed>.10 or time.monotonic()-auto.last_change<2.5:center=None

            cv2.accumulateWeighted(gray,bg,.035)
            if center is None:hit=0
            elif previous_center is None or math.hypot(center[0]-previous_center[0],center[1]-previous_center[1])>45:hit=1
            else:hit+=1
            previous_center=center
            if event and center and len(event["samples"])<40 and (not event["samples"] or received-event["start"]-event["samples"][-1][0]>=.18):
                last_point=event["samples"][-1]
                dt=received-event["start"]-last_point[0]
                if dt<=2 and ((center[0]-last_point[1])**2+(center[1]-last_point[2])**2)**.5<=max(6,65*dt):
                    event["samples"].append([round(received-event["start"],3),round(center[0],2),round(center[1],2)])
            if event:
                # Analyse every frame; sample ordinary video at ~8 FPS.
                # Keep the entire short-event lane at the measured camera rate.
                if received>=event["next_record"] and len(event["frames"])<100:
                    event["frames"].append((received,frame))
                    event["next_record"]=max(event["next_record"]+.125,received)
                if received-event["start"]>=8 or len(event["frames"])>=100:
                    if recorder.submit(event["frames"],c,event["utc"],event["center"],received-event["start"],event["aspect"],event["solution"] if event["key"]==calibration.key else None,event["samples"]):
                        count+=1
                    event=None;last_event=received
            elif received-start>10 and received-last_event>12 and hit>=(3 if night else 2):
                event={"frames":normal_preframes(ring,received)+[(received,frame)],"next_record":received+.125,"start":received,"utc":received_utc,"center":center,"aspect":aspect,"solution":calibration.event_solution(received_utc),"key":calibration.key,"samples":[[0.,round(center[0],2),round(center[1],2)]]}
            ring.append((received,frame))
            processing_times.append(time.monotonic()-processing_started)
            if tick-last_status>2:
                ok,buf=encode_preview(preview_source,frame,night)
                if ok:
                    p=ROOT/".preview.tmp";p.write_bytes(buf.tobytes());p.replace(ROOT/"preview.jpg")
                import hashlib
                digest=hashlib.sha256(gray.tobytes()).digest()
                if digest!=last_digest:unchanged_since=tick;last_digest=digest
                profile=dict(auto.state)
                profile.update(mean=round(float(gray.mean()),2),contrast=round(float(gray.std()),2),unchanged_seconds=min(86400,round(tick-unchanged_since,1)))
                gaps=np.diff(list(receipt_window))
                measured=(len(receipt_window)-1)/(receipt_window[-1]-receipt_window[0]) if len(receipt_window)>=2 and receipt_window[-1]>receipt_window[0] else 0.
                profile.update(capture_fourcc=active_format,capture_requested=requested,capture_width=capture_width,capture_height=capture_height,negotiated_fps=negotiated_fps,target_fps=target,measured_fps=round(min(120.,measured),2),
                               frame_gap_p95_ms=round(float(np.percentile(gaps,95))*1000,1) if len(gaps) else 0.,
                               late_frame_intervals=late_frames,frames_processed=frame_count,processing_p95_ms=round(float(np.percentile(processing_times,95))*1000,1),**pump.snapshot(),**recorder.snapshot())
                status("scanning",camera=c["device"],events_this_session=count,short_events_this_session=short_count,recording=bool(event or short),calibration=calibration.snapshot(),camera_profile=profile,actual_width=capture_width,actual_height=capture_height)
                last_status=tick
            stop.wait(max(0,1/target-(time.monotonic()-tick)))
    finally:
        try:pump.close()
        finally:storm.close();calibration.close();auto.close()
def main():
    from common import SensorMonitor
    from common import UltimateMonitor, SensorReporter
    monitors=[]
    for cls in (SensorMonitor,UltimateMonitor,SensorReporter):
        try:
            monitor=cls();monitor.start();monitors.append(monitor)
        except Exception:pass # Optional hardware must never block the camera.
    recorder=ClipRecorder();clock=ClockMonitor()
    failed_yuyv=None
    try:
        while not stop.is_set():
            requested="MJPG"
            try:
                c=validate(config())
                if not c["enabled"]:
                    (ROOT/"preview.jpg").unlink(missing_ok=True);status("waiting for setup");stop.wait(3);continue
                if c.get("sensor_only"):
                    (ROOT/"preview.jpg").unlink(missing_ok=True);status("sensor-only mode");stop.wait(3);continue
                requested=c.get("camera_format","MJPG")
                if failed_yuyv is not None and c!=failed_yuyv:failed_yuyv=None
                run_camera(c,recorder,clock,requested if failed_yuyv is None else "MJPG")
            except Exception as e:
                # Runtime failure switches back to MJPG for this configuration.
                if requested=="YUYV" and failed_yuyv is None:failed_yuyv=c
                (ROOT/"preview.jpg").unlink(missing_ok=True);status("camera/setup error",detail=str(e)[:160]);stop.wait(5)
    finally:
        for monitor in monitors:
            try:monitor.close()
            except Exception:pass
        clock.close();recorder.close()

if __name__=="__main__":main()

