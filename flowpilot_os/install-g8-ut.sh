#!/usr/bin/env bash
# install-g8-ut.sh — one-shot deployment of flowpilot_os glue for
# sunnypilot-on-Ubuntu-Touch on an LG G8 (LM-G820*, codename alphaplus).
#
# Run ON THE PHONE as root, from a checkout of the device repo copied to the
# device (e.g. /userdata/g8-src):
#
#     sudo bash /userdata/g8-src/flowpilot_os/install-g8-ut.sh \
#         [--with-wifi SSID] [--with-seoc]
#
# Idempotent — safe to re-run. Deploys the DE-ROOTED state (COMMA_PORT.md
# §57–§59): stack as user `comma`, root keeps only the DRM broker, boot entry
# is g8-chooser (g8-sunny stays disabled).
#
# Persistence model: / (system_a) is read-only at rest; /etc/systemd/system
# (+ ~18 other /etc/*) are userdata bind-mounts, so units/masks persist
# without touching system_a. ONLY /etc/passwd + /etc/sudoers.d live on the
# read-only rootfs — this script opens a temporary `mount -o remount,rw /`
# window for those and restores ro.
#
# Prerequisites (gated below, NOT deployed by this script): base UT image
# (this repo's main), noble chroot, python3.12 venv, tree @ lg_g8_port
# (built), graphics-libs (70MB, copy from a working device), driving-model
# pkl. Secrets (--with-wifi / --with-seoc) are stdin-only, never argv/disk.
set -euo pipefail

GLUE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
WORK=/userdata/g8-work
ETCS=/etc/systemd/system
PERSIST=/data/g8-persistent
UDATA_SYS=/userdata/system-data
VENV=$WORK/venv
SP=$VENV/lib/python3.12/site-packages
TREE=/userdata/openpilot
COMMA_UID=1002
COMMA_GROUPS="sudo adm dialout plugdev audio video netdev systemd-journal android_input input render"
MASKS="lightdm.service display-manager.service usb-moded.service bluebinder.service lomiri-location-service.service lxc-android-config-disable-ssh-socket.service"

log()  { printf '[install] %s\n' "$*"; }
warn() { printf '[install] WARNING: %s\n' "$*" >&2; }
die()  { printf '[install] FATAL: %s\n' "$*" >&2; exit 1; }

WITH_WIFI=""; WITH_SEOC=0
while [ $# -gt 0 ]; do
  case "$1" in
    --with-wifi) WITH_WIFI="${2:?usage: --with-wifi SSID}"; shift 2 ;;
    --with-seoc) WITH_SEOC=1; shift ;;
    -h|--help) sed -n '2,21p' "${BASH_SOURCE[0]}"; exit 0 ;;
    *) die "unknown option: $1" ;;
  esac
done

[ "$(id -u)" = 0 ] || die "run as root: sudo bash $0"
[ -f "$GLUE/systemd/g8-sunny.service" ] || die "$GLUE does not look like flowpilot_os/ — run from the branch checkout"

# ---- preflight --------------------------------------------------------------
[ -d "$UDATA_SYS" ] || die "$UDATA_SYS missing — base UT image not flashed?"
for u in camera-stack-fix.service vendor-hal-services.service lxc-android-config.service; do
  if [ ! -e "$ETCS/$u" ] && [ ! -e "/lib/systemd/system/$u" ]; then
    die "base-image unit $u missing — wrong image?"
  fi
done
mountpoint -q "$ETCS" || die "$ETCS is not a userdata bind-mount — base image problem; refusing to write units into the ro rootfs"
if systemctl is-active --quiet g8-sunny.service 2>/dev/null; then
  die "g8-sunny is ACTIVE — stop the stack first (sudo systemctl stop g8-sunny)"
fi
log "preflight OK (base-image units present, $ETCS is a userdata bind)"

# ---- rw window: only rootfs-resident /etc changes (passwd + sudoers.d) ------
window_open=0
open_window() {
  [ "$window_open" = 1 ] && return 0
  mount -o remount,rw / && window_open=1 && log "rootfs remounted rw"
}
close_window() {
  if [ "$window_open" = 1 ]; then sync; mount -o remount,ro /; window_open=0; log "rootfs restored ro"; fi
}
trap close_window EXIT

# ---- 1. comma user ----------------------------------------------------------
CREATED=0
if ! id comma >/dev/null 2>&1; then
  open_window
  uid_arg=""
  getent passwd "$COMMA_UID" >/dev/null || uid_arg="-u $COMMA_UID"
  g_ok=""
  for g in $COMMA_GROUPS; do getent group "$g" >/dev/null && g_ok="${g_ok:+$g_ok,}$g"; done
  if [ -n "$g_ok" ]; then
    useradd -m -s /bin/bash -G "$g_ok" $uid_arg comma
  else
    useradd -m -s /bin/bash $uid_arg comma
  fi
  CREATED=1
  log "created user comma (uid $(id -u comma))"
