#!/bin/sh
# stop-camera-hal.sh — stop the container camera services so native camerad can
# own cam-req-mgr (/dev/video0 opens EALREADY while the provider holds it).
# Restore with start-camera-hal.sh (or: systemctl restart camera-stack-fix.service).
lxc-attach -n android -- /system/bin/sh -c 'PATH=/system/bin:/vendor/bin; stop camera_service; stop vendor.camera-provider-2-4; stop minimedia'
sleep 1
echo "camera provider procs still up:"
lxc-attach -n android -- /system/bin/sh -c 'ps -A 2>/dev/null | grep -iE "camera.provider|camera_service|minimedia" | grep -v grep | head -3'
echo "done"