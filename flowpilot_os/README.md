# flowpilot_os — OS-side glue for sunnypilot on LG G8 / Ubuntu Touch

The OS integration layer for running the sunnypilot driving stack on an LG G8
ThinQ (LM-G820*, codename `alphaplus`) with Ubuntu Touch installed.

Companion to the in-tree changes: those live in the sunnypilot tree on branch
`lg_g8_port` (repo: `avarakin/sunnypilot-G8-tracking`). This branch holds
device/OS-side material only — launcher, service units, hardware bring-up
daemons, boot chooser, venv import shims. Nothing here modifies the sunnypilot
tree itself.

Base: `main` @ `91c6dd7` (includes the merged PR #1 bring-up fixes and the
camera-stack-fix enablement).

**Device state: de-rooted (COMMA_PORT.md §57–§59, 2026-12-19).** The stack runs
as user `comma` (uid 1002); root keeps only the DRM broker
(`g8-drm-broker.service`). The boot entry is the `g8-chooser` DM menu
(Ubuntu Touch / sunnypilot / Shutdown / Reboot, 5 s timeout →
`/userdata/g8-work/last-session`); `g8-sunny.service` is **disabled** — the
chooser starts it. Branch re-synced from the live device 2026-12-21 (capture
diff: 5 files changed, 8 added); the same-day reproducibility audit added
the post-image `/etc` bind layer, the camera bring-up payloads,
`camerad-port`, the model tooling and the versioned reference docs (`docs/`).

## Dependencies

- UT image built from this repo's `main` (Halium 13). The image provides
  `camera-stack-fix.service`, `vendor-hal-services` and
  `lxc-android-config.service` (the Android container hosting the WiFi/camera
  vendor daemons), plus ~19 `/etc/*` **userdata bind-mounts**
  (`/etc/systemd/system`, `/etc/systemd/logind.conf`,
  `/etc/NetworkManager/system-connections`, `/etc/ssh`, …) — that is how `/etc`
  customization persists while `/` (system_a) rests **read-only**. Boot
  "seeding" restores image-era `/etc/systemd/system` files missing from the
  userdata copy but never touches unit-level masks (§57.5).
- `comma` user (uid 1002; groups `sudo adm dialout plugdev audio video netdev
  systemd-journal android_input input render`) — created by
  `install-g8-ut.sh`.
- sunnypilot tree at `/userdata/openpilot` on branch `lg_g8_port`, prebuilt.
- python3.12 venv at `/userdata/g8-work/venv` (uv-managed; creation out of
  scope for this branch).
- No secrets: the WiFi PSK and SecOC key are kept off this branch;
  `install-g8-ut.sh` installs both through stdin-only phases.

## New-device installation

`install-g8-ut.sh` (this directory) is the idempotent one-shot installer for a
freshly flashed device: copy the branch to the phone (e.g. `/userdata/g8-src`)
and run

    sudo bash /userdata/g8-src/flowpilot_os/install-g8-ut.sh [--with-wifi SSID] [--with-seoc]

It deploys: comma user (+ dev password, ssh keys) → sudoers → units + masks +
logind bind source → system-data bind payloads (incl. one-time camera ICU
overlay seeding) → glue → venv hooks → ownership → enablement (chooser;
g8-sunny stays disabled). A temporary `mount -o remount,rw /` window is opened
only for the read-only-rootfs pieces (`/etc/passwd`, `/etc/sudoers.d`) and
closed again. Heavy prerequisites are gated, not deployed (see *Prerequisites*).

## Deployment map

Paths are device-absolute; files marked (root) deploy via sudo.

### `runtime/` → `/userdata/g8-work/runtime/`

- `launch-g8-ut.sh` — main launcher (runs as comma under g8-sunny): env
  (SCALE/BIG_UI/G8_AGNOS), process chain, unified DMS switch, sim-topology
  guards; sudo-starts the DRM broker and waits for its socket
- `g8-manager.py` — process manager; the `g8-sunny.service` entrypoint
- `magic.py` — DRM fd broker (**root**, via `g8-drm-broker.service`): takes DRM
  master, bootstraps the DSI-1 1440x3120 panel, brokers the fd over
  `/tmp/drmfd.sock` (chmod 0666 — the comma-run UI connects), re-writes the
  panel backlight until LG's driver latches it
