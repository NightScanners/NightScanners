import time, math, hashlib, secrets, threading, collections, queue
from datetime import datetime, timezone
import cv2
import numpy as np
from common import config,send,ROOT,atomic_json
from star_extract import single_sources,extract_stars,gray_frame,coarse_scene,scene_changed,STACK_COUNT,STACK_INTERVAL,unsuitable_star_frame,foreground_mask,small_sky
BURST_PERIOD = 360
BURST_FRAMES = 12
DEEP_BURST_FRAMES = 36
FAINT_BURST_FRAMES = 72
BURST_INTERVAL = .45

def burst_target(profile,width,height):
    p=profile or {}
    # Longer sample integration rather than a longer unverified hardware shutter.
    if (p.get("mode")=="night" and p.get("mean",255)<5 and p.get("p95",255)<12
            and p.get("saturated_fraction",1)<=.01):
        # Bound raw memory to about 45 MiB even at the largest supported star frame.
        target=FAINT_BURST_FRAMES if p.get("mean",255)<2 and p.get("p95",255)<5 else DEEP_BURST_FRAMES
        return max(BURST_FRAMES,min(target,45*1024*1024//(width*height)))
    return BURST_FRAMES

def new_frame(gray,seen):
    fingerprint=hashlib.blake2s(gray.tobytes(),digest_size=16).digest()
    if fingerprint in seen:return False
    seen.add(fingerprint)
    return True

class Calibration:
    def __init__(self):
        self.key=secrets.token_hex(16);self.frames=[];self.last_frame=0.;self.next_attempt=0.
        self.pending=queue.Queue(maxsize=1);self.solution=None;self.active=True
        self.status={"state":"waiting for stars"};self.dim=None;self.scene=None;self.reference=None;self.solve_reference=None;self.last_scene_check=0.;self.first_capture=None
        self.try_single=True
        self.day_ref=None;self.day_at=0.;self.mask_attempt=0
        self.burst_due=0.
        self.last_burst=None
        self.fast_remaining=2
        self.worker=threading.Thread(target=self._work,daemon=True);self.worker.start()
    def close(self):
        self.active=False;self.solution=None
    def invalidate(self,reason):
        self.solution=None;self.key=secrets.token_hex(16);self.frames=[];self.burst_due=0.;self.last_burst=None;self.next_attempt=time.monotonic()+10;self.scene=None;self.reference=None;self.solve_reference=None;self.first_capture=None
        self.fast_remaining=2
        self.status={"state":reason}
    def sample(self,raw,c,clock_ok,camera_profile=None):
        if not(c["share"] and c["token"] and c.get("auto_calibrate",True)):
            self.solution=None;self.frames=[];self.status={"state":"automatic calibration off"};return
        t=time.monotonic()
        profile=camera_profile or {}
        # Keep a small in-memory daytime reference, never publish it or alter evidence.
        if profile.get("mode")=="day" and profile.get("mean",0)>70 and t-self.day_at>60:
            self.day_ref=small_sky(gray_frame(raw));self.day_at=t
        h,w=raw.shape[:2]
        scale=min(1.,1280/w,960/h);width=round(w*scale);height=round(h*scale)
        if height<180 or width<240:
            self.status={"state":"camera resolution too low"};self.next_attempt=t+60;return
        if self.dim!=(width,height):
            self.invalidate("camera dimensions changed");self.dim=(width,height);self.next_attempt=t
        check_reference=self.reference if self.solution is not None else self.solve_reference
        if t-self.last_scene_check>=2 and check_reference is not None:
            self.last_scene_check=t
            small=coarse_scene(gray_frame(raw))
            if scene_changed(check_reference,small):
                self.invalidate("scene changed; recalibration required");return
        if t<self.next_attempt or (not self.frames and t<self.burst_due) or t-self.last_frame<BURST_INTERVAL:return
        if not self.frames and not clock_ok():
            self.status={"state":"waiting for synchronized UTC clock"};self.next_attempt=t+60;return
        gray=gray_frame(cv2.resize(raw,(width,height),interpolation=cv2.INTER_AREA))
        reason=unsuitable_star_frame(gray,camera_profile)
        if reason:
            self.invalidate(reason);self.next_attempt=t+60;return
        controls=(camera_profile or {}).get("controls",{})
        if not self.frames and controls.get("focus_automatic_continuous")==1:
            self.status={"state":"waiting for fixed focus"}
            self.next_attempt=t+5
            return
        small=coarse_scene(gray)
        if self.scene is not None and scene_changed(self.scene,small):
            self.invalidate("camera or brightness changed during star stack");return
        self.last_frame=t
        now=datetime.now(timezone.utc)
        if self.try_single and not self.frames:
            self.try_single=False
            stars=single_sources(gray)
            if len(stars)>=12 and self.pending.empty():
                self.next_attempt=t+BURST_PERIOD
                self.solve_reference=small
                body=dict(width=width,height=height,camera_key=self.key,captured_at=now.isoformat(),stars=stars)
                self.pending.put_nowait((self.key,c["token"],body,[],small))
                self.status={"state":"matching a single sky frame"}
                return
        if not self.frames:
            self.burst_due=t+BURST_PERIOD
            self.scene=small;self.first_capture=now
        if not self.frames:
            self.bracket_capture=bool((camera_profile or {}).get("bracket_ready"))
            self.burst_target=burst_target(camera_profile,width,height)
            self.burst_fingerprints=set()
        # Repeated decoded frames provide no additional independent samples.
        if not new_frame(gray,self.burst_fingerprints):
            return
        self.frames.append(gray)
        if len(self.frames)<self.burst_target:
            self.status={"state":"stacking sky frames","frames":len(self.frames),"target_frames":self.burst_target};return
        captured=self.first_capture+(now-self.first_capture)/2
        frames,self.frames=self.frames,[]
        reference=self.scene
        self.scene=None;self.first_capture=None
        if not clock_ok():
            self.status={"state":"waiting for synchronized UTC clock"};self.next_attempt=t+60;return
        if self.pending.full():
            self.next_attempt=t+60;return
        self.next_attempt=self.burst_due
        self.solve_reference=reference
        body=dict(width=width,height=height,camera_key=self.key,captured_at=captured.isoformat(),local_bracket=self.bracket_capture)
        self.pending.put_nowait((self.key,c["token"],body,frames,reference))
        self.status={"state":"analyzing stacked sky frames","frames":len(frames)}
    def _work(self):
        while self.active:
            try:key,token,body,frames,reference=self.pending.get(timeout=2)
            except queue.Empty:continue
            try:
                if frames:
                    self.mask_attempt+=1
                    mask,mask_kind=None,"periodic full"
                    if self.mask_attempt%3!=0:
                        day=self.day_ref if 0<time.monotonic()-self.day_at<43200 else None
                        mask,mask_kind=foreground_mask(frames[len(frames)//2],day)
                    stars,diagnostics=extract_stars(frames,diagnostics=True,sky_mask=mask,faint=len(frames)>=48)
                    if mask is not None and len(stars)<12:
                        stars,diagnostics=extract_stars(frames,diagnostics=True,faint=len(frames)>=48)
                        mask_kind+="; unfiltered fallback"
                    diagnostics["foreground_mask"]=mask_kind
                    if self.active and key==self.key:
                        self.last_burst=dict(frames=len(frames),points=len(stars),captured_at=body["captured_at"],foreground_mask=mask_kind,sky_mask_applied=diagnostics.get("sky_mask_applied",False))
                else:
                    stars=body["stars"];diagnostics={"frames":1,"compact_candidates":len(stars)}
            except Exception:
                if self.active and key==self.key:
                    self.status={"state":"star extraction failed"};self.next_attempt=time.monotonic()+90;self.solve_reference=None
                self.pending.task_done();continue
            del frames
            if not self.active or self.key!=key:
                self.pending.task_done();continue
            bracket=body.pop("local_bracket",False)
            if len(stars)<12:
                self.status={"state":"not enough persistent star candidates",**diagnostics};self.solve_reference=None
                if bracket and self.fast_remaining:
                    self.fast_remaining-=1
                    self.next_attempt=self.burst_due=time.monotonic()+2
                else:
                    self.fast_remaining=2
                    self.next_attempt=time.monotonic()+90
                self.pending.task_done();continue
            self.fast_remaining=2
            body["stars"]=stars
            self.status={"state":"submitting compact star candidates",**diagnostics}
            reply=send("calibrations",token,body)
            ident=reply.get("id")
            if not ident and reply.get("error") in ("calibration_rate_limit","calibration_queue_full"):
                try:delay=max(120,min(900,int(reply.get("retry_after_seconds",300))))
                except (TypeError,ValueError):delay=300
                if self.active and key==self.key:
                    self.status={"state":"calibration retry scheduled","detail":reply.get("error"),**diagnostics}
                    self.next_attempt=time.monotonic()+delay
                    self.solve_reference=None
                self.pending.task_done();continue
            if ident:
                for _ in range(18):
                    if not self.active or self.key!=key:break
                    time.sleep(4)
                    reply=send("calibrations/"+str(int(ident)),token,None)
                    if reply.get("state") in ("solved","failed") or reply.get("error"):break
            if self.active and key==self.key:
                self.solve_reference=None
                r=reply.get("result")
                if reply.get("state")=="solved" and reply.get("camera_key")==key and isinstance(r,dict):
                    self.solution=dict(r,id=int(ident),camera_key=key);self.reference=reference
                    self.status={"state":"star-calibrated","solution":self.solution,**diagnostics}
                else:
                    if not self.event_solution(datetime.now(timezone.utc).isoformat()):
                        self.solution=None
                    self.status={"state":"calibration not solved","detail":reply.get("error") or reply.get("state") or "no response",**diagnostics}
                    self.next_attempt=time.monotonic()+330
            self.pending.task_done()
    def event_solution(self,first):
        s=self.solution
        if not s:return None
        try:
            age=abs((datetime.fromisoformat(first)-datetime.fromisoformat(s["captured_at"])).total_seconds())
            if age>900 or s["camera_key"]!=self.key:return None
            return dict(s)
        except (ValueError,KeyError,TypeError):return None
    def snapshot(self):
        result=dict(self.status)
        if self.last_burst:result["burst"]=self.last_burst
        if result.get("state")=="star-calibrated":
            if not self.event_solution(datetime.now(timezone.utc).isoformat()):return {"state":"calibration expired; waiting for new stars"}
        return result

