#!/usr/bin/env bash
# launch-g8-ut.sh — OS-side launcher: UNMODIFIED sunnypilot on LG G8 / Ubuntu Touch.
# Every G8 adaptation lives here, outside the sunnypilot tree:
#   graphics:  glibc Adreno stack via LD_LIBRARY_PATH (graphics-libs/)
#   shims:     touch-redirect + pageflip-trace + ion-compat via LD_PRELOAD (runtime/lib/)
#   layout:    BIG=1 (big/tici-style UI); SCALE=4/3 + 2340 design width fills
#              the rotated 3120x1440 canvas (g8_touch_fix patches the width)
#   toolchain: scons build runs in the noble chroot (clang 18); manager runs on host rootfs
#   display:   stops lightdm + vendor HAL services so raylib can take DRM master
#   audio:     real ALSA speaker path — TFA9872 amp on SEC_MI2S/MultiMedia1,
#              brought up by g8-audio-up.service (§29); the dummy sounddevice
#              shim (audio-dummy/) is opt-in fallback via G8_AUDIO_DUMMY=1
set -u

DIR=/userdata/openpilot
WORK=/userdata/g8-work
CHROOT=/userdata/chroot

export PYTHONPATH="$DIR"
# optional out-of-tree UI profiler hook (inert unless G8PROF is set)
[ -n "${G8PROF:-}" ] && export PYTHONPATH="/userdata/g8-work/instr:$PYTHONPATH"
# audio backend: REAL sounddevice (0.5.6 in the venv) + libportaudio2 from
# $WORK/audio-libs (on LD_LIBRARY_PATH below). The G8 speaker is a TFA9872 amp
# on SEC_MI2S_RX->MultiMedia1, brought up by g8-audio-up.service (§29); audio
# proven audible 2026-12-16. The silent dummy shim is opt-in fallback:
# G8_AUDIO_DUMMY=1 (nothing else changes).
if [ "${G8_AUDIO_DUMMY:-0}" = "1" ] && [ -d "$WORK/audio-dummy" ]; then
  export PYTHONPATH="$WORK/audio-dummy:$PYTHONPATH"
fi
# qcomcl/: libllvm-qcom.so for tinygrad's QCOMCL renderer/compiler (modeld_v2)
# audio-libs/: libportaudio2 for the real sounddevice backend (§29)
export LD_LIBRARY_PATH="$WORK/graphics-libs:$WORK/models/qcomcl:$WORK/audio-libs"
# tinygrad's CPU-side cache-flush kernel (ops_qcom dcache_flush, needed on the
# first camera-buffer upload in any device mode) shells out to $CC; the host
# rootfs has no compiler and / is read-only -> chroot clang 18 shim
export CC="$WORK/runtime/cc-clang"
export LD_PRELOAD="$WORK/runtime/lib/libg8_touch_redirect.so:$WORK/runtime/lib/libg8_ion_share2map.so:$WORK/runtime/lib/libg8_pageflip_trace_v2.so:$WORK/runtime/lib/libg8_ion_compat.so"
export BIG=1
# G8 UI fill: design space 2340x1080 (patched in by g8_touch_fix) * 4/3 maps
# exactly onto the rotated 3120x1440 canvas (2340*4/3=3120, 1080*4/3=1440).
# Without this the big UI covers only ~70% of the panel.
export SCALE=1.333333333333
# raylib comma backend: renders via the DRM fd brokered by magic.py (/tmp/drmfd.sock)
export RAYLIB_BACKEND=comma

# G8 thermals: the kernel/DTB boots every core on the 'performance' governor
# (~84C of needless heat). schedutil is applied by g8-drm-broker.service's
# ExecStartPre (root — sysfs is root-only; the stack runs as comma).

