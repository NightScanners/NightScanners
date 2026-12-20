import numpy as np, cv2
from auto_camera import lunar_glare_meter
a=np.full((120,160),12,np.uint8)
cv2.circle(a,(32,40),5,255,-1)
cv2.circle(a,(32,40),9,160,2)
m,p,s,k=lunar_glare_meter(a)
assert k is not None and k[40,32] and not k[100,100]
assert m<15 and p==12 and s==0,(m,p,s)
b=np.full_like(a,170);assert lunar_glare_meter(b)[3] is None
c=np.full_like(a,12);c[40,32]=255;assert lunar_glare_meter(c)[3] is None
d=np.full_like(a,2);d[:,0:50]=255;assert lunar_glare_meter(d)[3] is None
assert a[40,32]==255
print("PI_MOON_GLARE_METER_TEST_PASS")
