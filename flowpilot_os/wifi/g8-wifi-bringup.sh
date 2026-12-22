#!/bin/sh
# g8-wifi-bringup.sh - LM-G820TM (Halium 13 / Ubuntu Touch) WiFi bring-up
#
# Brings up the Qualcomm WLAN stack in the UT Android container:
#   IPA firmware -> rmt_storage / QRTR / tftp / PD / PM daemons -> cnss-daemon
#   -> wait for WLFW/icnss FW_READY -> write ON to /dev/wlan
# Idempotent: safe to re-run when the stack is already up.

LOG=/userdata/g8-work/wifi/logs/boot.log
mkdir -p /userdata/g8-work/wifi/logs
if [ -f "$LOG" ] && [ "$(wc -c < "$LOG" 2>/dev/null || echo 0)" -gt 262144 ]; then
    mv "$LOG" "$LOG.old"
fi
exec >>"$LOG" 2>&1

echo "=== g8-wifi-bringup start $(date) uptime=$(cat /proc/uptime | cut -d' ' -f1) ==="

container_running() {
    lxc-info -n android -sH 2>/dev/null | grep -qx RUNNING
}

# 1. Wait for the Android container to be up.
i=0
while ! container_running; do
    i=$((i + 1))
    if [ "$i" -ge 90 ]; then
        echo "FATAL: Android container not RUNNING after 90s"
        exit 1
    fi
    sleep 1
done
echo "container: RUNNING (waited ${i}s)"

# 2. Initialize IPA firmware (loads ipa_fws; creates /sys/kernel/debug/ipa/hw_type).
if [ -e /sys/kernel/debug/ipa/hw_type ]; then
    echo "ipa: already initialized (hw_type=$(cat /sys/kernel/debug/ipa/hw_type 2>/dev/null))"