# Orphan sweep: daemons from a previous run (plannerd, locationd, paramsd,
# statsd, logmessaged, loggerd.deleter) get reparented to init when their
# manager dies and accumulate (~50 MB RSS each, every run). Kill any
# openpilot.* process whose parent is init — a live run's daemons are
# children of the manager (PPID != 1), so they are never touched even if
# the launcher is re-run mid-session.
ORPHANS=$(ps -eo pid,ppid,comm 2>/dev/null | awk '$2 == 1 && $3 ~ /^openpilot/ {print $1}')
if [ -n "$ORPHANS" ]; then
  echo "[g8-ut] sweeping orphaned daemons: $(echo $ORPHANS | tr '\n' ' ')"
  # shellcheck disable=SC2086
  kill -9 $ORPHANS 2>/dev/null || true
fi

# thread limits + STAGING_ROOT (tree file, used read-only). AGNOS_VERSION pre-initialized
# so launch_env.sh's -z check is set -u safe (the tree's own launcher runs without set -u).
AGNOS_VERSION="${AGNOS_VERSION:-}"
# shellcheck disable=SC1091
source "$DIR/launch_env.sh"

# shimbin/python3: routes ONLY the modeld_v2 entrypoint to modeld_bootstrap.py
# (qcom device mode: COMMA_HARDWARE rebound True inside the modeld process);
# every other python3 invocation passes through to the venv interpreter
export PATH="$WORK/runtime/shimbin:$WORK/venv/bin:$PATH"
export UV_PYTHON_INSTALL_DIR="$WORK/uv-python"
export UV_CACHE_DIR="$WORK/uv-cache"

cd "$DIR"

# gitignored on-device PYTHONPATH symlinks (same set launch_chffrplus.sh creates)
ln -sfn msgq_repo/msgq msgq
ln -sfn opendbc_repo/opendbc opendbc
ln -sfn rednose_repo/rednose rednose
ln -sfn teleoprtc_repo/teleoprtc teleoprtc
ln -sfn tinygrad_repo/tinygrad tinygrad
ln -sfn "$DIR" /data/pythonpath
mkdir -p /data/safe_staging /data/media/0/realdata

# /dev is tmpfs: udev never creates the v4l by-path symlinks that camerad's
# spectra.cc opens (both our tree's and the G8 port's copy use these names).
# /dev/v4l/by-path camera-name symlinks: created by g8-drm-broker.service's
# ExecStartPre (root — /dev is root-only; the stack runs as comma).

# incremental build; clang toolchain lives in the chroot (host rootfs is space-constrained)
# tinygrad model compilation skipped by default: the 70MB driving model is heavy on
# 6GB RAM and modeld stays parked offroad. Set SKIP_TINYGRAD_COMPILE=0 to compile models.
if [ "${1:-}" != "--no-build" ]; then
  echo "[g8-ut] scons build (chroot)..."
  # chroot mounts are ephemeral (lost on reboot) — ensure they exist
  sudo mkdir -p "$CHROOT/userdata" "$CHROOT/proc" "$CHROOT/sys" "$CHROOT/dev"
  mountpoint -q "$CHROOT/userdata" || sudo mount --bind /userdata "$CHROOT/userdata"
  mountpoint -q "$CHROOT/proc" || sudo mount -t proc proc "$CHROOT/proc"
  mountpoint -q "$CHROOT/sys" || sudo mount -t sysfs sys "$CHROOT/sys"
  mountpoint -q "$CHROOT/dev" || sudo mount --rbind /dev "$CHROOT/dev"
  sudo chroot "$CHROOT" /usr/bin/env -i \
    PATH="$WORK/venv/bin:/usr/local/bin:/usr/bin:/bin" \
    HOME=/root \
    PYTHONPATH="$DIR" \
    SKIP_TINYGRAD_COMPILE="${SKIP_TINYGRAD_COMPILE:-1}" \
    scons -j4 || { echo "[g8-ut] BUILD FAILED"; exit 1; }
fi

