import cv2,numpy as np
from star_extract import extract_stars
rng=np.random.default_rng(37)
h,w=400,600
scene=np.full((h,w),9.,np.float32)
points=[(x,y) for y in range(35,370,30) for x in range(25,270,30)]
clutter=[(x,y) for y in range(15,390,15) for x in range(330,590,15)]
for x,y in points:scene[y,x]+=40
for x,y in clutter:scene[y,x]+=170
scene=cv2.GaussianBlur(scene,(0,0),.9)
frames=[np.clip(scene+rng.normal(0,.45,scene.shape),0,255).astype(np.uint8) for _ in range(12)]
mask=np.zeros((h,w),bool);mask[:,:300]=True
raw,_=extract_stars(frames,True)
filtered,diag=extract_stars(frames,True,mask)
def hits(stars):
    return sum(any((x+1-s[0])**2+(y+1-s[1])**2<9 for s in stars) for x,y in points)
print("raw",len(raw),"sky hits",hits(raw),"filtered",len(filtered),"sky hits",hits(filtered),diag)
assert diag["sky_mask_applied"] and hits(filtered)>=.9*len(points)
assert hits(filtered)>hits(raw)
assert all(s[0]<300 for s in filtered)
invalid,stats=extract_stars(frames,True,np.zeros((h,w),bool))
assert not stats["sky_mask_applied"] and invalid==raw
print("PI_PRECAP_SKY_MASK_SYNTHETIC_PASS")