- `g8_drm_bootstrap.py` — panel/DRM bootstrap helper (modeset +
  `G8_LP_RECOVER_V1` backlight recovery)
- `g8-chooser` + `g8-chooser-menu.py` — boot DM menu (raylib comma backend,
  the proven sunny display stack): Ubuntu Touch / sunnypilot / Shutdown /
  Reboot; timeout → previous `last-session`; crash → fallback
- `g8-return-to-dm.sh` — root oneshot (path-activated): sunny's Power-Off
  button writes `return-to-dm.flag` → waits for g8-sunny to stop → re-shows
  the chooser (§57.3)
- `modeld_bootstrap.py` — in-process `COMMA_HARDWARE` rebind for modeld_v2
  (QCOM device selection; redundant since `lg_g8_port` C8, kept for the
  transition)
- `g8_dms_stub.py`, `g8_dmonitoringmodeld.py` — DMS-off stand-ins
  (`G8_DMS_ENABLE=0`, COMMA_PORT.md §50)
- `g8_sim_drive.py` — fake-car harness for simulated drives (CAN + ignition +
  sensors at bridge rates; no camera frames)
- `cc-clang` — clang wrapper for tinygrad's CPU compiler shim (`dcache_flush`);
  routes to the noble chroot's clang 18 through the narrow NOPASSWD sudo rule
  (modeld runs as comma since the de-root, §59)
- `shimbin/python3` — PATH-first python3 shim; routes only the modeld_v2
  entrypoint through the bootstrap
- `lib/*.so` — helper libraries loaded by the launcher (sources in `src/`)

### `src/` — reference sources for `runtime/lib/`

`touch_redirect.c`, `share2map.c`, `share2map-import.c`, `ion.h`,
`msm_ion.h`. Build with `runtime/cc-clang`; the prebuilt arm64 artifacts in
`runtime/lib/` are what deploy.

### `systemd/` → `/etc/systemd/system/` (root; userdata bind)

- `g8-sunny.service` — the stack: **`User=comma`, `HOME=/home/comma`**,
  `G8_DMS_ENABLE=0`, ordered after camera-stack-fix / g8-clock-restore /
  g8-usb-host. **Disabled** — g8-chooser starts it (the Ubuntu handoff starts
  lightdm instead).
- `g8-drm-broker.service` — root DRM broker (magic.py). `ExecStartPre` does
  all root-only prep: `chmod 0444 /proc/cmdline` (kernel ships 0400), stop the
  Android HWC2 composer, schedutil governor, backlight power-on + sysfs
  group-comma, `/dev/v4l/by-path` camera symlinks. On-demand only — the
  chooser/launcher sudo-start it; never under the UT UI (mir owns the panel).
- `g8-chooser.service` — the boot DM menu (enabled, multi-user).
- `g8-return-to-dm.path` + `g8-return-to-dm.service` — path-activated root
  oneshot: Power-Off → return to the menu (§57.3).
- `g8-usb-host.service` — USB host mode keeper (the car panda enumerates with
  the phone as host; conflicts with UT `usb-moded`).
- `g8-audio-up.service` — speaker bring-up + volume keeper (TFA9872 /
  SEC_MI2S / MultiMedia1).
- `g8-battlog.service` — battery flight recorder (`battery.csv`).
- `g8-clock-restore.service`, `g8-clock-save.service`, `g8-clock-save.timer` —
  poor-man's RTC (scripts in `persistent/`).
- `g8-logind-bind.service` + `g8-logind.conf` — stray power-key guard: the
  unit bind-mounts `g8-logind.conf` (deployed to
  `/userdata/system-data/logind.conf`) over the read-only
  `/etc/systemd/logind.conf`; `HandlePowerKey=ignore`, because the stock
  short-press poweroff otherwise kills this headless car PC on any button
  press (diagnosed 2026-12-18, COMMA_PORT.md §54). Emergency stop remains
  the ~10 s hardware PMIC hold.
- `wlan-on.service` (ships in `wifi/`) — modified stock UT unit.

Post-image bind units (userdata-only — in no image, no `overlay/`; all enabled
via `multi-user.target.wants` on the device; payloads live in `system-data/`
below):

