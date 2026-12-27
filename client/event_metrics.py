"""Local sky-event measurements. Never identify a person, vehicle owner or unknown object."""
import math
import numpy as np
def summarize(samples):
    if len(samples)<3:return {"kind":"insufficient_track","sample_count":len(samples)}
    a=np.asarray(samples,dtype=float)
    dt=np.diff(a[:,0]);xy=a[:,1:3];d=np.linalg.norm(np.diff(xy,axis=0),axis=1)
    move=float(np.linalg.norm(xy[-1]-xy[0]));length=float(d.sum())
    good=(dt>0)&(dt<2)
    speed=d[good]/dt[good] if good.any() else np.array([])
    return {"kind":"compact_moving_source" if length>3 and move/max(length,.01)>.65 else "variable_or_inconsistent_motion",
            "sample_count":len(samples),"displacement_px":round(move,2),"path_length_px":round(length,2),
            "linearity":round(move/max(length,.01),3),"median_px_per_second":round(float(np.median(speed)),2) if speed.size else None,
            "timing":"host monotonic frame-receipt estimates, not hardware timestamps"}


def screen_recording(frames,metrics):
    """Analyze new local event clips with bounded frame sampling, no identity inference."""
    import cv2
    if not frames:return {"screening":"insufficient_frames","analyzed_frames":0}
    stride=max(1,len(frames)//24)
    a=[cv2.cvtColor(cv2.resize(f,(160,120),interpolation=cv2.INTER_AREA),cv2.COLOR_BGR2GRAY).astype(np.float32) for f in frames[::stride][:24]]
    if len(a)<3:return {"screening":"insufficient_frames","analyzed_frames":len(a)}
    changes=0
    for prev,cur in zip(a,a[1:]):
        d=cur-prev
        med=float(np.median(d))
        noise=max(1.,float(np.median(np.abs(d-med)))*1.4826)
        if abs(med)>9 or float((np.abs(d)>max(8.,4*noise)).mean())>.12:changes+=1
    ratio=changes/max(1,len(a)-1)
    if ratio>.3:kind="global_scene_change"
    elif metrics.get("sample_count",0)<3:kind="no_consistent_track"
    elif metrics.get("linearity",0)>=.65 and metrics.get("displacement_px",0)>=3:kind="compact_moving_source"
    else:kind="variable_motion"
    return {"screening":kind,"analyzed_frames":len(a),"global_change_fraction":round(ratio,3)}

def short_probe(gray,previous,background,threshold):
    """One-frame bright streak or flash onset; never an object identification."""
    import cv2
    if previous is None or background is None or gray.shape!=previous.shape or gray.shape!=background.shape:
        return None
    if gray.ndim!=2 or gray.shape!=(240,320):return None
    # A flash needs delta >=18 and a streak needs delta-median >=18
    # with median >=-8. No accepted event is possible if max delta <10.
    if gray.dtype==np.uint8 and previous.dtype==np.uint8:
        if cv2.minMaxLoc(cv2.subtract(gray,previous))[1]<10:return None
        if cv2.countNonZero(cv2.compare(previous,100,cv2.CMP_GT))>previous.size//2:return None
    if float(np.median(previous))>100:return None
    a=gray.astype(np.float32);p=previous.astype(np.float32)
    base=p-background
    if abs(float(np.median(base)))>8 or float((np.abs(base)>15).mean())>.12:return None
    d=a-p;med=float(np.median(d));noise=max(1.,1.4826*float(np.median(np.abs(d-med))))
    if med>=24 and float((d>=18).mean())>=.65:
        return {"hint":"flash_onset","peak_delta":round(float(np.max(d)),1),"brightness_change":round(med,1)}
    if abs(med)>8 or noise>8:return None
    gate=max(18.,.8*float(threshold),6*noise)
    if float((np.abs(d-med)>=gate).mean())>.04:return None
    mask=((d-med)>=gate)&((a-background)>=gate)
    n,labels,stats,centers=cv2.connectedComponentsWithStats(mask.astype(np.uint8),8)
    if n>100:return None
    hits=[]
    for i in range(1,n):
        x,y,w,h,area=map(int,stats[i])
        if not 8<=area<=420 or max(w,h)<10 or max(w,h)>130 or x<2 or y<2 or x+w>318 or y+h>238:continue
        yy,xx=np.where(labels[y:y+h,x:x+w]==i)
        xy=np.column_stack((xx,yy)).astype(np.float32)
        eigen=np.linalg.eigvalsh(np.cov(xy.T))
        lo,hi=map(float,eigen)
        length=4*math.sqrt(max(0.,hi))
        width=4*math.sqrt(max(.16,lo))
        ratio=length/max(1.,width)
        if not 12<=length<=150 or ratio<4.0 or width>8.0:continue
        patch=d[y:y+h,x:x+w]
        strength=float(patch[labels[y:y+h,x:x+w]==i].sum())
        if strength<350:continue
        hits.append((strength,{"hint":"brief_streak_candidate","streak_length_px":round(length,2),
            "streak_elongation":round(min(100.,ratio),2),"peak_delta":round(float(patch.max()),1),
            "center":[round(float(centers[i][0]),2),round(float(centers[i][1]),2)]}))
    hits.sort(key=lambda q:-q[0])
    if not hits or len(hits)>1 and hits[1][0]>=.7*hits[0][0]:return None
    return hits[0][1]

def flash_returned(gray,reference):
    if reference is None or gray.shape!=reference.shape:return False
    d=gray.astype(np.float32)-reference.astype(np.float32)
    return abs(float(np.median(d)))<=8 and float((np.abs(d)>15).mean())<=.10
