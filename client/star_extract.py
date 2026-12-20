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

def robust_noise(high,floor=.10):
    return max(floor,float(np.median(np.abs(high-np.median(high))))*1.4826)

def validated_sky_mask(mask,shape):
    if mask is None:return None
    m=np.asarray(mask)
    if m.ndim!=2 or min(m.shape)<8 or not np.isfinite(m).all():return None
    if abs((m.shape[1]/m.shape[0])/(shape[1]/shape[0])-1)>.03:return None
    m=cv2.resize((m>0).astype(np.uint8),(shape[1],shape[0]),interpolation=cv2.INTER_NEAREST)
    m=cv2.erode(m,np.ones((9,9),np.uint8))
    if not .15<=float(m.mean())<=.99:return None
    return m.astype(bool)

def small_sky(gray):
    h,w=gray.shape
    return cv2.resize(gray,(240,round(240*h/w)),interpolation=cv2.INTER_AREA).astype(np.float32)

def sky_gradient(a):
    g=np.abs(np.diff(a,axis=1,prepend=a[:,:1]))+np.abs(np.diff(a,axis=0,prepend=a[:1,:]))
    return cv2.blur(g,(5,5))

def foreground_mask(gray,day=None):
    # Work on low-resolution sustained structure, not individual star peaks.
    b=small_sky(gray)
    if day is not None and day.shape==b.shape and np.percentile(day,75)>=90:
        grad=sky_gradient(day)
        smooth=(day>=max(70.,np.percentile(day,50)-35.))&(grad<max(8.,np.percentile(grad,55)*2.5))
        clear=cv2.erode(smooth.astype(np.uint8),np.ones((5,5),np.uint8)).astype(bool)
        frac=float(clear.mean());ng=sky_gradient(b);edge=ng>=max(2.,np.percentile(ng,90))
        if .2<frac<.85 and edge.sum()>=30 and (edge&~clear).sum()/edge.sum()>=max(.65,1-frac+.12):
            return clear,"day"
    local=cv2.blur(sky_gradient(b),(9,9));bg=cv2.blur(b,(11,11))
    blocked=(local>max(3.,np.median(local)*2.2,np.percentile(local,85)*.75))|(bg>max(42.,np.median(bg)+35.))
    frac=float(blocked.mean())
    if .02<=frac<=.55:
        return ~blocked,"night"
    return None,"none"

def extract_stars(frames,diagnostics=False,sky_mask=None,faint=False):
    if len(frames)<6:return ([],{"reason":"too few frames"}) if diagnostics else []
    gray=[gray_frame(f) for f in frames]
    half=len(gray)//2
    a=clipped_mean(gray[:half]);b=clipped_mean(gray[half:])
    stacked=(a+b)*.5
    ha,hb=bandpass(a),bandpass(b)
    high=(ha+hb)*.5
    mask=validated_sky_mask(sky_mask,high.shape)
    faint=bool(faint and len(gray)>=48)
    floor=.045 if faint else .10
    noise=robust_noise(high if mask is None else high[mask],floor)
    # Local high-pass noise increases near trees, clouds and high-contrast edges.
    cap=np.minimum(np.abs(high),max(.8,noise*6))
    local=np.maximum(noise,cv2.GaussianBlur(cap,(0,0),8)*1.253)
    threshold=np.maximum(.20 if faint else .45,(5.2 if faint else 4.5)*local)
    peaks=(high>=threshold)&(high>=cv2.dilate(high,np.ones((5,5),np.uint8)))
    # The point must exist independently in both halves of the stack.
    half_floor=.13 if faint else .25
    half_snr=2.8 if faint else 2.3
    peaks &= (ha>np.maximum(half_floor,half_snr*robust_noise(ha,floor))) & (hb>np.maximum(half_floor,half_snr*robust_noise(hb,floor)))
    peaks[:7,:]=False;peaks[-7:,:]=False;peaks[:,:7]=False;peaks[:,-7:]=False
    if mask is not None:peaks &= mask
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
        if flux<(1.0 if faint else 1.8):continue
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
    stats={"frames":len(gray),"mean":round(float(stacked.mean()),3),"noise":round(noise,3),"persistent_peaks":int(len(order)),"compact_candidates":len(stars),"sky_mask_applied":mask is not None,"faint_mode":faint}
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
