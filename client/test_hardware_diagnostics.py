from auto_camera import advertised_rates,usb_link_speed
import tempfile,pathlib
r="""[0]: 'MJPG' (Motion-JPEG)
    Size: Discrete 640x480
        Interval: Discrete 0.033s (30.000 fps)
        Interval: Discrete 0.100s (10.000 fps)
    Size: Discrete 1920x1080
        Interval: Discrete 0.050s (20.000 fps)
[1]: 'YUYV' (YUYV 4:2:2)
    Size: Discrete 640x480
        Interval: Discrete 0.200s (5.000 fps)
        Interval: Discrete 0.100s (10.000 fps)
    Size: Discrete 320x240
        Interval: Discrete 0.033s (30.000 fps)
[2]: 'OTHER'
    Size: Discrete 640x480
        Interval: Discrete 0.033s (30.000 fps)"""
assert advertised_rates(r,640,480)=={'MJPG':30.,'YUYV':10.}
assert advertised_rates(r,1920,1080)=={'MJPG':20.}
assert advertised_rates(r,800,600)=={}
with tempfile.TemporaryDirectory() as t:
    root=pathlib.Path(t);(root/'class/video4linux/video0').mkdir(parents=True)
    u=root/'devices/usb1/1-1';v=u/'1-1:1.0';v.mkdir(parents=True)
    (u/'speed').write_text('480\n');(root/'class/video4linux/video0/device').symlink_to(v)
    assert usb_link_speed('/dev/video0',root)==480.
    assert usb_link_speed('/dev/video55',root) is None
print('HARDWARE_DIAGNOSTIC_TEST_PASS')
