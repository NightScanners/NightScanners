import numpy as np,cv2
from star_extract import extract_stars
rng=np.random.default_rng(620)
h,w=320,480;yy,xx=np.indices((h,w))
points=[(40+i*75,40+j*70) for j in range(4) for i in range(6)]
field=np.full((h,w),1.1)
for x,y in points: field+=.85*np.exp(-((xx-x)**2+(yy-y)**2)/(2*1.35**2))
frames=[]
for i in range(72):
 # Observed ~2.4 px/min at 640 px width: allow up to two-pixel drift over stack.
 shift=2*(i/71-.5)
 moved=cv2.warpAffine(field,np.float32([[1,0,shift],[0,1,.7*shift]]),(w,h),borderMode=cv2.BORDER_REFLECT)
 frames.append(np.clip(np.rint(moved+rng.normal(0,.95,field.shape)),0,255).astype(np.uint8))
s=extract_stars(frames,faint=True)
hits=sum(any((p[0]-x-1)**2+(p[1]-y-1)**2<9 for p in s) for x,y in points)
print('moving dim sources recovered',hits,'of',len(points),'total',len(s))
assert hits>=20 and len(s)-hits<=8
print('PI_FAINT_DRIFT_PASS')
