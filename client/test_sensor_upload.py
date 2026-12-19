import unittest,time
from common import collect,allowed
class TestReport(unittest.TestCase):
 def test_selection(self):
  n=time.time();c={"sensors_enabled":True,"air_quality_enabled":False,"ultimate_modules":{"weather":True}}
  v=collect(c,{"utc_unix":n,"values":{"magnetic_ut":[3,4,0],"pm25_ug_m3":50},"vibration_proxy_peak_m_s2":1},{"utc_unix":n,"samples":{"weather":{"utc_unix":n,"values":{"direction_deg":180,"wind_m_s":1}},"battery":{"utc_unix":n,"values":{"battery_v":12}}}},n)
  self.assertEqual(v["magnetic_ut"],5);self.assertEqual(v["wind_direction_deg"],180)
  self.assertNotIn("battery_v",v);self.assertNotIn("pm25_ug_m3",v)
 def test_stale(self):
  self.assertEqual(collect({"sensors_enabled":True},{"utc_unix":1,"values":{"temperature_c":1}},{},10**9),{})
 def test_off(self):
  self.assertFalse(allowed({"enabled":True,"token":"x"}))
  self.assertTrue(allowed({"enabled":True,"token":"x","sensor_upload":True}))
