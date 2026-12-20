import numpy as np
from star_extract import extract_stars
rng=np.random.default_rng(20261220)
h,w=320,480;yy,xx=np.indices((h,w))
points=[(40+i*75,40+j*70) for j in range(4) for i in range(6)]
field=np.full((h,w),1.1)
for x,y in points:field+=.68*np.exp(-((xx-x)**2+(yy-y)**2)/(2*1.35**2))
frames=[np.clip(np.rint(field+rng.normal(0,.95,field.shape)),0,255).astype(np.uint8) for _ in range(72)]
blank=[np.clip(np.rint(1.1+rng.normal(0,.95,field.shape)),0,255).astype(np.uint8) for _ in range(72)]
def score(stars):
 return sum(any((s[0]-x-1)**2+(s[1]-y-1)**2<9 for s in stars) for x,y in points),len(stars)
short=score(extract_stars(frames[:36]));deep=score(extract_stars(frames,faint=True));noise=len(extract_stars(blank,faint=True))
print('36 standard',short,'72 faint',deep,'blank candidates',noise)
assert deep[0]>=18 and deep[0]>short[0] and deep[1]-deep[0]<=8 and noise<=5
print('PI_FAINT_STACK_PASS')
