#!/bin/sh
# camera-stack-start.sh - LG G8 ThinQ (alphaplus) camera bring-up, Halium 13
#
# SSR containment -> ICU overlay -> subsystem holders -> qrtr-ns
#   -> linker namespace fix -> camera sequence
#
# Verified on LM-G820TM (T-Mobile) with a stock Android 12 vendor base; the
# steps are variant-independent apart from the sensor list CamX probes.
LOG=/var/log/camera-stack-start.log
exec >> "$LOG" 2>&1
echo "=== camera-stack-start $(date) ==="
sleep 20

# 1. SSR containment: crash a subsystem, not the phone
for s in 0 1 2 5; do
    echo related > /sys/bus/msm_subsys/devices/subsys$s/restart_level 2>/dev/null && echo "subsys$s: restart_level=related"
done

# 2. ICU overlay (camera_service needs libandroidicu/libicuuc/libicui18n,
#    which the Halium system image does not ship). The upper layer must be
#    populated with those three libraries; if /userdata/.../icu-src exists
#    they are copied in on first boot. Extract them from the stock Android
#    vendor image (/system/lib64) if you do not have them yet.
UPPER=/userdata/system-data/container-libs/ovl/upper
mkdir -p "$UPPER" /userdata/system-data/container-libs/ovl/work
if [ -z "$(ls -A "$UPPER" 2>/dev/null)" ] && [ -d /userdata/system-data/container-libs/icu-src ]; then
    cp /userdata/system-data/container-libs/icu-src/*.so "$UPPER"/ && echo "icu: copied from icu-src"
fi
mkdir -p /tmp/loref
if ! mountpoint -q /tmp/loref 2>/dev/null; then
    mount --bind /android/system/lib64 /tmp/loref && echo "loref: bind ok"
fi
if mountpoint -q /android/system/lib64 2>/dev/null; then
    umount /android/system/lib64 && echo "overlay: previous unmounted"
fi
mount -t overlay ovl-lib64 -o lowerdir=/tmp/loref,upperdir="$UPPER",workdir=/userdata/system-data/container-libs/ovl/work /android/system/lib64 && echo "overlay: mounted"

# 3. Subsystem holders (adsp/slpi/cdsp) - keep co-processors ONLINE
ps -eo pid,args | grep "[c]amera-stack/subsys-holder.py" | awk '{print $1}' | xargs -r kill 2>/dev/null
setsid nohup python3 /usr/lib/camera-stack/subsys-holder.py > /var/log/subsys-holder.log 2>&1 < /dev/null &
echo "holder: started"

# 4. QRTR name service (provider NEW_LOOKUP hangs forever without it)
if ps -eo args 2>/dev/null | grep -q "[q]rtr-ns -f"; then
    echo "qrtr-ns: already running"
else
    lxc-attach -n android -- /system/bin/sh -c 'PATH=/system/bin:/vendor/bin; setsid /vendor/bin/qrtr-ns -f > /data/local/tmp/qrtrns.log 2>&1 < /dev/null &'
    echo "qrtr-ns: started"
fi

# 5. Linker namespace fix (REQUIRED for camera preview)
#    The boot-generated /linkerconfig/ld.config.txt only defines a [system]
#    namespace and does not permit /vendor/${LIB}[/hw]. Without those the
#    gralloc mapper (android.hardware.graphics.mapper@4.0-impl-qti-display.so)
#    cannot be dlopen'd, minimediaservice aborts with "gralloc-mapper is
#    missing" on the first preview buffer, and the viewfinder stays black.
#    Patch is idempotent and only touches the [system] section.
lxc-attach -n android -- /system/bin/sh -s <<'PATCH_EOF'
PATH=/system/bin:/vendor/bin
export PATH
F=/linkerconfig/ld.config.txt
if [ ! -f "$F" ]; then
    echo "ldconfig: $F missing, cannot patch"
    exit 0
fi
if grep -qF 'namespace.default.permitted.paths += /vendor/${LIB}' "$F"; then
    echo "ldconfig: [system] vendor paths already present"
else
    cp "$F" "$F.bak" && echo "ldconfig: backup written to $F.bak"
    awk '
        /^\[system\]/ { insys = 1; print; next }
        insys && /^\[/ && !done {
            print "namespace.default.search.paths    += /vendor/${LIB}";
            print "namespace.default.search.paths    += /vendor/${LIB}/hw";
            print "namespace.default.permitted.paths += /vendor/${LIB}";
            print "namespace.default.permitted.paths += /vendor/${LIB}/hw";
            done = 1
        }
        { print }
        END {
            if (insys && !done) {
                print "namespace.default.search.paths    += /vendor/${LIB}";
                print "namespace.default.search.paths    += /vendor/${LIB}/hw";
                print "namespace.default.permitted.paths += /vendor/${LIB}";
                print "namespace.default.permitted.paths += /vendor/${LIB}/hw";
            }
        }
    ' "$F.bak" > "$F.new" && mv "$F.new" "$F" && chmod 644 "$F" && echo "ldconfig: patched [system] vendor paths"
fi
echo "ldconfig: vendor-path lines in config: $(grep -c 'vendor/${LIB}' "$F")"
PATCH_EOF

# 6. Vendor camera stack sequence (port camera-provider-fix recipe)
lxc-attach -n android -- /system/bin/sh -c 'PATH=/system/bin:/vendor/bin; setprop media.settings.xml /vendor/etc/media_profiles_vendor.xml; stop minimedia; stop camera_service; stop vendor.camera-provider-2-4; sleep 1; start vendor.camera-provider-2-4; sleep 2; start camera_service; start minimedia'
echo "sequence: issued"
echo "=== done $(date) ==="
