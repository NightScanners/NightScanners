import time, math, hashlib, secrets, threading, collections, queue
from datetime import datetime, timezone
import cv2
import numpy as np
from common import config,send,ROOT,atomic_json
def extract_stars(frames):
    # Persistent compact sources in a short median stack. Reject clouds,
    # hot single pixels, large objects and saturated patches.
    gray=np.median(np.stack([cv2.cvtColor(f,cv2.COLOR_BGR2GRAY) for f in frames]),axis=0).astype("uint8")
    small=cv2.GaussianBlur(gray,(3,3),.7).astype("float32")
    broad=cv2.GaussianBlur(small,(0,0),5)
    high=small-broad
    noise=max(.8,float(np.median(np.abs(high-np.median(high))))*1.4826)
    mask=np.uint8(high>max(3.,5*noise))*255
    n,labels,stats,centroids=cv2.connectedComponentsWithStats(mask,8)
    stars=[]
    h,w=gray.shape
    for i in range(1,n):
        x,y,ww,hh,a=stats[i]
        if not 2<=a<=90 or max(ww,hh)>12 or min(ww,hh)<1 or max(ww,hh)>3*min(ww,hh) or x<4 or y<4 or x+ww>=w-4 or y+hh>=h-4:continue
        area=high[y:y+hh,x:x+ww]
        weights=np.maximum(area,0)*(labels[y:y+hh,x:x+ww]==i)
        f=float(weights.sum())
        if f<=0:continue
        gy,gx=np.indices(weights.shape)
        px=float((gx*weights).sum()/f+x+1);py=float((gy*weights).sum()/f+y+1)
        stars.append([round(px,3),round(py,3),round(f,2)])
    return sorted(stars,key=lambda v:-v[2])[:120]
class Calibration:
    def __init__(self):
        self.key=secrets.token_hex(16);self.frames=[];self.last_frame=0.;self.next_attempt=0.
        self.pending=queue.Queue(maxsize=1);self.solution=None;self.active=True
        self.status={"state":"waiting for stars"};self.dim=None
        self.worker=threading.Thread(target=self._work,daemon=True);self.worker.start()
    def close(self):
        self.active=False;self.solution=None
    def invalidate(self,reason):
        self.solution=None;self.key=secrets.token_hex(16);self.frames=[];self.next_attempt=time.monotonic()+10
        self.status={"state":reason}
    def sample(self,raw,c,clock_ok):
        if not(c["share"] and c["token"] and c.get("auto_calibrate",True)):
            self.solution=None;self.status={"state":"automatic calibration off"};return
        t=time.monotonic()
        if t<self.next_attempt or t-self.last_frame<1.5:return
        if not clock_ok():
            self.status={"state":"waiting for synchronized UTC clock"};self.next_attempt=t+60;return
        h,w=raw.shape[:2]
        width=min(w,640);height=round(h*width/w)
        if height<180 or width<240:
            self.status={"state":"camera resolution too low"};self.next_attempt=t+60;return
        frame=cv2.resize(raw,(width,height),interpolation=cv2.INTER_AREA)
        if self.dim!=(width,height):
            self.frames=[];self.solution=None;self.dim=(width,height);self.key=secrets.token_hex(16)
        self.last_frame=t
        self.frames.append(frame)
        if len(self.frames)<3:return
        stars=extract_stars(self.frames);self.frames=[]
        if len(stars)<12:
            self.status={"state":"not enough visible stars","candidate_stars":len(stars)}
            self.next_attempt=t+90;return
        if self.pending.full():
            self.next_attempt=t+60;return
        self.next_attempt=t+480
        self.pending.put_nowait((self.key,c["token"],{"width":width,"height":height,"camera_key":self.key,"captured_at":datetime.now(timezone.utc).isoformat(),"stars":stars}))
        self.status={"state":"star positions submitted for solving","candidate_stars":len(stars)}
    def _work(self):
        while self.active:
            try:key,token,body=self.pending.get(timeout=2)
            except queue.Empty:continue
            reply=send("calibrations",token,body)
            ident=reply.get("id")
            if ident:
                for _ in range(18):
                    if not self.active or self.key!=key:break
                    time.sleep(4)
                    reply=send("calibrations/"+str(int(ident)),token,None)
                    if reply.get("state") in ("solved","failed") or reply.get("error"):break
            if self.active and key==self.key:
                r=reply.get("result")
                if reply.get("state")=="solved" and reply.get("camera_key")==key and isinstance(r,dict):
                    self.solution=dict(r,id=int(ident),camera_key=key)
                    self.status={"state":"star-calibrated","solution":self.solution}
                else:
                    self.solution=None;self.status={"state":"calibration not solved","detail":reply.get("error") or reply.get("state") or "no response"}
                    self.next_attempt=min(self.next_attempt,time.monotonic()+330)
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
        if result.get("state")=="star-calibrated":
            if not self.event_solution(datetime.now(timezone.utc).isoformat()):return {"state":"calibration expired; waiting for new stars"}
        return result