else
  log "user comma already exists"
fi
open_window
for g in $COMMA_GROUPS; do
  if getent group "$g" >/dev/null && ! id -nG comma | tr ' ' '\n' | grep -qx "$g"; then
    usermod -aG "$g" comma && log "added comma to group $g"
  fi
done
# Password: PAM chpasswd/passwd is broken on this image (§57) — usermod -p with
# a runtime-computed SHA-512 crypt hash. Dev-convention password unless
# G8_COMMA_PASSWORD is set; only touched on create or when the env var is set.
if [ "$CREATED" = 1 ] || [ -n "${G8_COMMA_PASSWORD:-}" ]; then
  hash=$(G8_COMMA_PASSWORD="${G8_COMMA_PASSWORD:-1234}" python3 -c \
    'import crypt,os; print(crypt.crypt(os.environ["G8_COMMA_PASSWORD"], crypt.mksalt(crypt.METHOD_SHA512)))')
  usermod -p "$hash" comma
  log "comma password set (dev convention — CHANGE IT on real devices)"
fi
if [ ! -f /home/comma/.ssh/authorized_keys ] && [ -f /home/phablet/.ssh/authorized_keys ]; then
  install -d -m 700 -o comma -g comma /home/comma/.ssh
  install -m 600 -o comma -g comma /home/phablet/.ssh/authorized_keys /home/comma/.ssh/authorized_keys
  log "ssh authorized_keys copied from phablet"
fi

# ---- 2. sudoers (rootfs-resident; inside the window) ------------------------
install -m 440 -o root -g root "$GLUE/g8-ut-sudoers"          /etc/sudoers.d/g8-ut
install -m 440 -o root -g root "$GLUE/g8-sunny-stack-sudoers" /etc/sudoers.d/g8-sunny-stack
if command -v visudo >/dev/null 2>&1; then
  visudo -c >/dev/null || { close_window; die "visudo -c FAILED — sudoers left in place; fix manually"; }
fi
log "sudoers deployed (g8-ut legacy + g8-sunny-stack), visudo -c OK"
close_window

# ---- 3. systemd units + masks + logind bind source (userdata bind) ---------
install -D -m 644 "$GLUE/systemd/g8-logind.conf" "$UDATA_SYS/logind.conf"
for f in "$GLUE"/systemd/g8-*.service "$GLUE"/systemd/g8-*.timer "$GLUE"/systemd/g8-*.path \
         "$GLUE"/systemd/deviceinfo-names-fix.service "$GLUE"/systemd/etc-systemd-user-bind.service \
         "$GLUE"/systemd/lsc-wrapper-hwc2-fix.service "$GLUE"/systemd/lxc-android-config-bind.service \
         "$GLUE"/systemd/camera-stack-fix.service "$GLUE"/systemd/vendor-hal-services.service \
         "$GLUE"/wifi/wlan-on.service; do
  if [ -e "$f" ]; then install -m 644 "$f" "$ETCS/$(basename "$f")"; fi
done
if [ -e "$GLUE/systemd/lightdm.service.d/core-dump.conf" ]; then
  install -D -m 644 "$GLUE/systemd/lightdm.service.d/core-dump.conf" "$ETCS/lightdm.service.d/core-dump.conf"
fi
for m in $MASKS; do ln -sfn /dev/null "$ETCS/$m"; done
systemctl daemon-reload
log "units + masks installed (masks: $MASKS)"

# ---- 3b. /userdata/system-data payloads (bind-mount sources; root) ---------
for d in deviceinfo-fix etc-systemd-user lsc-wrapper-fix camera-stack vendor-hal-fix; do
  if [ -d "$GLUE/system-data/$d" ]; then cp -a "$GLUE/system-data/$d" "$UDATA_SYS/"; fi
done
if [ -f "$GLUE/system-data/lxc-android-config" ]; then
  install -m 644 -o root -g root "$GLUE/system-data/lxc-android-config" "$UDATA_SYS/lxc-android-config"
