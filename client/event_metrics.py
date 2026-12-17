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
