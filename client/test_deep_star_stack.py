import numpy as np
from star_extract import extract_stars
from calibration_client import burst_target,new_frame
p=dict(mode='night',mean=1.18,p95=3,saturated_fraction=0)
assert burst_target(p,640,480)==72
assert burst_target(dict(p,mean=3),640,480)==72
assert burst_target(p,1280,960)<=38
assert burst_target(dict(p,mean=50),640,480)==72
assert burst_target(dict(p,mean=41.52,p95=76),640,480)==72
assert burst_target(dict(p,mean=140),640,480)==12
assert burst_target(dict(p,mode="day"),640,480)==12
assert burst_target(dict(p,saturated_fraction=.1),640,480)==12
seen=set();a=np.zeros((20,20),np.uint8)
assert new_frame(a,seen) and not new_frame(a.copy(),seen)
a[3,4]=1;assert new_frame(a,seen)
rng=np.random.default_rng(20261219)
h,w=480,640;yy,xx=np.indices((h,w))
stars=[(50+i*104,40+j*98) for j in range(4) for i in range(6)]
field=np.full((h,w),2.,dtype=float)
for x,y in stars:field+=np.exp(-((xx-x)**2+(yy-y)**2)/(2*1.3**2))
frames=[np.clip(np.rint(field+rng.normal(0,1.4,field.shape)),0,255).astype('uint8') for _ in range(36)]
def test(n):
 got=extract_stars(frames[:n])
 return sum(any((gx-x-1)**2+(gy-y-1)**2<9 for gx,gy,_ in got) for x,y in stars),len(got)
short,deep=test(12),test(36)
assert deep[0]>=22 and deep[0]>short[0] and deep[1]<=30,(short,deep)
print('PI_DEEP_STACK_PASS',short,deep)
