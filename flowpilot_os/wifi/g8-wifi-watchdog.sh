#!/bin/sh
# g8-wifi-watchdog.sh — keep-alive + idle-drop recovery for the G8 WLAN stack.
# Run every 2 minutes by g8-wifi-watchdog.timer; silent when healthy.
#
# Two jobs (2026-12-21 diagnosis of "wifi dies after hours of inactivity,
# reboot required"):
#   1. keep-alive — pinging the default gateway every 2 min keeps the AP from
#      expiring the idle client and keeps the driver out of deep power-save
#      (power_save is also forced off by the bringup script + the connection
#      keyfile).
#   2. recovery — the observed drop was a SILENT death: the 27h journal
#      session shows no wpa_supplicant disconnect events before the manual
#      power-off, i.e. a driver/FW-level wedge NM cannot reconnect from. On
#      failure this script re-runs the idempotent bringup (daemons/FW/ON) +
#      NM autoconnect, and logs what it saw — the log is the evidence trail
#      for the next wedge.
#
# Debounce: NM legitimately passes through "not connected" states during
# roaming/reconnect cycles (observed 2026-12-21: iw reports associated while
# NM state is mid-activation; a single-shot check's redundant `nmcli up`
# disrupted the in-flight activation). Recovery fires only after STRIKES
# consecutive failed checks (~4-6 min of real outage); any healthy check
# resets the counter. A real wedge lasts hours — the debounce cannot mask it.
set -u

LOG=/userdata/g8-work/wifi/logs/watchdog.log
BRINGUP=/userdata/g8-work/wifi/g8-wifi-bringup.sh
CONN=OpenWrt_bgn   # same nudge target as the bringup script
STATE=/tmp/g8-wifi-watchdog.fails
STRIKES=3

mkdir -p "$(dirname "$LOG")"

# One run at a time; skip if a previous watchdog run (or the boot bringup)
# is still going — the bringup can take up to ~150s, longer than this timer.
exec 9>/tmp/g8-wifi-watchdog.lock
flock -n 9 || exit 0

if nmcli -t -f DEVICE,STATE,CONNECTION device 2>/dev/null | grep -q '^wlan0:connected:'; then
    gw=$(ip route 2>/dev/null | awk '/^default/{print $3; exit}')
    if [ -n "$gw" ] && ping -c 1 -W 3 "$gw" >/dev/null 2>&1; then
        rm -f "$STATE"
        exit 0
    fi
    echo "$(date '+%F %T') watchdog: wlan0 connected but gateway ${gw:-?} unreachable" >> "$LOG"
else
    nmstate=$(nmcli -t -f DEVICE,STATE device 2>/dev/null | grep '^wlan0:' | head -1)
    echo "$(date '+%F %T') watchdog: wlan0 NOT connected (${nmstate:-wlan0:state-unknown})" >> "$LOG"
fi

# State snapshot at detection — evidence for diagnosing the next wedge
{
    [ -e /sys/class/net/wlan0 ] && echo "  iface: present" || echo "  iface: MISSING"
    iw dev wlan0 link 2>&1 | head -3 | sed 's/^/  link: /'
} >> "$LOG"

fails=$(cat "$STATE" 2>/dev/null || echo 0)
case "$fails" in ''|*[!0-9]*) fails=0 ;; esac
fails=$((fails + 1))
echo "$fails" > "$STATE"

if [ "$fails" -lt "$STRIKES" ]; then
    echo "$(date '+%F %T') watchdog: fail $fails/$STRIKES — debouncing (NM may be mid-transition)" >> "$LOG"
    exit 0
fi

echo "$(date '+%F %T') watchdog: $STRIKES consecutive fails — recovery: bringup + nmcli up $CONN" >> "$LOG"
"$BRINGUP" >/dev/null 2>&1
timeout 30 nmcli -w 25 connection up "$CONN" >> "$LOG" 2>&1
# Give association/DHCP time to settle before the verdict
i=0
while [ "$i" -lt 12 ]; do
    nmcli -t -f DEVICE,STATE,CONNECTION device 2>/dev/null | grep -q '^wlan0:connected:' && break
    sleep 2
    i=$((i + 1))
done
if nmcli -t -f DEVICE,STATE,CONNECTION device 2>/dev/null | grep -q '^wlan0:connected:'; then
    echo "$(date '+%F %T') watchdog: RECOVERED (after ~$((i * 2))s)" >> "$LOG"
    rm -f "$STATE"
else
    echo "$(date '+%F %T') watchdog: RECOVERY FAILED — still down (retrying next cycle)" >> "$LOG"
fi
exit 0