- `deviceinfo-names-fix.service` — bind-mounts `deviceinfo-fix/alphaplus.yaml`
  over the read-only rootfs copy (TM-variant deviceinfo names)
- `etc-systemd-user-bind.service` — bind-mounts `etc-systemd-user/` (greeter
  no-lockscreen + timeout, telephony-handler preload drop-ins) over
  `/etc/systemd/user`
- `lsc-wrapper-hwc2-fix.service` — bind-mounts `lsc-wrapper-fix/`
  (`50-default.conf` + `60-force-hwc2.conf`, MIR_ANDROID_FORCE_HWC2) over
  `/etc/default/lsc-wrapper.d`
- `lxc-android-config-bind.service` — bind-mounts `lxc-android-config` over
  `/var/lib/lxc/android/config` (adds ICU lib mount entries)
- `camera-stack-fix.service` + `vendor-hal-services.service` — **device
  versions** of the image units: ExecStart points into
  `/userdata/system-data/{camera-stack,vendor-hal-fix}/`. The `overlay/` image
  versions point at `/usr/lib/…`, which does not exist on the flashed device —
  the userdata copies win, so the device versions are authoritative here.
- `lightdm.service.d/core-dump.conf` — `LimitCORE=infinity` drop-in (lightdm
  crash debugging)

Masks (unit-level `→ /dev/null` — the boot seeder never touches masks, §57.5):
`lightdm.service` (chooser lifts it for the Ubuntu handoff, re-creates it 2 s
later), `display-manager.service`, `usb-moded.service` (§28),
`bluebinder.service` + `lomiri-location-service.service` (§55 hygiene),
`lxc-android-config-disable-ssh-socket.service` (image-era mask; reproduced
explicitly for parity — provenance unverified, state matched).

Enable:

    systemctl enable g8-chooser.service g8-return-to-dm.path \
      g8-usb-host.service g8-audio-up.service g8-battlog.service \
      g8-clock-restore.service g8-clock-save.timer g8-wifi-watchdog.timer \
      g8-logind-bind.service wlan-on.service deviceinfo-names-fix.service \
      etc-systemd-user-bind.service \
      lsc-wrapper-hwc2-fix.service lxc-android-config-bind.service \
      camera-stack-fix.service vendor-hal-services.service
    # g8-sunny stays DISABLED (chooser-driven); g8-drm-broker,
    # g8-return-to-dm.service and g8-clock-save.service are static/triggered.

### sudoers (root; read-only rootfs — deploy inside the rw window)

- `g8-ut-sudoers` → `/etc/sudoers.d/g8-ut` — legacy phablet rules
  (pre-de-root; kept at parity with the device).
- `g8-sunny-stack-sudoers` → `/etc/sudoers.d/g8-sunny-stack` — narrow
  NOPASSWD for comma's privileged orchestration only (§58/§59):
  `systemctl stop lightdm.service`, `systemctl stop
  vendor-hal-services.service`, `systemctl start g8-drm-broker.service`; the
  chrooted clang-18 invocation + its guarded `/proc` mount (cc-clang).

### `system-data/` → `/userdata/system-data/` (root; bind-mount sources)

The image's ~19 `/etc/*` userdata binds are how `/etc` customization persists
while `/` (system_a) rests read-only. This directory carries the **post-image
additions** to that layer — the payload directories bound by the units above:

- `deviceinfo-fix/alphaplus.yaml` — TM-variant deviceinfo names
- `etc-systemd-user/` — lomiri-full-greeter `no-lockscreen.conf` +
  `timeout.conf`, lomiri-telephony-service-handler `preload.conf`
- `lsc-wrapper-fix/` — `50-default.conf` + `60-force-hwc2.conf`
- `lxc-android-config` — android container config (ICU lib mount entries)
- `camera-stack/` — `camera-stack-start.sh` (SSR containment → ICU overlay →
  subsystem holders → qrtr-ns → camera sequence), `subsys-holder.py`,
  `subsys-holder-modem.py` (modem SSR holder — **not** in the image overlay)
