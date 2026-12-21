#!/bin/sh
# start-camera-hal.sh — restore the UT camera stack (reverse of stop-camera-hal.sh).
# Same sequence as /userdata/system-data/camera-stack/camera-stack-start.sh step 6.
lxc-attach -n android -- /system/bin/sh -c 'PATH=/system/bin:/vendor/bin; setprop media.settings.xml /vendor/etc/media_profiles_vendor.xml; stop minimedia; stop camera_service; stop vendor.camera-provider-2-4; sleep 1; start vendor.camera-provider-2-4; sleep 2; start camera_service; start minimedia'
sleep 2
echo "camera provider procs:"
lxc-attach -n android -- /system/bin/sh -c 'ps -A 2>/dev/null | grep -iE "camera.provider|camera_service|minimedia" | grep -v grep | head -4'
echo "done"