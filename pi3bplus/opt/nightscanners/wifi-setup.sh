#!/bin/bash
set -euo pipefail
export PATH=/usr/sbin:/usr/bin:/sbin:/bin
export TERM="${TERM:-linux}"
if [[ "$TERM" == dumb || -z "$TERM" ]]; then export TERM=linux; fi
if [[ $EUID -ne 0 ]]; then echo "Run nightscanners-wifi with sudo."; exit 1; fi
if [[ ! -t 0 || ! -t 1 ]]; then echo "Wi-Fi setup requires an interactive terminal."; exit 1; fi
echo
echo "=== NightScanners Wi-Fi setup ==="
echo "Your Wi-Fi password is stored locally by NetworkManager, never sent to NightScanners."
if ! systemctl is-active --quiet NetworkManager.service; then
    if ! systemctl start NetworkManager.service; then echo "NetworkManager could not start."; exit 1; fi
fi
for attempt in $(seq 1 10); do
    if nmcli -t -f TYPE device status | grep -qx wifi; then break; fi
    sleep 1
done
if ! nmcli -t -f TYPE device status | grep -qx wifi; then
    echo "No Wi-Fi adapter detected. Use Ethernet or retry with nightscanners-wifi."
    exit 1
fi
country=$(sed -nE 's/.*cfg80211\.ieee80211_regdom=([A-Z]{2})([[:space:]].*)?$/\1/p' /proc/cmdline | head -n1)
while :; do
    prompt="Enter your Wi-Fi country code (US, GB, CA, etc.)"
    if [[ -n "$country" ]]; then prompt="$prompt [$country]"; fi
    read -r -p "$prompt (or q to skip): " answer || exit 0
    if [[ "$answer" == q || "$answer" == Q ]]; then echo "Wi-Fi setup skipped."; exit 0; fi
    answer="${answer^^}"
    answer="${answer:-$country}"
    if [[ "$answer" =~ ^[A-Z]{2}$ ]] && grep -q "^$answer[[:space:]]" /usr/share/zoneinfo/iso3166.tab; then
        if raspi-config nonint do_wifi_country "$answer"; then break; fi
        echo "Unable to apply Wi-Fi country. Please retry or use q to skip."
    else
        echo "Enter the two-letter country code for your actual location."
    fi
done
rfkill unblock wifi || true
if ! nmcli radio wifi on; then echo "Unable to enable Wi-Fi."; exit 1; fi
wifi_connected() {
    nmcli -t -f TYPE,STATE device status | grep -qE '^wifi:connected($| )'
}
while :; do
    echo
    echo "Choose Activate a connection, select your Wi-Fi network, and enter its password."
    echo "When connected, select Back/Quit to return to NightScanners."
    echo "For a hidden network, use Edit a connection in the NetworkManager menu."
    nmcli --wait 12 device wifi rescan >/dev/null 2>&1 || true
    # NetworkManager's built-in UI handles secrets; do not read or log the password ourselves.
    nmtui || true
    if wifi_connected; then
        # Keep the selected Wi-Fi profile enabled after reboot.
        while IFS=: read -r uuid type rest; do
            if [[ "$type" == 802-11-wireless || "$type" == wifi ]]; then
                if [[ "$uuid" =~ ^[a-fA-F0-9-]{36}$ ]]; then
                    nmcli connection modify uuid "$uuid" connection.autoconnect yes || echo "Unable to set autoconnect; check your saved profile."
                fi
            fi
        done < <(nmcli -t -f UUID,TYPE connection show --active)
        echo
        echo "Wi-Fi connected. NetworkManager status:"
        nmcli -f DEVICE,TYPE,STATE device status
        echo "Local addresses: $(hostname -I)"
        echo "NightScanners will connect automatically after internet access and clock synchronization are available."
        exit 0
    fi
    echo "Wi-Fi is not connected. Check the network name, password and signal."
    read -r -p "Retry Wi-Fi setup? [Y/n] " answer || exit 0
    case "${answer,,}" in n|no|q|quit) echo "Wi-Fi setup postponed. Run nightscanners-wifi after login."; exit 0;; esac
done