- `vendor-hal-fix/start-vendor-hal.sh` — hwcomposer + display allocator start
- `container-libs/` — `libandroidicu.so` + `libicui18n.so` + `libicuuc.so`
  (~4.7 MB, extracted from the Android vendor image): the ICU libs
  `camera_service` needs. The installer seeds `container-libs/ovl/upper/`
  **once** — `camera-stack-start.sh` mounts the overlayfs but never copies
  into upper (the device's upper dir was seeded manually during bring-up).

`logind.conf` (the `g8-logind-bind` source) deploys separately from `systemd/`.

### `wifi/`

- `g8-wifi-bringup.sh` → `/userdata/g8-work/wifi/` — Qualcomm WLAN stack
  bring-up inside the Android container (IPA fw → QRTR/cnss daemons →
  FW_READY → `echo ON > /dev/wlan` → `iw power_save off`); idempotent
- `g8-wifi-watchdog.sh` → `/userdata/g8-work/wifi/` — keep-alive +
  idle-drop recovery, every 2 min via `g8-wifi-watchdog.timer`: pings the
  default gateway; recovery (bringup + NM autoconnect) is **debounced** —
  3 consecutive failed checks (~4–6 min) — so NM's roaming/reconnect
  transitions don't trigger redundant `nmcli up`s; everything logs to
  `wifi/logs/watchdog.log`. Added 2026-12-21 after the "silent wifi wedge
  after hours of inactivity" diagnosis (27 h journal session, zero wpa
  disconnect events before the manual power-off — a driver/FW wedge NM
  cannot reconnect from; power-save off is enforced here + in the connection
  keyfile: `nmcli connection modify <ssid> 802-11-wireless.powersave 2`)
- `wlan-on.service` → `/etc/systemd/system/` (root) — modified stock UT unit
  (ExecStart → bring-up script, `Wants=lxc-android-config`, 150 s timeout)

### `imu/` → `/userdata/g8-work/imu/`

- `g8_ssc.py` + `g8-ssc-sensord-run.sh` — SSC IMU bridge publishing cereal
  (`g8_ssc` device; the tree's sensord stays pristine and disabled)

### `gps/` → `/userdata/g8-work/gps/`

- `g8gpsd.py` + `g8gpsd-run.sh` — QMI location daemon (the tree's qcomgpsd
  speaks the Quectel AT dialect and cannot drive this modem)
- `g8-qmi-loc` (+ `.c` source) — minimal QMI LOC daemon for the SM8150 modem
  over QRTR; `g8lib/` bundles its prebuilt arm64 deps (libqmi-glib,
  libmbim-glib, libqrtr-glib)

### `usb/` · `audio/` · `audio-dummy/` · `audio-libs/`

- `g8-usb-host.sh` → `/userdata/g8-work/usb/` (run by `g8-usb-host.service`) —
  host-mode keeper + **enumeration watchdog**: the forced-host stack does no
  runtime connect-detection (bench-verified 2026-12-23: the kernel never sees
  a hot-plug; a peripheral→host role transition re-runs init and enumerates
  everything), so the keeper re-triggers that transition when external power
  is present but **no panda (VID 3801)** is enumerated — retrying with
  backoff (60→300 s) until the panda shows up, because one toggle can
  recover only one side of the harness hub (bench-observed). Grace period
  after start; never toggles while the panda is up — hot-plugging the car
  harness no longer needs a reboot. Do **not** replace this with a dwc3
  driver unbind/rebind: that was observed to panic the kernel (2026-12-23).
- `g8-audio-up.sh` → `/userdata/g8-work/audio/` (run by `g8-audio-up.service`)
- `sounddevice.py` — drop-in fake of the `sounddevice` (PortAudio) module
  covering micd/soundd's API surface (opt-in: `G8_AUDIO_DUMMY=1`; the real
  backend is the default since §29)
- `libportaudio.so.2.0.0` — prebuilt arm64 artifact for the audio path
  (soname links `.so.2`/`.so` created at deploy)

### `battlog/` → `/userdata/g8-work/battlog/`

- `g8-battlog.py` — 1 Hz `battery.csv` flight recorder (`g8-battlog.service`)

### `pandad-port/` → `/userdata/g8-work/pandad-port/`

USB-capable pandad (§33/§37): the tree's pandad binary is **SPI-only**
(upstream removed USB support), but the car panda enumerates over USB. AGNOS's
USB support merged onto the tree's sources, built out-of-tree (noble chroot +
clang++ 18): `selfdrive/pandad/` patched sources (`panda_comms.h/.cc` gain
`PandaCommsHandle`/`PandaUsbHandle`, VID `0x3801` / PID `0xddcc`),
`build-pandad.sh`, and the prebuilt `out/pandad` (arm64). The shim prefers
`G8_PANDAD_BIN` = this binary, falling back to the tree `./pandad`.