fi
# Camera ICU overlay libs: deploy the sources, then seed ovl/upper ONCE —
# camera-stack-start.sh mounts the overlayfs but never copies into upper.
if [ -d "$GLUE/system-data/container-libs" ]; then
  mkdir -p "$UDATA_SYS/container-libs/ovl/upper" "$UDATA_SYS/container-libs/ovl/work"
  cp -a "$GLUE"/system-data/container-libs/*.so "$UDATA_SYS/container-libs/"
  if [ -z "$(ls -A "$UDATA_SYS/container-libs/ovl/upper" 2>/dev/null)" ]; then
    cp -a "$UDATA_SYS"/container-libs/*.so "$UDATA_SYS/container-libs/ovl/upper/"
    log "seeded container-libs ovl/upper (ICU libs)"
  fi
fi
chmod 755 "$UDATA_SYS/camera-stack/camera-stack-start.sh" "$UDATA_SYS/vendor-hal-fix/start-vendor-hal.sh" 2>/dev/null || true
log "system-data payloads deployed (bind sources + camera ICU libs)"

# ---- 4. glue -> /userdata/g8-work -------------------------------------------
mkdir -p "$WORK"
for d in runtime wifi imu gps usb audio audio-dummy audio-libs battlog pandad-port camerad-port models src; do
  if [ -d "$GLUE/$d" ]; then cp -a "$GLUE/$d" "$WORK/"; fi
done
if [ ! -f "$WORK/audio-libs/libportaudio.so.2.0.0" ]; then warn "audio-libs missing in branch"; fi
ln -sfn libportaudio.so.2.0.0 "$WORK/audio-libs/libportaudio.so.2" 2>/dev/null || true
ln -sfn libportaudio.so.2.0.0 "$WORK/audio-libs/libportaudio.so"   2>/dev/null || true
install -m 755 "$GLUE/persistent/g8-rtc-deploy.sh" "$WORK/g8-rtc-deploy.sh"
chmod +x "$WORK"/runtime/launch-g8-ut.sh "$WORK"/runtime/cc-clang \
         "$WORK"/runtime/g8-chooser "$WORK"/runtime/g8-return-to-dm.sh \
         "$WORK"/runtime/shimbin/python3 \
         "$WORK"/wifi/g8-wifi-bringup.sh "$WORK"/wifi/g8-wifi-watchdog.sh \
         "$WORK"/usb/g8-usb-host.sh \
         "$WORK"/audio/g8-audio-up.sh "$WORK"/imu/g8-ssc-sensord-run.sh \
         "$WORK"/gps/g8gpsd-run.sh "$WORK"/pandad-port/build-pandad.sh \
         "$WORK"/pandad-port/out/pandad \
         "$WORK"/camerad-port/build-camerad.sh "$WORK"/camerad-port/start-camera-hal.sh \
         "$WORK"/camerad-port/stop-camera-hal.sh "$WORK"/camerad-port/out/camerad \
         2>/dev/null || true
log "glue deployed to $WORK"

# §14: the tree's camerad path is a git-ignored symlink to the port-built
# camerad (the tree builds no camerad binary on this port); recreate it.
if [ -d "$TREE/openpilot/system/camerad" ] && [ -f "$WORK/camerad-port/out/camerad" ]; then
  ln -sfn "$WORK/camerad-port/out/camerad" "$TREE/openpilot/system/camerad/camerad"
  log "§14 camerad symlink -> camerad-port/out/camerad"
elif [ -d "$TREE" ]; then
  warn "tree camerad dir or camerad-port binary missing — §14 symlink not created"
fi

# ---- 5. clock scripts -> /data/g8-persistent --------------------------------
mkdir -p "$PERSIST"
install -m 755 "$GLUE"/persistent/g8-clock-restore.sh "$GLUE"/persistent/g8-clock-save.sh \
               "$GLUE"/persistent/g8-setclock.sh "$PERSIST/"
log "clock scripts -> $PERSIST"

# ---- 6. venv import hooks ---------------------------------------------------
if [ -d "$SP" ]; then
  install -m 644 "$GLUE"/venv-glue/sitecustomize.py "$GLUE"/venv-glue/g8_touch_fix.py \
                 "$GLUE"/venv-glue/g8_ui_hook.py "$SP/"
  install -m 644 "$GLUE"/venv-glue/g8_touch_fix.pth "$GLUE"/venv-glue/g8_ui_overlay.pth "$SP/"
  rm -rf "$SP/__pycache__"/g8_* "$SP/__pycache__"/sitecustomize* 2>/dev/null || true
  log "venv hooks installed (stale __pycache__ cleared — §8 pitfall)"
else
  warn "venv missing at $VENV — skipping venv-glue; create the venv and re-run"
fi

# ---- 7. ownership + chooser state ------------------------------------------
for d in "$TREE" "$WORK" /userdata/data; do
  if [ -e "$d" ]; then chown -R comma:comma "$d"; fi
done
log "ownership handed to comma (§58)"
echo sunny > "$WORK/last-session"
chown comma:comma "$WORK/last-session" 2>/dev/null || true

# ---- 8. enablement ----------------------------------------------------------
systemctl enable g8-chooser.service g8-return-to-dm.path g8-usb-host.service \
  g8-audio-up.service g8-battlog.service g8-clock-restore.service \
  g8-clock-save.timer g8-wifi-watchdog.timer g8-logind-bind.service wlan-on.service \
  deviceinfo-names-fix.service etc-systemd-user-bind.service \
  lsc-wrapper-hwc2-fix.service lxc-android-config-bind.service \
  camera-stack-fix.service vendor-hal-services.service >/dev/null
systemctl disable g8-sunny.service >/dev/null 2>&1 || true   # chooser-driven
log "enabled: chooser + support units; g8-sunny DISABLED (chooser starts it)"

# ---- 9. optional secrets (stdin-only: never argv, never the repo) -----------
if [ -n "$WITH_WIFI" ]; then
  printf 'WiFi PSK for %s (input hidden): ' "$WITH_WIFI" >&2
  IFS= read -rs PSK; echo >&2
  [ -n "$PSK" ] || die "empty PSK"
  nmfile="/etc/NetworkManager/system-connections/${WITH_WIFI}.nmconnection"
  cat > "$nmfile" <<NMEOF
[connection]
id=${WITH_WIFI}
uuid=$(cat /proc/sys/kernel/random/uuid)
type=wifi
interface-name=wlan0
autoconnect=yes
autoconnect-priority=-50

[wifi]
mode=infrastructure
ssid=${WITH_WIFI}

[wifi-security]
key-mgmt=wpa-psk
psk=${PSK}

[ipv4]
method=auto

[ipv6]
addr-gen-mode=stable-privacy
method=auto
NMEOF
  chmod 600 "$nmfile"; chown root:root "$nmfile"
  unset PSK
  log "NM keyfile written: $nmfile (root:root 0600; userdata bind — survives)"
fi

if [ "$WITH_SEOC" = 1 ]; then
  [ -x "$VENV/bin/python3" ] || die "--with-seoc needs the venv prerequisite ($VENV)"
  [ -d "$TREE" ] || die "--with-seoc needs the tree prerequisite ($TREE)"
  printf 'SecOC key (32 hex chars, input hidden): ' >&2
  IFS= read -rs SEOC; echo >&2
  printf '%s' "$SEOC" | grep -qE '^[a-f0-9]{32}$' || { unset SEOC; die "key must be 32 lowercase hex chars"; }
  # §21 discipline: builtin printf -> pipe -> python stdin; runs as comma
  # against comma's param store. Never exec'd as argv, never written to disk.
  printf '%s\n' "$SEOC" | sudo -u comma \
    env HOME=/home/comma PYTHONPATH="$TREE" "$VENV/bin/python3" -c '
import sys
from openpilot.common.params import Params
k = sys.stdin.readline().strip()
assert len(k) == 32, "bad key length"
Params().put("SecOCKey", k, block=True)
assert Params().get("SecOCKey") == k, "read-back mismatch"
print("SecOCKey installed (len 32, read-back OK)")'
  unset SEOC
  log "SecOCKey installed via stdin pipe (§21)"
fi

# ---- 10. verification summary ----------------------------------------------
log "=== state summary ==="
for u in g8-chooser.service g8-return-to-dm.path g8-usb-host.service g8-audio-up.service \
         g8-battlog.service g8-clock-restore.service g8-clock-save.timer \
         g8-wifi-watchdog.timer g8-logind-bind.service wlan-on.service \
         deviceinfo-names-fix.service \
         etc-systemd-user-bind.service lsc-wrapper-hwc2-fix.service \
         lxc-android-config-bind.service camera-stack-fix.service vendor-hal-services.service; do
  printf '  enabled?  %-34s %s\n' "$u" "$(systemctl is-enabled "$u" 2>/dev/null || echo '?')"
done
printf '  enabled?  %-34s %s (expect disabled)\n' g8-sunny.service "$(systemctl is-enabled g8-sunny.service 2>/dev/null || echo '?')"
for m in lightdm.service display-manager.service usb-moded.service; do
  printf '  masked?   %-34s %s (expect masked)\n' "$m" "$(systemctl is-enabled "$m" 2>/dev/null || echo '?')"
done
printf '  comma: %s\n' "$(id comma | cut -d= -f2- | cut -c1-100)"
if [ -d "$WORK/graphics-libs" ]; then log "graphics-libs present"; else warn "graphics-libs MISSING — copy from a working device before driving"; fi
if [ -d "$WORK/models/qcomcl" ]; then log "models/qcomcl present"; else warn "models/qcomcl (libllvm-qcom.so) MISSING — copy from a working device (tinygrad QCOMCL renderer/compiler for modeld_v2, launcher LD_LIBRARY_PATH)"; fi
if [ ! -d "$TREE" ]; then warn "tree MISSING — clone+build sunnypilot @ lg_g8_port before driving"; fi
if [ ! -x "$VENV/bin/python3" ]; then warn "venv MISSING — create /userdata/g8-work/venv before driving"; fi
log "done. Reboot to exercise the chooser: systemctl reboot"
log "(manual start without reboot: sudo systemctl start g8-sunny)"
