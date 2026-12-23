#!/bin/sh
# g8-usb-host.sh - LG G8 / Ubuntu Touch USB host mode keeper.
#
# UT port of the AGNOS recipe (/usr/comma/g8-usb-host.sh). The car harness
# presents its panda/CAN interface as a USB *device*; the phone must be the USB
# *host* to enumerate and talk to it (pandad/libusb). UT's usb-moded only knows
# peripheral modes (rndis/mtp/adb via configfs gadget g1) and keeps the gadget
# bound, so this script:
#   1. releases the gadget (unbind UDC) - usb-moded is stopped by the unit's
#      Conflicts= so it will not rebind,
#   2. forces the Qualcomm role node to 'host',
#   3. creates /dev/bus/usb nodes (udev never does; FlowPilot hit the same
#      missing-node gap on AGNOS),
#   4. loops re-asserting host mode + refreshing nodes for USB hotplug.
#
# Consequences (same as AGNOS): NO gadget while this runs -> USB adb/MTP are
# dead; debug via ssh (phablet@<wifi-ip>, sudo group) instead. Charging from a
# PC does not work in host mode; in the car use a USB-C hub with PD
# passthrough (FlowPilot-proven) so the phone charges while hosting.
# Rollback: systemctl disable --now g8-usb-host && systemctl start usb-moded.
set -u

MODE=/sys/devices/platform/soc/a600000.ssusb/mode
G1=/sys/kernel/config/usb_gadget/g1

# Release the UT adb/rndis/mtp gadget if it is bound.
if [ -e "$G1/UDC" ]; then
  printf '' > "$G1/UDC" 2>/dev/null || true
fi

# Wait for the Qualcomm USB role node, then force host mode.
i=0
while [ ! -e "$MODE" ] && [ "$i" -lt 100 ]; do
  sleep 0.1
  i=$((i + 1))
done

if [ ! -e "$MODE" ]; then
  echo "G8_USB_HOST_FAIL: mode node missing" >&2
  exit 1
fi

printf 'host' > "$MODE" || exit 1
mkdir -p /dev/bus/usb

make_nodes() {
  for d in /sys/bus/usb/devices/*; do
    [ -r "$d/busnum" ] || continue
    [ -r "$d/devnum" ] || continue
    [ -r "$d/dev" ] || continue

    b=$(cat "$d/busnum")
    n=$(cat "$d/devnum")
    mm=$(cat "$d/dev")
    maj=${mm%:*}
    min=${mm#*:}

    dir=$(printf "/dev/bus/usb/%03d" "$b")
    node=$(printf "%s/%03d" "$dir" "$n")

    mkdir -p "$dir"
    if [ ! -e "$node" ]; then
      mknod "$node" c "$maj" "$min" 2>/dev/null || true
    fi
    chmod 0666 "$node" 2>/dev/null || true
  done
}

# Keep host mode asserted and create device nodes for USB hotplug.
# The unbind is UNCONDITIONAL: usb-moded (Restart=always) re-binds the gadget
# whenever it resurrects, and a bound gadget + host role node is a contradictory
# state (observed 2026-12-16: usb-moded's restart won the Conflicts= race and
# stopped this unit). The unit masks usb-moded; this loop is the backstop.
#
# ENUMERATION WATCHDOG (2026-12-23): the forced-host stack does NOT perform
# runtime connect-detection — a hot-plugged device only enumerates when the
# role transition re-runs host init (bench-verified: peripheral->host made
# the harness hub + panda appear instantly; this is also why "reboot while
# plugged in" was the only workaround). So: when external power is present
# (car-harness PD passthrough keeps online=1) but NO bus device is
# enumerated, re-trigger the peripheral->host transition (max once per
# COOLDOWN s; grace period after start so boot-time enumeration is not
# disturbed). Never toggles while a device is enumerated — a working panda
# is never disrupted. Desk false-positive (charger, nothing connected)
# toggles harmlessly.
# NOTE: do NOT "simplify" this to a dwc3 driver unbind/rebind — that was
# observed to panic the kernel and reboot the phone (2026-12-23). Role-node
# toggle only.
ONLINE=/sys/class/power_supply/usb/online
COOLDOWN=60
last_toggle=$(date +%s)
while :; do
  if [ -e "$G1/UDC" ] && [ -s "$G1/UDC" ]; then
    printf '' > "$G1/UDC" 2>/dev/null || true
  fi
  if [ "$(cat "$MODE" 2>/dev/null)" != "host" ]; then
    printf 'host' > "$MODE" 2>/dev/null || true
  fi
  if [ "$COOLDOWN" -le "$(( $(date +%s) - last_toggle ))" ] \
     && ! ls /sys/bus/usb/devices/ 2>/dev/null | grep -qE '^[0-9]+-[1-9]' \
     && [ -e "$ONLINE" ] && [ "$(cat "$ONLINE" 2>/dev/null)" = "1" ]; then
    echo "g8-usb-host: powered but no bus device enumerated — re-triggering host role (watchdog)" >&2
    printf 'peripheral' > "$MODE" 2>/dev/null || true
    sleep 1
    printf 'host' > "$MODE" 2>/dev/null || true
    last_toggle=$(date +%s)
  fi
  make_nodes
  sleep 1
done