### `camerad-port/` → `/userdata/g8-work/camerad-port/`

The production camera daemon — §14 wiring: the tree builds **no camerad
binary** on this port, and the tree's `camerad` path is a git-ignored
symlink, `openpilot/system/camerad/camerad` →
`/userdata/g8-work/camerad-port/out/camerad` (created manually on the
reference device; the installer recreates it). Built out-of-tree (noble
chroot + clang, `build-camerad.sh`): patched `system/camerad/` sources (G8
sensor set — IMX363 road-only slot 0, no wide/driver collision; spectra +
qcom2 camera paths), `include/` vendor media headers (`msm_media_info.h`,
`msm_camera.h` — required to build), and `start/stop-camera-hal.sh` (HAL
toggles for manual camerad runs). The launcher's G8 camera envs steer it;
`camera-stack-fix` (above) brings the vendor stack up around it.

### `models/` → `/userdata/g8-work/models/`

Model build/registration tooling — **scripts only**; the heavy artifacts are
gated prerequisites (see *Prerequisites*): `register_bundle.py` (PMV2
catalog bundle → params, so the manager selects the tinygrad runner),
`compile_warp_g8.py` / `repack_pmv2.py` / `prebuild_cache.py` /
`rebaseline_pmv2.py` (compile, repack, prebuild, rebaseline the G8 model
artifacts), `bench_pmv2.py` / `load_test_pmv2.py` / `diag_check.py` /
`diag_check2.py` / `test_cc_shim.py` (bench + diagnostics), `flush_test.c`,
`pmv2_bundle_entry.json` (bundle descriptor). The launcher's
`LD_LIBRARY_PATH` also expects `models/qcomcl/libllvm-qcom.so` — a 36 MB
vendor QCOM OpenCL library, not committed (prerequisite).

### `persistent/` → `/data/g8-persistent/` (root)

- `g8-clock-restore.sh`, `g8-clock-save.sh`, `g8-setclock.sh` — RTC helper
  scripts
- `g8-rtc-deploy.sh` — deploys the clock glue + units (usage:
  `sudo sh g8-rtc-deploy.sh <host_epoch>`)

### `venv-glue/` → `/userdata/g8-work/venv/lib/python3.12/site-packages/`

- `sitecustomize.py` — import-hook loader (meta_path); every hook is
  md5-baseline-guarded and self-disables on tree drift
- `g8_touch_fix.py` + `g8_touch_fix.pth` — OS-side patches: touch polling and
  camera intrinsics are now redundant (in-tree C3/C5); the tinygrad a630
  chip_id relabel CANNOT be in-tree (venv package) and stays here
- `g8_ui_hook.py` + `g8_ui_overlay.pth` — UI overlay redirect; transparent
  since `lg_g8_port` C9 brought the overlay modules in-tree (retire in the
  cleanup phase)

### `docs/` — reference material (not deployed)

The port's record-of-record, versioned with the branch:

- `COMMA_PORT.md` — the full engineering log; the §-numbers cited throughout
  this README (and the installer comments) resolve here
- `PORT-NOTES-820tm.md` — Ubuntu Touch status notes
- `HANDOFF-820tm-UT.md` — base UT flash/bring-up (EDL, images, vendor-hal fixes)
- `chroot-dpkg-manifest.txt` + `chroot-apt-history.txt` + `venv-freeze.txt` —
  ground-truth toolchain manifests behind the prerequisite recipes below

Not in this branch:

- the **pandad shim** — still on the device; a patched copy of a tree file
  whose sole delta (retry-loop sleep) now lives in-tree as `lg_g8_port` C7;
  the device copy self-disables via its md5 guard.
- **`graphics-libs/`** (70 MB glibc Adreno userspace) and **`bin/`** (81 MB uv
  toolchain) — too heavy to bundle; recover per *Prerequisites*.
- **model artifacts** under `models/` on the device — `pmv2_g8.pkl` (93 MB),
  `pmv2_popv2.pkl` (83 MB), `driving_warp_2016x1136_g8.pkl` (9.4 MB),
  `qcomcl/libllvm-qcom.so` (36 MB), `tinymesa-25.2.7.2-*.whl` (39 MB) —
  compiled/vendor artifacts; recover per *Prerequisites*.

