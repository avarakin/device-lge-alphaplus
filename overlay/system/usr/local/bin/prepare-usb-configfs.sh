#!/bin/sh
# Mount configfs if not mounted
if ! mountpoint -q /sys/kernel/config; then
    modprobe configfs 2>/dev/null || true
    mount -t configfs configfs /sys/kernel/config || exit 1
fi
# Load USB composite gadget support
modprobe libcomposite 2>/dev/null || true
# Wait for usb_gadget subsystem
n=0; while [ $n -lt 20 ] && [ ! -d /sys/kernel/config/usb_gadget ]; do sleep 0.5; n=$((n+1)); done
[ -d /sys/kernel/config/usb_gadget ] || exit 1
mkdir -p /sys/kernel/config/usb_gadget/g1
echo "USB configfs gadget ready at /sys/kernel/config/usb_gadget/g1"
