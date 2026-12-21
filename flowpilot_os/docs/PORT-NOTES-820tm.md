# Ubuntu Touch (Halium 13) on LG G8 ThinQ — LM-G820TM status & fixes

Tested on **LM-G820TM** (T-Mobile variant) with a stock **Android 12** vendor base,
using the `1.0` Halium 13 image (`boot.img` + `ubuntu.img`) from the port's
repo/CI. Everything below was verified on-device over SSH/RNDIS after reboots.

Device repo: https://gitlab.com/linkz-group/lg-g8-alphaplus
GitHub mirror: https://github.com/linkz1201/device-lge-alphaplus
XDA: https://xdaforums.com/t/wip-halium-13-ubuntu-touch-lg-g8-thinq-alphaplus.4810353/
UBports forum: https://forums.ubports.com/topic/12808/

## TL;DR

- Device **boots to a usable UI** (display + touch + shell survive first boot).
- **Telephony service handler starts** and owns its bus name (hybris TLS fix).
- Camera **preview and stills work** (black viewfinder fixed — root cause was a
  linker-namespace hole, not the HAL).
- Phone no longer **runs hot**: a trust-store agent was spinning at ~150% CPU.
- **No lock screen / password prompt** on wake (device-side; not upstreamed).
- Remaining known issues: SLPI (sensors) stays offline (ToF/depth cameras
  unavailable), sporadic SIGPIPE restarts of `minimedia`, 820TM is an
  untested variant (port was developed on 820UM).

## 1. Getting a shell on 820TM

`usb-moded` default mode changed `developer_mode` → `rndis_adb`
(`/etc/usb-moded/10-ubports-defaults.ini`), plus `ADBD_SECURE=0`
(`/etc/default/adbd`), which brings up RNDIS networking + sshd/adb.
Host connects over USB RNDIS (`10.42.0.1`); root over ssh.

## 2. Boot / UI / session bring-up (display dead, "unresponsive UI")

Before these fixes the panel stayed dark or the shell was killed mid-load:

1. **Vendor HALs never started** — the Halium LXC container never fires Android
   init's `class hal` triggers, so `vendor.hwcomposer-2-4` and
   `vendor.qti.hardware.display.allocator` never run: no DRM master (display
   dead) and the graphics stack polls the allocator forever, so the system
   compositor never signals lightdm ready (crash-loop). Fix: a oneshot unit
   waits for container init, then `setprop ctl.start` on both services through
   the shared `/dev/__properties__` (host→container), with an `lxc-attach`
   fallback and verification.
2. **HWC2 path** — `MIR_ANDROID_FORCE_HWC2=1` for the Lomiri system compositor
   (`/etc/default/lsc-wrapper.d/60-force-hwc2.conf`): the default path fails
   to grab DRM master on this vendor.
3. **Shell killed mid-load** — lomiri sends `READY=1` only when its Qt event
   loop starts; first-boot init (QML/icon caches, setup wizard) takes
   ~4–4.5 min on this device, past the stock 120 s `TimeoutStartSec`, so
   systemd killed the shell mid-load (the "UI never comes up" symptom). Fix:
   `TimeoutStartSec=600` drop-in for `lomiri-full-greeter.service`.
4. **Read-only rootfs workarounds** (device-only, not upstreamed): the flashed
   image's rootfs is read-only unless `/.writable_image` exists; lightdm had
   no display manager enabled; the `phablet` user didn't exist. On-device these
   were patched via bind units from `/userdata` (`etc-systemd-user-bind`,
   `lsc-wrapper-hwc2-fix`, `deviceinfo-names-fix`, `lxc-android-config-bind`);
   in a built image they belong in the overlay as plain files.
5. **Device info names** — `alphaplus.yaml` now lists the `alphalm` /
   `LM-G820` / `LM-G820TM` variants so the T-Mobile unit matches.