# take the panel: stop the Ubuntu UI + vendor HALs so the DRM fd broker can own card0
if [ "${1:-}" != "--keep-ubuntu-ui" ]; then
  sudo systemctl stop lightdm.service 2>/dev/null || true
  sudo systemctl stop vendor-hal-services.service 2>/dev/null || true
  # The Android HWC2 composer (init-managed: vendor.hwcomposer-2-4) holds DRM
  # master and survives the unit stop. ctl.stop it via the shared property
  # store (inverse of UT's start-vendor-hal.sh) so magic.py can master card0.
  setprop ctl.stop vendor.hwcomposer-2-4 2>/dev/null || true
  for _ in $(seq 1 10); do
    pgrep -f "graphics.composer@2.[4]" >/dev/null 2>&1 || break
    sleep 1
  done
  # The Halium camera bring-up (camera-stack-fix.service) starts the Android
  # camera stack during boot: vendor.camera-provider-2-4 grabs the camera and
  # every V4L open then fails EALREADY (errno 114) -- this killed camerad's
  # SpectraMaster::init ('video0_fd >= 0'). Stopping before the bring-up runs
  # is a no-op and the provider grabs the camera right after (observed boot
  # race 2026-12-15: provider started 33 s post-boot, one second after
  # manager). So wait for the bring-up oneshot to finish, THEN stop it, then
  # only proceed once /dev/video0 opens. (The UT camera app is unavailable
  # while the stack runs; a reboot or `setprop ctl.start <svc>` restores it.)
  for _ in $(seq 1 60); do
    [ "$(systemctl is-active camera-stack-fix.service 2>/dev/null)" = "active" ] && break
    sleep 2
  done
  setprop ctl.stop vendor.camera-provider-2-4 2>/dev/null || true
  setprop ctl.stop camera_service 2>/dev/null || true
  for _ in $(seq 1 10); do
    pgrep -f "camera.provider@2.4-service" >/dev/null 2>&1 || break
    sleep 1
  done
  _video0_ok=0
  for _ in $(seq 1 10); do
    if python3 -c "import os; fd = os.open('/dev/video0', os.O_RDONLY | os.O_NONBLOCK); os.close(fd)" 2>/dev/null; then
      _video0_ok=1
      break
    fi
    sleep 2
  done
  [ "$_video0_ok" = 1 ] || echo "[g8-ut] WARNING: /dev/video0 not openable after camera-provider stops; camerad may fail"
  sleep 1
fi

# display prep (FlowPilot-proven): SDM/GBM debug knobs, backlight on, then the
# DRM fd broker — magic.py takes DRM master, bootstraps the DSI-1 1440x3120
# modeset, and hands the fd to raylib (comma backend) over /tmp/drmfd.sock.
mkdir -p /data/misc/display /data/local/tmp
printf '0\n' > /data/misc/display/sdm_dbg_cfg.txt 2>/dev/null || true
printf '0\n' > /data/misc/display/gbm_dbg_cfg.txt 2>/dev/null || true
BL=/sys/class/backlight/panel0-backlight
if [ -w "$BL/bl_power" ]; then echo 0 > "$BL/bl_power" 2>/dev/null || true; fi
# NOTE: brightness is deliberately NOT set here. LG's backlight driver defers
# every write while panel->lge.allow_bl_update is false (continuous splash is
# off), so an early write would just be overwritten by the power-on's
# brightness=0. The delayed setter below applies real levels after magic's
# LP-recovery latches the backlight.

if [ "${1:-}" != "--keep-ubuntu-ui" ]; then
  # DRM fd broker = g8-drm-broker.service (ROOT unit): magic.py takes DRM
  # master, bootstraps the DSI-1 1440x3120 modeset, brokers the fd to raylib
  # (comma backend) over /tmp/drmfd.sock (chmod 0666 — the comma-run UI
  # connects), and keeps the panel backlight applied. The stack (comma) only
  # waits for the broker — it never spawns or kills it.
  if ! systemctl is-active --quiet g8-drm-broker.service; then
    echo "[g8-ut] starting DRM fd broker (g8-drm-broker)..."
    sudo systemctl start g8-drm-broker.service  # NOPASSWD: g8-sunny-stack sudoers
  fi
  for _ in $(seq 1 30); do
    [ -S /tmp/drmfd.sock ] && break
    sleep 1
  done
  [ -S /tmp/drmfd.sock ] || echo "[g8-ut] WARNING: DRM broker socket not up after 30s"
