NIGHTSCANNERS 0.6.1-alpha — Raspberry Pi 3B+
================================================
This image is a developer hardware-test release built on Raspberry Pi OS Lite.
It contains no default password, shared device token, or private server key.

1. Flash the .img with Raspberry Pi Imager: Pi 3B+, Use custom, 16 GB+ card.
   WARNING: Flashing erases the selected microSD card. Verify SHA-256 before writing.
2. Attach an HDMI monitor, USB keyboard, USB webcam and reliable power. Ethernet is optional.
   If Imager offered personalization, use that account. Otherwise the first boot
   opens a visible account creation prompt on the main console (tty1).
   Choose your username and password. Then choose Wi-Fi setup, enter your actual\n   two-letter country code, select your network, and enter its password in\n   NetworkManager. Once connected, leave the menu and optionally enable SSH.\n   No default password is supplied. Imager-customized or headless accounts\n   can configure Wi-Fi later using nightscanners-wifi.
3. Follow the station setup prompts or log in and run:
        nightscanners-setup
   To change Wi-Fi or retry a connection, run nightscanners-wifi.\n   The saved NetworkManager Wi-Fi profile reconnects after reboot. For hidden\n   networks use sudo nmtui and Edit a connection. A Wi-Fi password is not\n   transmitted to NightScanners.
   Point the webcam at sky only, about 60 degrees above the horizon, and enable
   local scanning. Opt in to reporting if desired; provide station name, country,
   and optional private latitude/longitude for automatic star calibration.
4. Once online and the clock is synchronized, the image connects directly to
   Trader's NightScanners device endpoint using a dedicated built-in public
   trust certificate. No public website account is required to start reporting.
   Device credentials are generated independently on the Pi. Private images and event clips can optionally be uploaded after you claim
   the station and explicitly enable sky-only sharing. They are off by default. Motion candidates are reported as raw metadata;
   angular reports are submitted only with a fresh star solution or explicit
   operator-confirmed manual calibration. Unclaimed devices can report and are
   counted on the website, but their precise locations and individual reports
   are private; observations require review before publication.
5. Check status:
        nightscanners-status
   View public aggregate network counts at https://nightscanners.com/network. Save the private claim code; sign in and claim the station at /station/claim.
6. For local browser setup, if SSH is enabled:
        ssh -L 8765:127.0.0.1:8765 YOUR_USER@YOUR_PI_IP
   Then open http://127.0.0.1:8765 on your computer. The local page is deliberately
   loopback-only. Check camera preview and adjust sensitivity if necessary.

First boot requires internet for the camera dependencies (OpenCV, NumPy,
v4l-utils) and for clock synchronization. Device status can report independently
of the scanner dependencies. For troubleshooting:
    systemctl status nightscanners-web nightscanners-link nightscanners-scanner
    sudo journalctl -u nightscanners-bootstrap -n 80 --no-pager
    sudo journalctl -u nightscanners-scanner -n 80 --no-pager
    sudo journalctl -u nightscanners-link -n 80 --no-pager
    ls -l /dev/video*
    timedatectl status

For headless installations, standard Raspberry Pi OS userconf.txt (an encrypted
password hash) and an ssh marker on bootfs remain supported. A monitor and
keyboard are recommended for this alpha. The new image has not yet been booted
on a physical Pi in our tests. Motion detection is not automatic UFO identification.


PRIVATE MEDIA: Sign in on https://nightscanners.com, use the claim code from
nightscanners-status to claim the Pi, then run nightscanners-media after aiming
the camera at clear sky. The private camera page refreshes every 30 seconds.
It is not continuous video streaming. Download MJPEG AVI motion clips.
Only new consented events are queued; the server limits clip size to 8 MiB,
64 MiB per station, and 7 days retention. The latest JPEG expires after 24 hours.
Before moving the camera run nightscanners-media off. To reenable after moving,
run nightscanners-media and confirm the new sky-only view. Update coordinates via
nightscanners-setup if the location changes.

VERSION 0.6: adaptive day/twilight/night exposure, 12-frame star extraction,
local motion metrics, event screening and camera health reporting.
Use nightscanners-camera status, auto, manual, focus NUMBER or focus clear.
Focus values require operator verification. Automatic controls depend on camera support.
Private sky context: sign in and open Sky intelligence. Candidate orbital
matches require a reliable star calibration and timestamped sky samples.
Aircraft matching requires an authorized provider; no live aircraft feed is enabled.
Signed client updates: automatic by default on this image. The installed updater
checks for a digitally signed NightScanners release after boot and approximately
every six hours. Station identity, settings and recordings are preserved. Failed
updates roll back; the updater never runs unsigned installation scripts.
To turn automatic updates off, run sudo nightscanners-update disable.
