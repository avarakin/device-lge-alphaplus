#!/bin/sh
# Start the vendor HAL services that the Halium LXC container never triggers.
#
# Stock Android starts these via init class triggers ('class hal animation'),
# but those triggers never fire in the Halium container setup. Without them:
#   - vendor.hwcomposer-2-4:              no DRM master -> display dead
#   - vendor.qti.hardware.display.allocator: graphics stack polls forever,
#     system compositor never signals lightdm ready -> lightdm crash-loop
#
# Mechanism: /dev/__properties__ is shared between host and container, so a
# host-side 'setprop ctl.start X' reaches the container's Android init
# directly. Verified working. Fallback: lxc-attach with absolute paths
# (bare command names fail to resolve under systemd's stripped environment).
#
# Idempotent: ctl.start on a running service is ignored by init.

SERVICES="vendor.hwcomposer-2-4 vendor.qti.hardware.display.allocator"

# Wait (up to ~120s) for container Android init to be up: vendor build props
# are set by init early in its startup.
i=0
while [ $i -lt 60 ]; do
    [ -n "$(/usr/bin/getprop ro.product.vendor.model 2>/dev/null)" ] && break
    i=$((i + 1))
    sleep 2
done
echo "container init ready after $((i * 2))s (model=$(/usr/bin/getprop ro.product.vendor.model 2>/dev/null))"

# Primary mechanism: host-side setprop into the shared property store.
for s in $SERVICES; do
    /usr/bin/setprop ctl.start "$s"
done
sleep 3

# Verify; if not running, fall back to lxc-attach (absolute paths).
check() {
    for s in $SERVICES; do
        [ "$(/usr/bin/getprop init.svc.$s 2>/dev/null)" = "running" ] || return 1
    done
    return 0
}
if ! check; then
    echo "host setprop did not start services; falling back to lxc-attach"
    for s in $SERVICES; do
        lxc-attach -n android -- /system/bin/setprop "ctl.start $s" 2>&1
    done
    sleep 3
fi

# Final verification (up to 30s).
i=0
while [ $i -lt 15 ]; do
    check && { echo "both vendor HAL services running"; exit 0; }
    i=$((i + 1))
    sleep 2
done
echo "ERROR: vendor HAL services not running after all attempts" >&2
for s in $SERVICES; do
    echo "  $s: '$(/usr/bin/getprop init.svc.$s 2>/dev/null)'" >&2
done
exit 1
