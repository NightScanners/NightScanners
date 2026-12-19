import unittest, tempfile, threading, time
from pathlib import Path
from common import finite,vibration_proxy,SensorMonitor,particulate_values
class Tests(unittest.TestCase):
    def test_stationary(self):self.assertAlmostEqual(vibration_proxy([0,0,9.80665]),0)
    def test_shaking(self):self.assertAlmostEqual(vibration_proxy([0,0,11.80665]),2)
    def test_finite(self):
        self.assertEqual(finite([1.234567,2]),[1.2346,2.0])
        with self.assertRaises(ValueError):finite(float("nan"))
    def test_default_off_does_not_open_hardware(self):
        calls=[]
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/"sensor.json"
            monitor=SensorMonitor(conf=lambda:{"enabled":True},opener=lambda *args:calls.append(args),path=path)
            monitor.start();time.sleep(.05);monitor.close()
            self.assertEqual(calls,[]);self.assertFalse(path.exists())
    def test_enabled_missing_board_is_nonfatal(self):
        def missing(*args):raise ImportError("no board")
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/"sensor.json"
            monitor=SensorMonitor(conf=lambda:{"enabled":True,"sensors_enabled":True},opener=missing,path=path)
            monitor.start()
            for _ in range(50):
                if path.exists():break
                time.sleep(.02)
            try:self.assertIn("ImportError",path.read_text())
            finally:monitor.close()
            self.assertFalse(path.exists())
    def test_ambient_particulate_values(self):
        self.assertEqual(particulate_values({"pm10 env":3,"pm25 env":9,"pm100 env":15,"pm25 standard":777}),
                         {"pm1_ug_m3":3.0,"pm25_ug_m3":9.0,"pm10_ug_m3":15.0})
        with self.assertRaises(ValueError):
            particulate_values({"pm10 env":0,"pm25 env":-1,"pm100 env":3})
        with self.assertRaises(KeyError):
            particulate_values({"pm25 standard":5})
    def test_air_only_does_not_enable_hat(self):
        modes=[]
        def opener(*args):
            modes.append(args)
            raise ImportError("simulated missing board")
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/"sensor.json"
            monitor=SensorMonitor(conf=lambda:{"enabled":True,"air_quality_enabled":True},opener=opener,path=path)
            monitor.start()
            for _ in range(50):
                if path.exists():break
                time.sleep(.02)
            try:self.assertEqual(modes,[(False,True)])
            finally:monitor.close()
if __name__=="__main__":unittest.main()
