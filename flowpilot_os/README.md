# flowpilot_os — OS-side glue for sunnypilot on LG G8 / Ubuntu Touch

The OS integration layer for running the sunnypilot driving stack on an LG G8
ThinQ (LM-G820*, codename `alphaplus`) with Ubuntu Touch installed.

Companion to the in-tree changes: those live in the sunnypilot tree on branch
`lg_g8_port` (repo: `avarakin/sunnypilot-G8-tracking`). This branch holds
device/OS-side material only — launcher, service units, hardware bring-up
daemons, venv import shims. Nothing here modifies the sunnypilot tree itself.

Base: `main` @ `91c6dd7` (includes the merged PR #1 bring-up fixes and the
camera-stack-fix enablement).

## Dependencies

- UT image built from this repo's `main` (Halium 13). The image provides
  `camera-stack-fix.service`, `vendor-hal-services` and
  `lxc-android-config.service` (the Android container hosting the WiFi/camera
  vendor daemons); `g8-sunny.service` orders itself after them.
- sunnypilot tree at `/userdata/openpilot` on branch `lg_g8_port`.
- python3.12 venv at `/userdata/g8-work/venv` (venv creation is out of scope
  for this branch).
- No secrets: the WiFi PSK and SecOC keys are deliberately kept off this
  branch and off the device.

## Deployment map

Paths are device-absolute; files marked (root) deploy via sudo.

### `runtime/` → `/userdata/g8-work/runtime/`

- `launch-g8-ut.sh` — main launcher: environment (SCALE/BIG_UI/G8_AGNOS),
  DRM/panel bootstrap, process chain, unified DMS switch
- `g8-manager.py` — process manager; the `g8-sunny.service` entrypoint
- `magic.py` — DRM fd broker: takes DRM master, bootstraps the DSI-1
  1440x3120 panel; the raylib comma backend renders via `/tmp/drmfd.sock`
- `modeld_bootstrap.py` — in-process `COMMA_HARDWARE` rebind for modeld_v2
  (QCOM device selection; redundant since `lg_g8_port` C8, kept for the
  transition)
- `g8_dms_stub.py`, `g8_dmonitoringmodeld.py` — DMS-off stand-ins
  (`G8_DMS_ENABLE=0`, COMMA_PORT.md §50)
- `g8_drm_bootstrap.py` — panel/DRM bootstrap helper
- `g8_sim_drive.py` — fake-car harness for simulated drives (CAN + ignition +
  sensors at bridge rates; no camera frames)
- `cc-clang` — clang wrapper for building the G8 helper libs
- `shimbin/python3` — PATH-first python3 shim; routes only the modeld_v2
  entrypoint through the bootstrap
- `lib/*.so` — helper libraries loaded by the launcher (sources in `src/`)

### `src/` — reference sources for `runtime/lib/`

`touch_redirect.c`, `share2map.c`, `share2map-import.c`, `ion.h`,
`msm_ion.h`. Build with `runtime/cc-clang`; the prebuilt arm64 artifacts in
`runtime/lib/` are what deploy.

### `systemd/` → `/etc/systemd/system/` (root)

- `g8-sunny.service` — the stack (`HOME=/root`; `G8_DMS_ENABLE=0`; ordered
  after camera-stack-fix / g8-clock-restore / g8-usb-host)
- `g8-usb-host.service` — USB host mode keeper (the car panda enumerates with
  the phone as host; conflicts with UT `usb-moded`)
- `g8-audio-up.service` — speaker bring-up + volume keeper (TFA9872 /
  SEC_MI2S / MultiMedia1)
- `g8-battlog.service` — battery flight recorder (`battery.csv`)
- `g8-clock-restore.service`, `g8-clock-save.service`, `g8-clock-save.timer` —
  poor-man's RTC (scripts in `persistent/`)
- `g8-logind-bind.service` + `g8-logind.conf` — stray power-key guard: the
  unit bind-mounts `g8-logind.conf` (deployed to
  `/userdata/system-data/logind.conf`) over the read-only
  `/etc/systemd/logind.conf`; `HandlePowerKey=ignore`, because the stock
  short-press poweroff otherwise kills this headless car PC on any button
  press (diagnosed 2026-12-18, COMMA_PORT.md §54). Emergency stop remains
  the ~10 s hardware PMIC hold.

Enable:

    systemctl enable g8-sunny.service g8-usb-host.service g8-audio-up.service \
      g8-battlog.service g8-clock-restore.service g8-clock-save.timer \
      g8-logind-bind.service

### `wifi/`