6. **Telephony service handler** — the hybris linker shim (`linker/q.so`)
   fails to `dlopen` at runtime ("cannot allocate memory in static TLS
   block"; Qt already consumed the TLS surplus), so
   `lomiri-telephony-service-handler` never loaded and never acquired
   `com.lomiri.TelephonyServiceHandler`. A user-unit drop-in with
   `Environment=LD_PRELOAD=…/libhybris/linker/q.so` claims the static TLS
   early; the handler now starts and owns its bus name.

Result: vendor HALs up ~3 s into boot, compositor ready, first boot completes
with zero manual intervention, touch usable.

## 3. Camera registration (7 devices)

The Halium camera stack needs, in order:

1. **SSR containment** — `restart_level=related` on `subsys0/1/2/5`
   (`/sys/bus/msm_subsys/devices/subsys*/restart_level`) so a co-processor
   crash takes down one subsystem instead of rebooting the phone.
2. **ICU overlay** — `camera_service` needs `libandroidicu/libicuuc/libicui18n`,
   which the Halium system image does not ship. A runtime overlayfs on
   `/android/system/lib64` (upper layer on `/userdata`) supplies them.
3. **Subsystem holders** — a small daemon re-opens `/dev/subsys_*` to keep
   `adsp`, `slpi`, `cdsp` ONLINE (`subsys-holder.py`).
4. **QRTR name service** — the vendor's `/vendor/bin/qrtr-ns -f` must hold the
   QRTR CTRL node; without it the provider's `NEW_LOOKUP` hangs forever and no
   camera devices are ever enumerated.
5. **Start sequence** — `stop minimedia; stop camera_service; stop
   vendor.camera-provider-2-4; start provider; start camera_service; start
   minimedia` (the port's `camera-provider-fix` recipe).

With those, `dumpsys media.camera` reports **7 camera devices** and
`media.camera`/provider are running.

## 4. Black viewfinder — root cause and fix

Symptom: camera opens, CamX streams, but the viewfinder is black and
`minimediaservice` dies with:

```
Abort message: 'gralloc-mapper is missing'   (SIGABRT in C3Dev-0-ReqQueu)
```

Cause: the boot-generated `/linkerconfig/ld.config.txt` defines only a
`[system]` namespace and its `permitted.paths` do **not** include
`/vendor/${LIB}` or `/vendor/${LIB}/hw`. The passthrough gralloc mapper
(`/vendor/lib64/hw/android.hardware.graphics.mapper@4.0-impl-qti-display.so`)
therefore cannot be `dlopen`'d by system processes, and the first preview
buffer dequeue aborts the media service.

Fix (boot-time, idempotent): insert into the `[system]` section

```
namespace.default.search.paths    += /vendor/${LIB}
namespace.default.search.paths    += /vendor/${LIB}/hw
namespace.default.permitted.paths += /vendor/${LIB}
namespace.default.permitted.paths += /vendor/${LIB}/hw
```

then restart `minimedia`/`camera_service`. Verified: mapper resolves fully,
`configure_streams` → `StreamOn` → `FIRST_PREVIEW`, 3A/AF running, and the
viewfinder shows a live image (frame-diff confirmed streaming).

## 5. Phone runs hot — trust-store agent spin

`trust-stored-skeleton --for-service CameraService` was burning ~155% CPU
(two threads), holding SoC temperature around 75 °C. `strace` showed an
infinite loop: `recvfrom(11) = 0` (EOF) on its connection to
`/dev/socket/camera_service/camera_service_to_trust` (listener:
`minimediaservice`), ~4 800 iterations/s. The connection drops whenever
`minimedia` restarts — which it does sporadically on its own (SIGPIPE), so
the spin starts minutes after boot and never recovers.

GPU was never involved (`gpu_load` 11%, 257 MHz).

Fix: the camera does **not** need that agent on this port — with it stopped,
the app still connects (`Camera ID: 0`), CamX streams and the preview renders.
So `cameraservice-trust-stored.service` is masked in the phablet user session.
After the fix: CPU ~95% idle, load ~0.6, CPU temperature back to ~55 °C.

Caveat: camera *permission/trust prompts* for third-party apps no longer come
from that daemon. Unmask to restore if any app misbehaves around camera access.

## 6. No lock screen / password prompt (device-side)

The session runs Lomiri in greeter mode, which shows a lock screen and asks
for the `phablet` password on wake. `Shell.qml` only swaps in the no-op
`Greeter/ShimGreeter.qml` when the mode is exactly `"shell"`:

```qml
if (shell.mode != "shell") { ... integratedGreeter ... }
return Qt.createComponent(Qt.resolvedUrl("Greeter/ShimGreeter.qml"));
```

Fix: drop-in `/etc/systemd/user/lomiri-full-greeter.service.d/no-lockscreen.conf`
running `/usr/libexec/lomiri-systemd-wrapper --mode=shell`.
(`--mode=full-shell` is NOT enough: it still loads the real greeter, and
`Greeter.qml`'s `forceShow()` resets `forcedUnlock`.)
Verified across reboots: no greeter/PAM lock events on blank→wake, apps come
up directly. This one is kept on the device only and is **not** part of the
upstream PR.

## 7. How to apply

Upstreamed (branch `820tm-fixes`, PR against `linkz1201/device-lge-alphaplus`)
under `overlay/system/`:

- `etc/systemd/system/camera-stack-fix.service`
- `usr/lib/camera-stack/{camera-stack-start.sh,subsys-holder.py}`
- `etc/systemd/user/cameraservice-trust-stored.service` → `/dev/null` (mask)
- `etc/systemd/system/vendor-hal-services.service`
- `usr/lib/vendor-hal-fix/start-vendor-hal.sh`
- `etc/default/lsc-wrapper.d/60-force-hwc2.conf`
- `etc/systemd/user/lomiri-full-greeter.service.d/timeout.conf`
- `etc/systemd/user/lomiri-telephony-service-handler.service.d/preload.conf`
- `etc/deviceinfo/devices/alphaplus.yaml` (TM variant names)

The ICU overlay's upper layer must contain `libandroidicu.so`, `libicuuc.so`,
`libicui18n.so`; the script copies them from
`/userdata/system-data/container-libs/icu-src/` if present (extract them from
the stock Android vendor image's `/system/lib64` if needed) — they are not
shipped in the repo.

Manual application on an existing install: create the same files under `/etc`
and `/usr/lib`, `systemctl daemon-reload`, `systemctl --user daemon-reload`,
enable `camera-stack-fix.service` and `vendor-hal-services.service`, then
reboot.

Device-only tweaks kept on the phone and deliberately **not** upstreamed:
`lightdm.service.d/core-dump.conf` (`LimitCORE=infinity`, debug aid for
catching lightdm/lomiri crashes), `ssh/sshd_config.d/00-bootaccess.conf`
(password/root login enabled for recovery access — security-sensitive, never
ship as a default), and the `/etc/writable/localtime` timezone symlink.

## 8. Verification summary

- Boots to usable UI: vendor HALs ~3 s into boot, compositor ready, first
  boot completes unattended, touch works.
- 7 camera devices; app preview + still capture live (frame-diff).
- No `gralloc-mapper is missing` / SIGABRT in crash buffer after fixes.
- Trust agent absent; CPU ~95% idle; CPU temp ~55 °C (was ~75 °C).
- Blank→wake produces no greeter/PAM events; apps launch directly.
- `lomiri-telephony-service-handler` active and owns
  `com.lomiri.TelephonyServiceHandler`.
- All of the above re-verified after full reboots.

## 9. Known issues / leftovers

- `slpi` (subsys2) stays OFFLINE ("Error ready timed out"); NCS/ToF sensor
  probes fail (`qmi error (-2)`). Main/rear/front cameras unaffected.
- `minimedia`/provider occasionally restart on SIGPIPE (observed at ~+146 s
  after boot and once mid-session). With the trust agent masked this no
  longer causes heat; camera recovers on next open.
- `v4l-subdev13` (`cam-sensor-driver`, index 4) probe fails — 5th/ToF sensor,
  non-fatal.
- 820TM is explicitly on the port's untested list; vendor base is stock
  Android 12 T-Mobile (vs 820UM known-good config).