else
    if [ ! -c /dev/ipa ]; then
        dev=$(cat /sys/class/ipa/ipa/dev 2>/dev/null)
        if [ -n "$dev" ]; then
            maj=${dev%:*}; min=${dev#*:}
            rm -f /dev/ipa
            mknod /dev/ipa c "$maj" "$min"
        fi
    fi
    chmod 666 /dev/ipa 2>/dev/null
    echo 1 > /dev/ipa 2>/dev/null || true
    i=0
    while [ ! -e /sys/kernel/debug/ipa/hw_type ] && [ "$i" -lt 15 ]; do
        i=$((i + 1))
        sleep 1
    done
    if [ -e /sys/kernel/debug/ipa/hw_type ]; then
        echo "ipa: initialized after ${i}s (hw_type=$(cat /sys/kernel/debug/ipa/hw_type 2>/dev/null))"
    else
        echo "ipa: WARNING hw_type not present after 15s"
    fi
fi

# 3. Start the container-side Qualcomm support daemons if they are not running.
#    rmt_storage is critical: without it the modem crash-loops every ~40s and
#    the WLFW QMI service (69) never stays up.
start_daemon() {
    name="$1"
    cmd="$2"
    if pgrep -x "$name" >/dev/null 2>&1; then
        echo "daemon $name: already running (pid $(pgrep -x "$name" | head -1))"
        return 0
    fi
    echo "daemon $name: starting"
    lxc-attach -n android -- /system/bin/sh -c \
        "export PATH=/system/bin:/vendor/bin; mkdir -p /data/local/tmp /data/vendor/pddump; nohup $cmd >/data/local/tmp/g8-$name.log 2>&1 </dev/null &" \
        >/dev/null 2>&1
    sleep 1
    if pgrep -x "$name" >/dev/null 2>&1; then
        echo "daemon $name: started (pid $(pgrep -x "$name" | head -1))"
        return 0
    fi
    echo "daemon $name: FAILED to start"
    return 1
}

start_daemon rmt_storage "/vendor/bin/rmt_storage"
start_daemon qrtr-ns "/vendor/bin/qrtr-ns -f"
start_daemon tftp_server "/vendor/bin/tftp_server"
start_daemon pd-mapper "/vendor/bin/pd-mapper"
start_daemon pm-service "/vendor/bin/pm-service"
start_daemon pm-proxy "/vendor/bin/pm-proxy"

# cnss-daemon is an Android init service (user system); prefer init, fallback direct.
if ! pgrep -x cnss-daemon >/dev/null 2>&1; then
    echo "daemon cnss-daemon: not running, asking Android init"
    lxc-attach -n android -- /system/bin/setprop ctl.start cnss-daemon >/dev/null 2>&1 || true
    i=0
    while ! pgrep -x cnss-daemon >/dev/null 2>&1 && [ "$i" -lt 5 ]; do
        i=$((i + 1))
        sleep 1
    done
fi
if ! pgrep -x cnss-daemon >/dev/null 2>&1; then
    start_daemon cnss-daemon "/system/vendor/bin/cnss-daemon -n -l" || true
else
    echo "daemon cnss-daemon: running (pid $(pgrep -x cnss-daemon | head -1))"
fi

# 4. Wait for the modem WLFW QMI service (69) and icnss FW_READY.
wlfw_ready=0
i=0
while [ "$i" -lt 90 ]; do
    i=$((i + 1))
    if timeout 5 lxc-attach -n android -- /vendor/bin/qrtr-lookup 2>/dev/null | grep -qE '^ *69 +'; then
        wlfw_ready=1
        echo "qrtr: WLFW service 69 present after ${i}s"
        break
    fi
    # restart rmt_storage if it died during the wait
    if ! pgrep -x rmt_storage >/dev/null 2>&1; then
        echo "daemon rmt_storage: died, restarting"
        start_daemon rmt_storage "/vendor/bin/rmt_storage" || true
        sleep 1
    fi
    sleep 1
done
if [ "$wlfw_ready" -ne 1 ]; then
    echo "WARNING: WLFW service 69 not seen after 90s"
fi

i=0
while [ "$i" -lt 30 ]; do
    i=$((i + 1))
    if grep -qE '^[[:space:]]*FW_READY[[:space:]]+[1-9]' /sys/kernel/debug/icnss/stats 2>/dev/null; then
        echo "icnss: FW_READY seen after ${i}s"
        break
    fi
    sleep 1
done
grep -E 'State:|FW_READY' /sys/kernel/debug/icnss/stats 2>/dev/null | tail -3

# 5. Turn WLAN ON. The kernel reads exactly 3 bytes, so "ON\n" is required.
on_ok=0
for attempt in 1 2 3; do
    echo "wlan-on: attempt $attempt"
    if timeout 25 sh -c "printf 'ON\\n' > /dev/wlan"; then
        on_ok=1
        echo "wlan-on: PASS (attempt $attempt)"
        break
    else
        echo "wlan-on: failed (attempt $attempt)"
        sleep 2
    fi
done
if [ "$on_ok" -ne 1 ]; then
    echo "WARNING: /dev/wlan ON failed after 3 attempts"
fi

# 6. Wait for wlan0 to appear, then make sure NetworkManager associates.
i=0
while [ ! -e /sys/class/net/wlan0 ] && [ "$i" -lt 20 ]; do
    i=$((i + 1))
    sleep 1
done
if [ -e /sys/class/net/wlan0 ]; then
    echo "net: wlan0 present after ${i}s"
else
    echo "WARNING: wlan0 not present after 20s"
fi

# 6b. Kill Wi-Fi power save — the idle-wedge pattern ("wifi dies after hours
# of inactivity, reboot required") traces to PS on this Qualcomm stack. NM's
# global default is 3 (=on) and the connection keyfile sets 2; this covers the
# pre-NM window + any interface re-creation. Idempotent.
if command -v iw >/dev/null 2>&1; then
    if iw dev wlan0 set power_save off 2>/dev/null; then
        echo "ps: power_save off"
    else
        echo "ps: WARNING could not disable power_save"
    fi
fi

# Give NetworkManager time to autoconnect; nudge it if still disconnected.
i=0
while [ "$i" -lt 20 ]; do
    i=$((i + 1))
    if nmcli -t -f DEVICE,STATE,CONNECTION device 2>/dev/null | grep -q '^wlan0:connected:'; then
        echo "nm: wlan0 connected after ${i}s"
        break
    fi
    sleep 1
done
if ! nmcli -t -f DEVICE,STATE,CONNECTION device 2>/dev/null | grep -q '^wlan0:connected:'; then
    echo "nm: wlan0 not connected yet, trying nmcli connection up OpenWrt_bgn"
    timeout 25 nmcli -w 25 connection up OpenWrt_bgn 2>&1 || true
fi

nmcli -t -f DEVICE,STATE,CONNECTION device 2>/dev/null | grep -E '^(wlan0|p2p-dev-wlan0):'
ip -4 addr show wlan0 2>/dev/null | grep 'inet '
ip route show 2>/dev/null | grep 'default'
echo "=== g8-wifi-bringup done $(date) uptime=$(cat /proc/uptime | cut -d' ' -f1) ==="
exit 0
