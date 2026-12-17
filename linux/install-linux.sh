#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "$0")"
python3 -c 'import sys,struct,tkinter; assert (3,11)<=sys.version_info[:2]<=(3,13) and struct.calcsize("P")==8' || { echo 'Install Python 3.11-3.13, python3-tk and python3-venv first.'; exit 1; }
python3 -m venv .venv
.venv/bin/python -m pip install --disable-pip-version-check -r requirements.txt
.venv/bin/python -c 'import cv2,numpy,tkinter,cryptography; print("NIGHTSCANNERS_DESKTOP_DEPENDENCIES_PASS")'
echo 'Installed. Run bash nightscanners.sh to start.'