fi

# G8 camera config: the out-of-tree port only loads the G8 sensor/slot path with
# G8_AGNOS (verified 2026-12-15: slot0=IMX363 rear/road, slot2=IMX520 front/cabin,
# AE+streaming user-confirmed); without it the port probes comma sensors
# (OS04C10/OX03C10) the G8 does not have and every camera self-disables.
# Wide stays off: no 3rd sensor + the documented camera_num=0/PHY_0 road collision.
# The --sim block below additionally disables driver (road-only bring-up).
export G8_AGNOS=1 DISABLE_WIDE_ROAD=1
# FlowPilot's working AE/AWB recipe for the untuned G8 sensors (COMMA_PORT camera §).
export G8_DYNAMIC_AWB_ROAD=1 G8_IMX520_AWB_MAINLIKE=1 G8_IMX520_NATIVE_CCM=1

# G8/UT normal-mode BLOCK (2026-12-16, COMMA_PORT.md §34): micd crash-loops on the
# deferred unrouted mic input (phase D — "micd runs on an unrouted input until
# then", see the --sim note below); models_manager's _validate_active_bundle
# removes the custom PMV2 bundle param when it doesn't validate against the
# fetched catalog (the same bundle-reset guard the --sim BLOCK applies);
# encoderd (~1.1-1.7 cores software-encoding road video, disabled 2026-12-16)
# is off while uploads are off — the --sim BLOCK already runs without it;
# local r2d2 logs lose the encoded-video segment (remove from BLOCK to
# re-enable). The PMV2 model is pre-placed (§18) and registered via
# models/register_bundle.py, so nothing needs managing; the tinygrad runner
# (modeld_tinygrad) replaces the stock modeld, whose driving_tinygrad.pkl is
# never compiled on this port.
# The --sim block below overrides BLOCK for sim runs.
export BLOCK="micd,models_manager,encoderd"

# --sim arg parsing (moved up 2026-12-19: the IMU/GPS sim guards below need
# SIM_MODE before their sections; it was parsed after them — guards failed
# open and the native runners started alongside the fake car).
SIM_MODE=0
for _a in "$@"; do
  [ "$_a" = "--sim" ] && SIM_MODE=1
done

# G8 IMU: the tree's sensord is disabled on this port (process_config gates it
# `enabled=not PC`; we run HardwarePc) and its LSM6DS3/I2C-bus-1/GPIO-84 path
# doesn't exist on the G8. The phone's ICM-426xx accel+gyro is streamed by the
# SLPI-side sensor framework over QRTR (QMI SNS service 400 — registered
# directly by SLPI on the UT kernel; no vendor sscrpcd bridge needed, unlike
# AGNOS). /userdata/g8-work/imu/g8_ssc.py republishes it as accelerometer/
# gyroscope for locationd — RAW SSC frame, because this tree's locationd
# applies the [-z,-y,-x] phone->openpilot remap itself (involution; the fork
# pre-remaps + patches locationd to skip its remap instead). Verified
# 2026-12-16: ~97 Hz accel+gyro, rest gravity norm 9.82, InvenSense SUIDs
# match, status-0 saturated-gyro frames dropped. Rate knob: G8_SSC_IMU_RATE
# (default 100). Restart manually: pkill -f g8_ssc[.]py (launcher respawns).
# --sim: the fake car (SimulatedSensors) owns imu+gps — native runners would
# MultiplePublishersError against it (2026-12-19 sim collision).
if [ "${SIM_MODE:-0}" != 1 ] && [ -x "$WORK/imu/g8-ssc-sensord-run.sh" ]; then
  pgrep -f "g8_ssc[.]py" >/dev/null 2>&1 || setsid nohup "$WORK/imu/g8-ssc-sensord-run.sh" > "$WORK/imu/ssc-sensord.log" 2>&1 &
fi

