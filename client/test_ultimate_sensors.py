import unittest,tempfile,time,json
from pathlib import Path
from common import bridge_values,read_bridge,selections,UltimateMonitor
class UltimateTests(unittest.TestCase):
 def test_disabled(self):
    self.assertEqual(selections({}),{})
    self.assertEqual(selections({"ultimate_modules":{"uv":1,"bad":True}}),{})
 def test_bridge(self):
    self.assertEqual(bridge_values("weather",{"utc_unix":100,"values":{"wind_m_s":5}},now=100)["values"],{"wind_m_s":5})
 def test_reject_bad(self):
    for payload in ({"utc_unix":-50,"values":{"wind_m_s":5}},{"utc_unix":100,"values":{"wind_m_s":-1}},{"utc_unix":100,"values":{"wind_m_s":float("nan")}},{"utc_unix":100,"values":{"unknown":2}},{"utc_unix":100,"values":{"wind_m_s":True}}):
        with self.assertRaises(ValueError):bridge_values("weather",payload,now=100)
 def test_bridge_file(self):
    with tempfile.TemporaryDirectory() as directory:
        root=Path(directory);d=root/"sensor-bridge";d.mkdir()
        (d/"radiation.json").write_text(json.dumps({"utc_unix":time.time(),"values":{"counts_per_minute":18}}))
        self.assertEqual(read_bridge("radiation",root)["values"]["counts_per_minute"],18)
 def test_worker_no_hardware_when_off(self):
    calls=[]
    with tempfile.TemporaryDirectory() as directory:
        path=Path(directory)/"out.json";m=UltimateMonitor(conf=lambda:{"enabled":True},opener=lambda k:calls.append(k),path=path)
        m.start();time.sleep(.03);m.close()
        self.assertEqual(calls,[]);self.assertFalse(path.exists())
 def test_worker_mock_native(self):
    closed=[]
    with tempfile.TemporaryDirectory() as directory:
        path=Path(directory)/"out.json"
        m=UltimateMonitor(conf=lambda:{"enabled":True,"ultimate_modules":{"uv":True}},opener=lambda k:(lambda:{"uv_raw_counts":1},lambda:closed.append(k)),path=path)
        m.start()
        for _ in range(50):
            if path.exists():break
            time.sleep(.02)
        try:self.assertEqual(json.loads(path.read_text())["samples"]["uv"]["values"]["uv_raw_counts"],1)
        finally:m.close()
        self.assertEqual(closed,["uv"]);self.assertFalse(path.exists())
if __name__=="__main__":unittest.main()
