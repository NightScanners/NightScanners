import ast,collections,datetime,queue,threading,time,math,pathlib,cv2,numpy as np
cv2.setNumThreads(1)
root=pathlib.Path(__file__).resolve().parent
stop=threading.Event()
def utc():return datetime.datetime.now(datetime.timezone.utc).isoformat()
s=ast.parse((root/'scanner.py').read_text());nodes=[n for n in s.body if isinstance(n,ast.ClassDef) and n.name=='CapturePump']
assert len(nodes)==1
exec(compile(ast.Module(body=nodes,type_ignores=[]),'scanner.py','exec'))
class Fake:
    def __init__(self,delay=.02,fail=False):self.n=0;self.released=0;self.delay=delay;self.fail=fail
    def grab(self):time.sleep(self.delay);self.n+=1;return not self.fail
    def retrieve(self):return True,np.full((4,4),self.n%256,np.uint8)
    def release(self):self.released+=1
# Slow consumer intentionally overruns. Queues never grow; timestamps ordered.
c=Fake();p=CapturePump(c);p.start()
t=[]
for i in range(10):
    item=p.get();assert item is not None;t.append(item[0]);time.sleep(.085)
p.close();x=p.snapshot()
assert all(b>a for a,b in zip(t,t[1:])) and c.released==1
assert x['capture_queue_drops']>0 and p.q.qsize()<=3 and x['frames_received']>=len(t)+x['capture_queue_drops']
assert 35<x['capture_receipt_fps']<65
print('CAPTURE_QUEUE_PASS',x)
# At 10 FPS with 70ms processing, pipeline must sustain real 10 FPS rather
# than serial read + processing (about 5.9 FPS with the same fake camera).
c=Fake(.10);p=CapturePump(c);p.start()
ts=[];start=time.monotonic()
for i in range(20):
    item=p.get();assert item;ts.append(item[0]);time.sleep(.07)
elapsed=time.monotonic()-start;p.close();x=p.snapshot()
assert x['capture_queue_drops']==0 and 8.5<19/(ts[-1]-ts[0])<11 and elapsed<2.5 and c.released==1
print('CAPTURE_OVERLAP_PASS',round(19/(ts[-1]-ts[0]),2),'fps (simulated 10 FPS driver)')
# An actual failure propagates and the capture is released once.
c=Fake(.001,True);p=CapturePump(c);p.start()
try:
    deadline=time.monotonic()+4
    while time.monotonic()<deadline:p.get()
    raise AssertionError('failure not surfaced')
except RuntimeError as e:assert 'capture failed' in str(e)
finally:p.close()
assert c.released==1 and p.snapshot()['capture_read_failures']==8
print('CAPTURE_FAILURE_PASS')