# G8 GPS: out-of-tree port of the AGNOS QMI-LOC recipe. The tree's qcomgpsd is
# Quectel AT/diag based and disabled on this port (enabled=COMMA_HARDWARE=False);
# $WORK/gps/g8-qmi-loc talks QMI LOC to the modem over QRTR (node 0, libqmi-glib
# 5.10 QRTR build + libqrtr-glib/libmbim-glib in $WORK/gps/g8lib) and g8gpsd.py
# republishes fixes as cereal gpsLocation — what sunnypilot's gps_fuser consumes
# when UbloxAvailable is false (fuses to gpsLocationSP for mapd). Needs qrtr-ns
# (camera-stack-fix) and a stable modem (wlan-on bring-up keeps rmt_storage
# running; g8gpsd self-heals via its 5 s helper-restart loop while that settles).
# Indoor cold start may not yield a FIX (needs sky view); READY/STATE/SV still flow.
# Restart manually: pkill -f g8gpsd[.]py (launcher respawns).
if [ "${SIM_MODE:-0}" != 1 ] && [ -x "$WORK/gps/g8gpsd-run.sh" ]; then
  pgrep -f "g8gpsd[.]py" >/dev/null 2>&1 || setsid nohup "$WORK/gps/g8gpsd-run.sh" > "$WORK/gps/g8gpsd.log" 2>&1 &
fi

# --sim: native-camera drive simulation. Official tools/sim recipe env (NOBOARD for
# THIS run only — the normal launcher keeps pandad; SimulatedCar is the sole
# pandaStates publisher either way), BLOCK keeps the headless-only daemons plus
# the stock modeld (modeld_tinygrad, started by the manager when the active
# bundle's runner is tinygrad, replaces it) and models_manager (offline catalog
# churn), and the G8 camera envs steer the out-of-tree camerad (road-only
# bring-up: slot 0 IMX363, no wide/driver collision).
# micd/soundd now use the REAL sounddevice backend (G8_AUDIO_DUMMY=1 opts back
# into the silent shim); the mic capture path (TX widgets / SPL) is deferred,
# so micd runs on an unrouted input until then.
if [ "$SIM_MODE" = 1 ]; then
  export PASSIVE=0 NOBOARD=1 SIMULATION=1 SKIP_FW_QUERY=1 FINGERPRINT=HONDA_CIVIC_2022
  export BLOCK="loggerd,encoderd,manage_athenad,manage_sunnylinkd,modeld,models_manager"
  export G8_AGNOS=1 DISABLE_WIDE_ROAD=1 DISABLE_DRIVER=1
  echo "[g8-ut] sim: setting params (terms/calib/toggles)..."
  python3 -c "from openpilot.selfdrive.test.helpers import set_params_enabled; set_params_enabled()"
  if pgrep -f "g8_sim_dri[ve]" >/dev/null 2>&1; then
    echo "[g8-ut] sim: fake car already running (role pass)"
  else
    echo "[g8-ut] sim: starting fake car (g8_sim_drive.py)..."
    setsid python3 -u "$WORK/runtime/g8_sim_drive.py" > "$WORK/sim-drive.log" 2>&1 < /dev/null &
  fi
  sleep 2
fi

# Normal mode: block sunnylink churn (COMMA_PORT.md §55, 2026-12-18, user
# decision "kill for good"). The device is unregistered (no SunnylinkDongleId),
# so sunnylinkd's ws connect to athena.sunnylink.ai fails ~60 s after each
# start and manage_sunnylinkd respawns it forever (~1.7% CPU). The tree
# manager honors BLOCK (manager.py:131 `ignore += ...`), same mechanism the
# sim recipe uses. Re-enable on a registered device by removing this export.
# models_manager added 2026-12-18 (user decision): steady ~3% CPU model-
# catalog churn on the bench device, no account/models to manage (~25 mA).
if [ "$SIM_MODE" != 1 ]; then
  # §55 must NOT clobber §34 (line 208): keep micd+encoderd blocked, else the
  # 2026-12-19 overwrite re-enabled encoderd (~1.7c software road-video encode)
  # and un-blocked micd (crash-loops on unrouted input → the micd complaint).
  export BLOCK="manage_sunnylinkd,models_manager,micd,encoderd"
