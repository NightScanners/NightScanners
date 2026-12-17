#!/bin/bash
set -euo pipefail
export PATH=/usr/sbin:/usr/bin:/sbin:/bin
marker=/var/lib/nightscanners-firstboot/account.ready
mkdir -p "$(dirname "$marker")"
chmod 0700 "$(dirname "$marker")"
if [[ -f "$marker" ]]; then exit 0; fi
current=$(getent passwd 1000 | cut -d: -f1)
[[ -n "$current" ]] || { echo "NightScanners: no initial account found."; exit 1; }
shell=$(getent passwd "$current" | cut -d: -f7)
pass_status=$(passwd -S "$current" | awk '{print $2}')
if [[ "$shell" != /usr/sbin/nologin && "$shell" != /bin/false && "$pass_status" == P ]]; then
    touch "$marker"
    echo "NightScanners: an Imager-configured account already exists."
    exit 0
fi
boot=/boot/firmware
[[ -d "$boot" ]] || boot=/boot
valid_name(){ [[ "$1" =~ ^[a-z][a-z0-9-]{0,31}$ && "$1" != root && "$1" != nightscanners ]]; }
# Honor Raspberry Pi Imager's standard account file if it exists.
for f in "$boot/userconf" "$boot/userconf.txt"; do
    [[ -f "$f" ]] || continue
    line=$(head -n1 "$f" | tr -d '\r')
    name="${line%%:*}"; hash="${line#*:}"
    if valid_name "$name" && [[ "$hash" =~ ^\$[A-Za-z0-9]+\$[^[:space:]:]+$ ]] && { [[ "$name" == "$current" ]] || ! getent passwd "$name" >/dev/null; }; then
        /usr/lib/userconf-pi/userconf "$name" "$hash"
        if [[ "$(passwd -S "$name" | awk '{print $2}')" == P ]]; then
            rm -f "$f"
            touch "$marker"
            sync
            exit 0
        fi
    fi
done
# A local physical console is deliberately required for a fresh, unpersonalized image.
chvt 1 2>/dev/null || true
printf '\n===============================================\n'
printf ' NIGHTSCANNERS - FIRST BOOT ACCOUNT SETUP\n'
printf '===============================================\n'
printf 'Create your own Pi login. There is no default password.\n'
printf 'Keyboard layout: use US-compatible characters for first setup.\n\n'
while :; do
    read -r -p "Choose username [nightscanner]: " name
    name="${name:-nightscanner}"
    if valid_name "$name" && { [[ "$name" == "$current" ]] || ! getent passwd "$name" >/dev/null; }; then break; fi
    echo "Use a new lowercase username, letters/digits/hyphens."
done
while :; do
    read -r -s -p "Choose a password (at least 12 characters): " password; echo
    read -r -s -p "Repeat password: " confirm; echo
    if [[ "$password" == "$confirm" && ${#password} -ge 12 && "$password" != *:* ]]; then break; fi
    echo "Passwords must match, be at least 12 characters and contain no colon."
done
# Set the password while the placeholder account is still locked for interactive login.
# Then let the vendor utility rename and unlock its shell.
printf '%s:%s\n' "$current" "$password" | chpasswd
unset password confirm
/usr/lib/userconf-pi/userconf "$current" "$name" ""
[[ "$(passwd -S "$name" | awk '{print $2}')" == P ]]
[[ "$(getent passwd "$name" | cut -d: -f7)" == /bin/bash ]]
rm -f "$boot/userconf" "$boot/userconf.txt"
touch "$marker"
sync
printf '\nAccount created: %s\n' "$name"
read -r -p "Set up Wi-Fi now? [Y/n] " wifi_answer || wifi_answer=n
case "$wifi_answer" in n|N|no|NO) echo "Wi-Fi setup skipped. Run nightscanners-wifi after login.";; *)
    /opt/nightscanners/wifi-setup.sh || echo "Wi-Fi setup not completed. Run nightscanners-wifi after login.";;
esac
read -r -p "Enable SSH for setup from your computer? [y/N] " ssh_answer || ssh_answer=""
case "$ssh_answer" in y|Y|yes|YES) systemctl enable --now ssh.service || echo "SSH setup failed; enable with raspi-config after login.";; esac
# The user may complete scanner settings now or later after logging in.
read -r -p "Configure your NightScanners station now? [Y/n] " scanner_answer || scanner_answer=n
case "$scanner_answer" in n|N|no|NO) ;; *)
    if getent passwd nightscanners >/dev/null; then
        install -d -m 0700 -o nightscanners -g nightscanners /var/lib/nightscanners
        runuser -u nightscanners -- /usr/bin/python3 /opt/nightscanners/setup_cli.py || echo "Run nightscanners-setup after login to finish."
    fi;;
esac
printf '\nLog in as %s with the password you just chose.\n' "$name"
printf 'Run nightscanners-wifi for networking, nightscanners-setup for the camera, or nightscanners-status for reporting status.\n'

