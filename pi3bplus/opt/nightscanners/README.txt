NIGHTSCANNERS — Raspberry Pi 3B+ developer alpha 0.2.0
====================================================
This is a modified official Raspberry Pi OS Lite (32-bit Trixie) SD card image.
It includes the NightScanners station application and boot services.
No shared password, SSH key, station token, or personal data is installed.

1. Use Raspberry Pi Imager: device Pi 3B+, OS "Use custom", select the .img.xz.
   Use a 16 GB or larger microSD card. Flashing erases the selected card.
   Configure a unique username and strong password, hostname (e.g. nightscanner),
   your own Wi-Fi, country, and SSH with a key if available in Imager.
   If custom-image personalization is not offered, use a monitor/keyboard
   and Ethernet for first boot; create your own user and configure network/SSH
   using raspi-config. Do not enable SSH with an insecure password.
2. Plug in a USB webcam and power the Pi (reliable 5V 2.5A supply).
   Boot with network access. First boot expands the root partition; a systemd
   timer installs OpenCV, NumPy and V4L utilities from OS repositories.
   This requires internet and can take several minutes; it retries failures.
3. From your computer, make an SSH tunnel:
      ssh -L 8765:127.0.0.1:8765 YOUR_USERNAME@YOUR_PI_IP
   Keep that window open, visit http://127.0.0.1:8765 on YOUR computer.
   Alternatively use a local browser on a Pi with a desktop installed.
   The setup service is intentionally loopback-only, never internet-exposed.
4. Aim the camera at clear sky, approximately 60 degrees above the horizon,
   away from neighbors and lights. Mount it safely. Choose the USB video
   device, confirm sky-only framing, and enable local scanning. Refresh
   the page to view status and preview. Local clips are quota-limited.
5. Network reporting is optional and off by default. Once NightScanners.com
   HTTPS registration is available, create a station and enter its token.
   Enable automatic star calibration in the local setup page. Enter accurate\n   private station latitude/longitude during registration. The Pi extracts\n   point sources from three sky frames and sends only their coordinates and\n   brightness, not images. Trader solves the star pattern and returns\n   true bearing, elevation, field of view, rotation, and fit residual.\n   Approved stations can report pixel coordinates with a recent solution.\n   If no reliable solution is available, auto mode records locally only.\n   Manual fallback is available only with auto calibration disabled and\n   operator-confirmed pointing. The system clock must be synchronized.
   No video or stills are uploaded. Unapproved stations can heartbeat.
6. Troubleshooting on the Pi:
      systemctl status nightscanners-web nightscanners-scanner
      sudo journalctl -u nightscanners-bootstrap -n 80 --no-pager
      sudo journalctl -u nightscanners-scanner -n 80 --no-pager
      ls -l /dev/video*
      timedatectl status
   To retry dependencies: sudo systemctl start nightscanners-bootstrap
   To stop scanning: clear Enable local scanning in the local setup page.
   Camera detection is a lightweight motion candidate detector, not AI
   identification. This release requires physical Pi and camera validation.

Base OS: official Raspberry Pi OS Lite 32-bit, 2026-12-10.
Official base archive SHA-256:
d79c06f6744b7d412dc9c7054a01332663b57c443e56c08e172b3b6fa2029a1d
OS licenses and package copyright files are retained in /usr/share/doc.
NightScanners custom components are provided as an early developer prototype.