fi

# ============ UNIFIED DMS SWITCH (COMMA_PORT.md §50, 2026-12-17) ============
# One switch, read here AND by g8-manager.py (this always exports it, so the
# env is the single source of truth — the two readers cannot diverge):
#   G8_DMS_ENABLE=1  ON / BAU: driver camera on, g8-manager.py flips
#     dmonitoringmodeld+dmonitoringd on, real DMS gates engagement on driver
#     presence (lockout/alerts).
#   G8_DMS_ENABLE=0  OFF: driver camera off (DISABLE_DRIVER=1), DMS daemons
#     stay disabled, and runtime/g8_dms_stub.py publishes stand-in
#     driverMonitoringState + cabinCameraState @20Hz valid=True so selfdrived
#     doesn't trip commIssue / cameraMalfunction (both NO_ENTRY -> engagement
#     blocked). Engage works without driver monitoring.
# Code default: ON (BAU). This deployment is CONFIGURED OFF via
# g8-sunny.service Environment=G8_DMS_ENABLE=0 (user decision 2026-12-17).
# FLIP BACK TO BAU: remove that Environment line (or set 1), then
# systemctl daemon-reload && systemctl restart g8-sunny.service.
# --sim forces OFF (road-only bring-up; the stub also un-breaks sim engage,
# which would otherwise commIssue on driverMonitoringState).
export G8_DMS_ENABLE="${G8_DMS_ENABLE:-1}"
[ "$SIM_MODE" = 1 ] && export G8_DMS_ENABLE=0
if [ "$G8_DMS_ENABLE" = 1 ]; then
  echo "[g8-ut] DMS switch: ON (BAU: camera+model on, real DMS)"
else
  export DISABLE_DRIVER=1
  # --sim: skip the stub — the fake car's SimulatedSensors publishes
  # driverMonitoringState/cabinCameraState itself; two publishers race
  # ("Killing old publisher" + MultiplePublishersError, 2026-12-19).
  if [ "${SIM_MODE:-0}" != 1 ]; then
    pgrep -f "g8_dms_stub[.]py" >/dev/null 2>&1 || setsid nohup "$WORK/venv/bin/python3" "$WORK/runtime/g8_dms_stub.py" > "$WORK/runtime/dms-stub.log" 2>&1 < /dev/null &
    echo "[g8-ut] DMS switch: OFF (driver camera off, stub publisher up: driverMonitoringState+cabinCameraState @20Hz)"
  else
    echo "[g8-ut] DMS switch: OFF (sim: driver camera off; fake-car sensors own driverMonitoringState)"
  fi
fi

# G8 DMS (2026-12-16, COMMA_PORT.md §35): the tree gates dmonitoringmodeld/
# dmonitoringd `enabled=(WEBCAM or not PC)` (process_config.py) — PC=True on
# this port (no /AGNOS marker, §14) and USE_WEBCAM is unusable (it would swap
# native camerad for webcamerad). runtime/g8-manager.py flips just those two
# procs, and redirects dmonitoringmodeld to runtime/g8_dmonitoringmodeld.py
# for QCOM device mode (the §18 modeld_bootstrap pattern: in-process AGNOS
# flip; a630 relabel + qcomcl LD_LIBRARY_PATH + cc-clang are launcher-global).
# G8_DMS_DEV must match the compiled artifacts in selfdrive/modeld/models/
# (models/compile_dms_g8.sh compiles model+warp as ONE device: qcom or cpu).
export PYTHONPATH="$WORK/runtime:$PYTHONPATH"
export G8_DMS_DEV="${G8_DMS_DEV:-qcom}"
echo "[g8-ut] starting manager..."
cd openpilot/system/manager
exec "$WORK/venv/bin/python3" "$WORK/runtime/g8-manager.py"