## Prerequisites (gated by the installer, not deployed by it)

1. Base UT image flashed from this repo's `main` (EDL/fastboot — see
   `INSTALL.md`); userdata expanded to ext4.
2. **Noble chroot** at `/userdata/chroot` (1.7 GB — the build toolchain,
   clang 18). Recipe, reconstructed from `docs/chroot-apt-history.txt`:
   `debootstrap noble /userdata/chroot http://ports.ubuntu.com/ubuntu-ports`
   (arm64), then repair the dpkg state with a bulk
   `apt-get install --reinstall -y` over the base set (the reference device
   did exactly this), then
   `apt-get install -y clang git libc6-dev libstdc++-13-dev make
   zlib1g-dev libusb-1.0-0-dev binutils` + `apt-get dist-upgrade`; `cc`/`c++`
   resolve to clang via `/etc/alternatives`. The exact final 236-package set:
   `docs/chroot-dpkg-manifest.txt`. Fallback: `scp -a` from a working device.
3. **python3.12 venv** at `/userdata/g8-work/venv` (uv-managed). Recipe:
   uv 0.13.15 (the binary lives at `g8-work/bin/uv`, 81 MB — not committed;
   `pip install uv==0.13.15` or the astral.sh installer),
   `uv venv --python cpython-3.12.13 /userdata/g8-work/venv` (uv fetches the
   interpreter into `g8-work/uv-python/`), then install the tree's
   dependencies (`pyproject.toml` / `uv.lock` in `/userdata/openpilot`) plus
   the pinned tool wheels from `docs/COMMA_PORT.md` §3
   (`comma-deps-bootstrap-icons`, `-imgui`, `-libusb`, `-ncurses`). The exact
   50-package freeze of the working venv: `docs/venv-freeze.txt`.
4. sunnypilot tree `/userdata/openpilot` @ `lg_g8_port`, built (see
   `docs/COMMA_PORT.md` §3 for the `SKIP_TINYGRAD_COMPILE` policy and the
   chroot scons command).
5. `graphics-libs/` at `/userdata/g8-work/graphics-libs` (70 MB glibc Adreno
   userspace) **and** `models/qcomcl/libllvm-qcom.so` (36 MB vendor QCOM
   OpenCL lib — on the launcher's `LD_LIBRARY_PATH`, needed by tinygrad's
   QCOMCL renderer/compiler for modeld_v2) — `scp -a` from a working G8
   (both phones are noble/glibc 2.39 + glib 2.80, same rationale as the
   `g8lib/` recipe).
6. Model artifacts (compiled/vendor, ~256 MB total — not committed):
   `models/pmv2_g8.pkl` (93 MB), `models/pmv2_popv2.pkl` (83 MB),
   `models/driving_warp_2016x1136_g8.pkl` (9.4 MB),
   `models/tinymesa-25.2.7.2-*.whl` (39 MB), and the registered bundle pkl
   under `/userdata/g8-work/dotcomma/media/0/models/` (→ `~/.comma/media`).
   They are compiler outputs, not downloadable: recover by `scp` from a
   working device, then re-register with `models/register_bundle.py` (the
   tooling **is** committed; the artifacts are not).
7. Secrets, stdin-only: WiFi PSK (`--with-wifi SSID`) and SecOCKey
   (`--with-seoc`; §21 discipline — never on disk, never in argv).

## Attribution

- Ported from the sunnypilot-G8 AGNOS fork (MIT; the fork lineage descends
  from sunnypilot/sunnypilot): `imu/g8_ssc.py`, `persistent/*` (clock glue),
  `usb/g8-usb-host.sh`, `audio/g8-audio-up.sh`, `battlog/g8-battlog.py`,
  `gps/g8gpsd.py`, `pandad-port/` (USB comms merge). Per-file headers credit
  the specific fork commits where known. These MIT-derived files are included
  under their MIT origin; this repo is Apache-2.0.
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
- After any device-side change: re-capture (tar the live state) and diff
  against this branch to keep them in sync — the 2026-12-21 re-sync found the
  branch a full day stale relative to the de-root work.
