import datetime as dt
import queue
import time
import unittest
from unittest.mock import patch
import cv2
import numpy as np
import nightscanners as n

class ClientTests(unittest.TestCase):
    def test_screening(self):
        for kind in ('moving','stationary','flash','wide','blank'):
            with self.subTest(kind=kind):
                s=n.Screen();out=[];start=n.utcnow()
                for i in range(120):
                    f=np.full((240,320,3),90 if kind=='flash' and 40<=i<60 else 12,np.uint8)
                    if kind=='moving' and 40<=i<60:cv2.circle(f,(45+3*(i-40),100),2,(180,)*3,-1)
                    if kind=='stationary' and i>=40:cv2.circle(f,(90,100),2,(180,)*3,-1)
                    if kind=='wide' and 40<=i<60:cv2.rectangle(f,(30+2*(i-40),50),(170+2*(i-40),140),(160,)*3,-1)
                    r=s.step(f,i*.15,start+dt.timedelta(seconds=i*.15))
                    if r:out.append(r)
                self.assertEqual(len(out),1 if kind=='moving' else 0)
                if out:self.assertEqual(out[0]['image_metrics']['screening'],'compact_moving_source')
    def test_reporting_contract(self):
        s=n.Session(0,{'name':'Test','country':'US','latitude':None,'longitude':None},True,{'token':'ns_'+'A'*48,'claim':'nsc_'+'B'*32},queue.Queue())
        calls=[]
        class Fake:
            def clock_ok(self):return True
            def request(self,path,token,data):
                calls.append((path,token,data))
                if path=='device/motion':s.stop.set()
                return {'ok':True,'station_id':42},{}
        s.ready.set();s.events.put({'event_id':'test_1234','observed_at':n.utcnow().isoformat(),'duration_seconds':1})
        with patch.object(n,'API',Fake):s.reporter()
        self.assertEqual([c[0] for c in calls],['device/enroll','device/telemetry','device/motion'])
        self.assertTrue(calls[0][2]['consent']);self.assertFalse(calls[0][2]['public_map'])
        self.assertFalse(any('image' in c[2] for c in calls))
    def test_stopped_session_never_calls_api(self):
        s=n.Session(0,{},True,{'token':'ns_'+'A'*48},queue.Queue());s.stop.set()
        with patch.object(n,'API') as api:s.reporter();api.return_value.request.assert_not_called()

if __name__=='__main__':unittest.main(verbosity=2)
