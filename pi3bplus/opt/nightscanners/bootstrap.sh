#!/bin/sh
set -eu
export DEBIAN_FRONTEND=noninteractive
if [ -f /var/lib/nightscanners/deps.ready ]; then exit 0; fi
# The official Pi OS first-boot resize needs to complete before dependencies are installed.
avail=$(df -Pk / | awk 'NR==2 {print $4}')
if [ "$avail" -lt 1800000 ]; then echo "NightScanners requires more free space; use a 16 GB or larger SD card and complete first boot."; exit 1; fi
apt-get -o Acquire::Retries=2 -o Acquire::http::Timeout=20 -o DPkg::Lock::Timeout=120 update
apt-get -y --no-install-recommends -o Acquire::Retries=2 -o DPkg::Lock::Timeout=120 install python3-opencv python3-numpy v4l-utils
/usr/bin/python3 -c 'import cv2,numpy;print("NIGHTSCANNERS_CAMERA_DEPENDENCIES_PASS",cv2.__version__)'
install -o nightscanners -g nightscanners -m 0600 /dev/null /var/lib/nightscanners/deps.ready
systemctl --no-block start nightscanners-scanner.service