- `g8-wifi-bringup.sh` → `/userdata/g8-work/wifi/` — Qualcomm WLAN stack
  bring-up inside the Android container (IPA fw → QRTR/cnss daemons →
  FW_READY → `echo ON > /dev/wlan`); idempotent
- `wlan-on.service` → `/etc/systemd/system/` (root) — modified stock UT unit
  (ExecStart → bring-up script, `Wants=lxc-android-config`, 150 s timeout)

### `imu/` → `/userdata/g8-work/imu/`

- `g8_ssc.py` + `g8-ssc-sensord-run.sh` — SSC IMU bridge publishing cereal
  (`g8_ssc` device; the tree's sensord stays pristine and disabled)

### `gps/` → `/userdata/g8-work/gps/`

- `g8gpsd.py` + `g8gpsd-run.sh` — QMI location daemon (the tree's qcomgpsd
  speaks the Quectel AT dialect and cannot drive this modem)
- `g8-qmi-loc` (+ `.c` source) — minimal QMI LOC daemon for the SM8150
  modem over QRTR; `g8lib/` bundles its prebuilt arm64 deps (libqmi-glib,
  libmbim-glib, libqrtr-glib)

### `usb/` · `audio/` · `audio-dummy/` · `audio-libs/`

- `g8-usb-host.sh` → `/userdata/g8-work/usb/` (run by `g8-usb-host.service`)
- `g8-audio-up.sh` → `/userdata/g8-work/audio/` (run by `g8-audio-up.service`)
- `sounddevice.py` → venv site-packages stand-in: drop-in fake of the
  `sounddevice` (PortAudio) module covering micd/soundd's API surface
- `libportaudio.so.2.0.0` — prebuilt arm64 artifact for the audio path

### `battlog/` → `/userdata/g8-work/battlog/`

- `g8-battlog.py` — 1 Hz `battery.csv` flight recorder (`g8-battlog.service`)

### `persistent/` → `/data/g8-persistent/` (root)

- `g8-clock-restore.sh`, `g8-clock-save.sh`, `g8-setclock.sh` — RTC helper
  scripts
- `g8-rtc-deploy.sh` — deploys the clock glue + units (usage:
  `sudo sh g8-rtc-deploy.sh <host_epoch>`)

### `g8-ut-sudoers` → `/etc/sudoers.d/g8-ut` (root)

NOPASSWD for the lightdm / vendor-hal start-stop and chroot operations the
stack performs.

### `venv-glue/` → `/userdata/g8-work/venv/lib/python3.12/site-packages/`

- `sitecustomize.py` — import-hook loader (meta_path); every hook is
  md5-baseline-guarded and self-disables on tree drift
- `g8_touch_fix.py` + `g8_touch_fix.pth` — OS-side patches: touch polling and
  camera intrinsics are now redundant (in-tree C3/C5); the tinygrad a630
  chip_id relabel CANNOT be in-tree (venv package) and stays here
- `g8_ui_hook.py` + `g8_ui_overlay.pth` — UI overlay redirect; transparent
  since `lg_g8_port` C9 brought the overlay modules in-tree (retire in the
  cleanup phase)

Not in this branch: the pandad shim. It still exists on the device, but it is
a patched copy of a sunnypilot tree file whose sole delta (retry-loop sleep)
now lives in-tree as `lg_g8_port` C7; the device copy self-disables via its
md5 guard.

## Attribution

- Ported from the sunnypilot-G8 AGNOS fork (MIT; the fork lineage descends
  from sunnypilot/sunnypilot): `imu/g8_ssc.py`, `persistent/*` (clock glue),
  `usb/g8-usb-host.sh`, `audio/g8-audio-up.sh`, `battlog/g8-battlog.py`,
  `gps/g8gpsd.py`. Per-file headers credit the specific fork commits where
  known. These MIT-derived files are included under their MIT origin; this
  repo is Apache-2.0.
- `runtime/lib/*.so` are built from `src/` (original to this port).
- `gps/g8lib/` and `audio-libs/` bundle prebuilt arm64 shared libraries from
  their upstream projects (libqmi / libmbim / libqrtr-glib, PortAudio);
  source is available from those projects.
- Everything else is original work for this port.

## Update flow

- This branch: rebase on `main` when the device repo moves
  (`git fetch github && git rebase github/main`).
- In-tree companion: `lg_g8_port` on `avarakin/sunnypilot-G8-tracking`
  (`git fetch origin && git rebase origin/master lg_g8_port &&
  git push -f --no-verify g8tracking lg_g8_port`). `--no-verify` because the
  lfs pre-push hook targets HuggingFace, which this device has no write
  access to — GitHub forks carry only LFS pointer files.