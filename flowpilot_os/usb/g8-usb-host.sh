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
while :; do
  if [ -e "$G1/UDC" ] && [ -s "$G1/UDC" ]; then
    printf '' > "$G1/UDC" 2>/dev/null || true
  fi
  if [ "$(cat "$MODE" 2>/dev/null)" != "host" ]; then
    printf 'host' > "$MODE" 2>/dev/null || true
  fi
  make_nodes
  sleep 1
done
