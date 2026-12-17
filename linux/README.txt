NIGHTSCANNERS — Desktop 0.1.1 alpha
Official service target: https://nightscanners.com

This is a developer-preview Python desktop client, not a signed native installer.
It requires 64-bit Python 3.11–3.13, Tk, an internet connection for initial
installation, and a compatible USB/webcam. Dependencies are downloaded from PyPI.
No ads, purchases, radio receiver, raw-image uploads or AI calls.

WINDOWS 10/11 (x64)
1. Extract all files from the ZIP into a folder you own (not Program Files).
2. Install 64-bit Python 3.11–3.13 from https://www.python.org/downloads/windows/
   with the Python launcher and Tcl/Tk enabled. Do not disable Windows security.
3. Double-click INSTALL-WINDOWS.cmd. The first run creates a local environment.
4. On subsequent runs, double-click NIGHTSCANNERS.cmd in the same folder.

LINUX (Ubuntu/Debian x86-64, developer preview)
1. Extract the archive and open a terminal in the extracted folder.
2. Install the distribution prerequisites if missing:
      sudo apt install python3 python3-venv python3-tk
   Use a supported Python 3.11–3.13 interpreter. On Ubuntu 24.04 the default
   Python 3.12 is suitable. Ubuntu 22.04's default 3.10 is not supported by this bundle.
3. Run: bash install-linux.sh
4. Run subsequently: bash nightscanners.sh
   The installer uses a per-folder virtual environment and does not require root.

START OBSERVING
Choose your sky-facing webcam's index (usually 0; try 1 or 2 if needed).
Enter a station name and country. Aim the camera at the sky only and confirm
this in the app. The default mode is Start & report; explicit consent is
required before registering or transmitting anything. Uncheck reporting for
local-only operation. Stop ends capture and reporting; an active HTTPS request
may finish. Closing the app stops the station. No startup service is installed.

Use Copy private claim code, then sign in at https://nightscanners.com/station/claim
and paste the code to claim your station. Never share this private code. The
station identity is retained in your OS user data directory across runs.
The app sends station name/country, camera status and screened motion metadata
only; no raw images, video, microphone audio, GPS or public map location.
The private claim code and device credential are stored in the user data folder:
Windows %LOCALAPPDATA%\NightScanners; Linux ~/.local/share/nightscanners (or
$XDG_DATA_HOME/nightscanners). Use the website's account data page to delete a
claimed station. The app does not currently implement unclaimed-station deletion;
claim it first if you wish to delete it. Do not delete your saved identity while
an unclaimed station remains registered.

RELEASE LIMITS
Local screening tests use synthetic footage; real cameras, Windows execution,
and end-to-end live registration still require manual testing. The live API
contract and public health endpoint were checked on 2026-12-10. No live test
station was created. No automatic plate solving, calibrated sky coordinates,
aircraft/satellite matching, private clip/preview uploads, background service,
are implemented in this desktop preview. Motion candidates
are not scientifically verified objects. The camera number must be chosen by the
operator (not automatic rear-camera selection). Network failures can discard
queued events; the alpha has no offline replay. The desktop app is not a full
replacement for the Pi client. Source is included for review.

SIGNED AUTOMATIC UPDATES
Updates are enabled by default. The launcher checks the official signed release
channel each time you open NightScanners, verifies the signature and source,
and uses the previous verified release when the network is unavailable or an
update fails during startup. Updates do not interrupt an active camera session.
No elevated permissions or background service are required. Update settings:
Windows: double-click UPDATE-SETTINGS.cmd. Linux: bash update-settings.sh.
The update check contacts the website without sending camera/station data;
turn it off in settings for completely offline use. Existing 0.1.0 users must
install this new launcher package once, then start it normally. Station data in
your user data directory is unchanged. Future single-file client releases use
this channel. Changes to dependencies or the launcher may require a new package.
Desktop camera and Windows physical installation tests remain pending.
