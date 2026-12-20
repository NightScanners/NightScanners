from auto_camera import night_dark_exposure
ctl={"value":2113,"min":1,"max":5000,"step":1}
assert night_dark_exposure(ctl,1.98,5,0)==5000
assert night_dark_exposure(ctl,2,4,.02) is None
assert night_dark_exposure(ctl,7,20,0) is None
assert night_dark_exposure(ctl,120,255,.4) is None
assert night_dark_exposure({"min":1,"max":333,"step":1,"value":100},2,5,0)==333
print("PI_DARK_SKY_EXPOSURE_TEST_PASS")
