import cv2
import numpy as np

STACK_COUNT=20
STACK_INTERVAL=.65

def gray_frame(frame):
    return cv2.cvtColor(frame,cv2.COLOR_BGR2GRAY) if frame.ndim==3 else frame

def unsuitable_star_frame(gray,profile=None):
    profile=profile or {}
    if profile.get("mode")=="day":
        sun=profile.get("sun_elevation")
        if isinstance(sun,(int,float)) and sun>=-3:
            return "daylight; waiting for darker sky"
    if float(np.median(gray))>145 or float((gray>=250).mean())>.15:
        return "bright or saturated scene; waiting for clear dark sky"
    return None

def coarse_scene(gray):
    return cv2.resize(gray,(64,48),interpolation=cv2.INTER_AREA).astype(np.float32)

def scene_changed(reference,current):
    diff=current-reference
    offset=float(np.median(diff))
    return abs(offset)>8.0 or float(np.percentile(np.abs(diff-offset),90))>5.0

def clipped_mean(frames):
    # Float32 stack retains fractional levels otherwise lost in the 8-bit camera.
    a=np.stack(frames)
    if len(a)>=4:
        return (np.sum(a,axis=0,dtype=np.float32)-np.min(a,axis=0)-np.max(a,axis=0))/(len(a)-2)
    return np.mean(a,axis=0,dtype=np.float32)

def bandpass(gray):
    return cv2.GaussianBlur(gray,(0,0),.85)-cv2.GaussianBlur(gray,(0,0),3.8)

def robust_noise(high):
    return max(.10,float(np.median(np.abs(high-np.median(high))))*1.4826)

def extract_stars(frames,diagnostics=False):
    if len(frames)<6:return ([],{"reason":"too few frames"}) if diagnostics else []
    gray=[gray_frame(f) for f in frames]
    half=len(gray)//2
    a=clipped_mean(gray[:half]);b=clipped_mean(gray[half:])
    stacked=(a+b)*.5
    ha,hb=bandpass(a),bandpass(b)
    high=(ha+hb)*.5
    noise=robust_noise(high)
    # Local high-pass noise increases near trees, clouds and high-contrast edges.
    cap=np.minimum(np.abs(high),max(.8,noise*6))
    local=np.maximum(noise,cv2.GaussianBlur(cap,(0,0),8)*1.253)
    threshold=np.maximum(.45,4.5*local)
    peaks=(high>=threshold)&(high>=cv2.dilate(high,np.ones((5,5),np.uint8)))
    # The point must exist independently in both halves of the stack.
    peaks &= (ha>np.maximum(.25,2.3*robust_noise(ha))) & (hb>np.maximum(.25,2.3*robust_noise(hb)))
    peaks[:7,:]=False;peaks[-7:,:]=False;peaks[:,:7]=False;peaks[:,-7:]=False
    ys,xs=np.nonzero(peaks)
    scores=high[ys,xs]/local[ys,xs]
    order=np.argsort(scores)[::-1]
    stars=[]
    yy,xx=np.indices((9,9),dtype=np.float32)
    ring=((xx-4)**2+(yy-4)**2>=12)
    for i in order[:600]:
        y,x=int(ys[i]),int(xs[i])
        if any((x+1-p[0])**2+(y+1-p[1])**2<36 for p in stars):continue
        patch=stacked[y-4:y+5,x-4:x+5]
        bg=float(np.median(patch[ring]))
        weights=np.maximum(patch-bg,0)
        weights[((xx-4)**2+(yy-4)**2)>12]=0
        flux=float(weights.sum())
        if flux<1.8:continue
        peak=float(weights.max())
        # Reject isolated hot pixels and elongated/extended features.
        if peak/flux>.72:continue
        mx=float((weights*xx).sum()/flux);my=float((weights*yy).sum()/flux)
        if abs(mx-4)>1.5 or abs(my-4)>1.5:continue
        dx=xx-mx;dy=yy-my
        cov=np.array([[(weights*dx*dx).sum(),(weights*dx*dy).sum()],[(weights*dx*dy).sum(),(weights*dy*dy).sum()]])/flux
        small,large=np.linalg.eigvalsh(cov)
        if small<.11 or large>4.0 or large/max(.11,small)>3.7:continue
        stars.append([round(x-4+mx+1,3),round(y-4+my+1,3),round(flux,3)])
        if len(stars)>=120:break
    stars.sort(key=lambda s:-s[2])
    stats={"frames":len(gray),"mean":round(float(stacked.mean()),3),"noise":round(noise,3),"persistent_peaks":int(len(order)),"compact_candidates":len(stars)}
    return (stars,stats) if diagnostics else stars


def single_sources(gray):
    """Measure positive compact features in one frame, in solver pixel coordinates."""
    smooth = cv2.GaussianBlur(gray, (3, 3), 0)
    residual = cv2.subtract(smooth, cv2.medianBlur(smooth, 9))
    threshold = max(3, int(np.percentile(residual, 98.5)))
    count, labels, bounds, centers = cv2.connectedComponentsWithStats((residual >= threshold).astype(np.uint8))
    flux = np.bincount(labels.ravel(), weights=residual.ravel(), minlength=count)
    height,width = gray.shape
    points = []
    for i in np.argsort(flux[1:])[::-1][:600]+1:
        x,y,w,h,area = bounds[i]
        if 3 <= area <= 80 and max(w,h)<=2.5*min(w,h) and x>1 and y>1 and x+w<width-1 and y+h<height-1:
            cx,cy = centers[i]
            points.append([float(cx+1),float(cy+1),float(flux[i])])
            if len(points)==120:break
    return points
