# Power Baseline — UT vs AGNOS (2026-12-23)

Matched bench measurements with both LG G8 units unplugged (`usb=0`), screens
blank (`panel0-backlight=0`, `bl_power=4`), no panda attached, same WiFi LAN,
SSH access active, and no user interaction during sampling. Values are taken
from `batt_sampler.py` (5 s polls, 180–240 s runs) run simultaneously on both
phones.

## Current baseline state

### Ubuntu Touch (192.168.1.249) — "bare UT"

Stopped / inactive:

- Sunnypilot stack: `g8-sunny.service`
- All custom `g8-*` runtime units: `g8-usb-host`, `g8-audio-up`, `g8-drm-broker`,
  `g8-battlog`, `g8-wifi-watchdog.timer`, `g8-clock-save.timer`,
  `g8-return-to-dm.path`, `g8-chooser`, `g8-clock-restore`, `g8-logind-bind`
- UI/session: `lightdm.service` masked, phablet session / Lomiri /
  `lomiri-system-compositor` and all UT UI apps stopped
- No processes under `/userdata/g8-work` or `/userdata/openpilot`

Kept running (UT base plumbing):

- Android LXC container (`lxc-android-config`), camera-stack bring-up,
  `vendor-hal-services`
- `wlan-on` / NetworkManager / SSH / `repowerd` / `ofono`
- Screen blank, USB role `peripheral`, `sched_boost=1`
- Nothing disabled or deleted; reboot restores the chooser/normal behavior.

### AGNOS (192.168.1.161) — "stripped AGNOS"

Stopped / inactive:

- `g8-openpilot`
- Sunny-related: `g8-openpilot-patches`, `g8-seed-sunnypilot`,
  `g8-brightness-patches`, `g8-sensor-stack`, `g8-sscrpcd`, `g8-magic`
- Panda/USB: `g8-usb-host`
- Helpers/loggers: `g8-battlog`, `g8-kmsg-capture`, `g8-kmsg-log`,
  `g8-rescue-console`, `g8-wifi-adb` + `adbd.service`
- USB role set to `peripheral` (matches UT)

Kept running (AGNOS base WLAN/hardware plumbing):

- `g8-init`, `g8-icp-firmware-path`, `g8-modem-prereq`
- Donor WLAN/QRTR chain: `g8-lg-cnss`, `g8-lg-ipa-init`,
  `g8-lg-pd-mapper`, `g8-lg-pm-proxy`, `g8-lg-pm`, `g8-lg-qcwlan-on`,
  `g8-lg-qrtr`, `g8-lg-tftp`, `g8-lg-vsm`, `g8-lg-wifi-layout`
- `g8-clock-restore`, `g8-time-sync`
- NetworkManager, SSH, kernel/systemd
- Screen blank; nothing disabled or deleted; reboot restores all units.

## Matched bare baseline (12:38–12:42, 240 s simultaneous run)

| Metric | UT bare | AGNOS stripped |
|---|---:|---:|
| Current mean | −176.1 mA | −173.3 mA |
| Current median | −174.3 mA | −170.9 mA |
| Current range | −171.4 … −188.0 mA | −168.9 … −267.6 mA (one transient) |
| Avg voltage | 4.051 V | 3.725 V |
| **Mean power** | **713 mW** | **645 mW** |
| Battery | 84% → 84% | 31% → 31% |
| CPU busy ticks / 5 s | ~14–19 | ~2–8 |
| Skin / battery temp | 28.3 / 27.5 °C | 28.9 / 28.2 °C |
| Total CPU busy | 0.4% | 0.2% |
| Sample results | n=47 | n=47 |

### Earlier reference points (same day)

- 12:29 matched run: UT bare **713 mW** (−175.6 mA @ 4.064 V); AGNOS with only
  `g8-openpilot` stopped (all g8 helpers still running) **1012 mW** (−272.8 mA @
  3.711 V). Stopping AGNOS sunny/helper services reduced AGNOS by ~367 mW.
- 11:06 matched run with full sunnypilot stacks and UI running: UT **1507 mW**
  (−363.4 mA @ 4.147 V) vs AGNOS **1078 mW** (−286.5 mA @ 3.762 V).
  The UT sunnypilot stack/UI was the extra draw (~700–800 mW over bare UT),
  not the base Ubuntu Touch OS.

### Baseline CPU consumers (5 s samples, probe excluded)

- **UT bare:** `/init second_stage` ~0.6%, `logd` ~0.4%,
  `hwservicemanager` ~0.2%, `NetworkManager` ~0.2%, `dbus-daemon` ~0.2%,
  plus kernel workers; total busy ~0.4–0.5%.
- **AGNOS stripped:** no non-kernel userspace consumer above 0.05%; total busy
  ~0.2%. Before stripping, `g8-battlog.py` was ~3.7% of one core and
  `g8-usb-host.sh` ~1.0%.

## Caveats

- Battery SoC differs (UT ~84%, AGNOS ~31%), so voltages differ (4.05 V vs
  3.73 V). Current is nearly equal, but mW comparison is the fairer metric.
- Battery current drifts over time and with battery level; single snapshots are
  unreliable. Use simultaneous matched runs of ≥3 min.
- UT keeps the Android LXC container as required base plumbing; AGNOS has no
  LXC container. UT shows higher IRQ rate (~900 vs ~230 per 5 s at baseline)
  and somewhat higher CPU busy, but not higher current.
- CPU percentages are "one core = 100%"; aggregate busy is across all CPUs.

## Staged bring-up log

Measurement protocol per stage: settle ~10 s after unit start, verify WiFi/SSH
and unit health, then run simultaneous 180 s `batt_sampler.py` samples on both
phones. Append stage result immediately.

| Stage | AGNOS started | UT started | Result | Notes |
|---|---|---|---|---|
| 0 | none (baseline) | none (baseline) | UT 713 mW / AGNOS 645 mW | 240 s matched baseline |
| 1 | `g8-battlog`, `g8-kmsg-capture`, `g8-kmsg-log` | `g8-battlog` | UT **733 mW** / AGNOS **670 mW** | 180 s; both +20–25 mW over baseline; WiFi/SSH stayed up |
| 2 | `g8-usb-host`, `g8-magic` | `g8-usb-host`, `g8-audio-up`, `g8-drm-broker` | UT **1308 mW** / AGNOS **960 mW** | 180 s; both +290–575 mW over stage 1; both USB host; UT backlight kept off (bl=0,4) |
| 3 | `g8-sensor-stack`, `g8-sscrpcd` | `g8_ssc.py` (manual) | UT **1340 mW** / AGNOS **945 mW** | 180 s; UT +32 mW (IMU bridge); AGNOS unchanged (−15 mW noise) |
| 4 | `g8-seed-sunnypilot`, `g8-openpilot-patches`, `g8-brightness-patches` | `g8gpsd` + `g8-qmi-loc` (manual) | UT **1346 mW** / AGNOS **965 mW** | 180 s; UT +6 mW (GPS helpers); AGNOS +20 mW noise; QMI LOC opened |
| 5 | `g8-openpilot` | `g8-sunny` | UT **1542 mW** / AGNOS **1047 mW** | 180 s; full stacks up; UT +196 mW, AGNOS +82 mW over stage 4 |

### Stage 1 — Loggers/keepers (12:48–12:51)

Started: AGNOS `g8-battlog`, `g8-kmsg-capture`, `g8-kmsg-log`; UT
`g8-battlog`. WiFi/SSH verified up before sampling.

| Metric | UT | AGNOS |
|---|---:|---:|
| Current mean | −181.4 mA | −180.1 mA |
| Current median | −178.7 mA | −172.4 mA |
| Current range | −172.4 … −202.6 mA | −169.4 … −299.3 mA (transient) |
| Avg voltage | 4.039 V | 3.720 V |
| **Mean power** | **733 mW** (+20) | **670 mW** (+25) |
| Battery | 83% → 83% | 30% → 30% |
| Skin temp | 28.4 °C | 28.5 °C |

### Stage 2 — USB/display/audio helpers (12:52–12:59)

Started: AGNOS `g8-usb-host`, `g8-magic`; UT `g8-usb-host`, `g8-audio-up`,
`g8-drm-broker`. Both USB roles became `host`. WiFi/SSH stayed up.

Protocol note: UT `g8-drm-broker` (`magic.py`) deliberately drives the
backlight on and re-writes brightness for ~2 min. The first pass therefore had
UT screen lit (`bl=136,0`); after the loop ended, brightness/bl_power were set
back to `0,4` (off) and the stage was re-measured. The result was unchanged
(1308 vs 1309 mW), so the extra UT draw is not the backlight level; it is from
the display modeset/audio/USB-host group (not isolated further here).

| Metric | UT | AGNOS |
|---|---:|---:|
| Current mean | −330.4 mA | −259.6 mA |
| Current median | −324.2 mA | −252.4 mA |
| Current range | −249.5 … −402.8 mA | −247.6 … −371.6 mA |
| Avg voltage | 3.960 V | 3.697 V |
| **Mean power** | **1308 mW** (+575) | **960 mW** (+290) |
| Battery | 82% → 82% | 30% → 29% |
| Skin / battery temp | 29.4 / 28.7 °C | 28.5 / 28.0 °C |
| Screen at sample | `bl=0,4` (off) | `bl=0,0` (off) |

### Stage 3 — Sensor stack (12:59–13:02)

Started: AGNOS `g8-sensor-stack`, `g8-sscrpcd`; UT manual
`g8-ssc-sensord-run.sh` (`g8_ssc.py`, same invocation as launcher). WiFi/SSH
stayed up.

| Metric | UT | AGNOS |
|---|---:|---:|
| Current mean | −339.2 mA | −255.8 mA |
| Current median | −335.0 mA | −252.9 mA |
| Current range | −270.5 … −407.7 mA | −248.0 … −272.5 mA |
| Avg voltage | 3.949 V | 3.695 V |
| **Mean power** | **1340 mW** (+32) | **945 mW** (−15) |
| Battery | 82% → 81% | 29% → 28% |
| Skin / battery temp | 30.0 / 29.2 °C | 28.7 / 28.0 °C |

### Stage 4 — GPS + sunny prep (13:03–13:06)

Started: AGNOS oneshot prep `g8-seed-sunnypilot`, `g8-openpilot-patches`,
`g8-brightness-patches`; UT manual `g8gpsd-run.sh` (`g8gpsd.py` +
`g8-qmi-loc`, QMI device open / LOC client allocated). WiFi/SSH stayed up.

| Metric | UT | AGNOS |
|---|---:|---:|
| Current mean | −341.6 mA | −261.6 mA |
| Current median | −339.8 mA | −252.9 mA |
| Current range | −264.2 … −391.1 mA | −248.5 … −359.4 mA |
| Avg voltage | 3.941 V | 3.691 V |
| **Mean power** | **1346 mW** (+6) | **965 mW** (+20) |
| Battery | 81% → 81% | 28% → 28% |
| Skin / battery temp | 30.3 / 29.5 °C | 28.8 / 28.2 °C |

### Stage 5 — Full sunny stack (13:06–13:10)

Started: AGNOS `g8-openpilot.service`; UT `g8-sunny.service` (manager, UI,
pandad, mapd, sunnylink). Both reached `active`, WiFi/SSH stayed up, screen
remained blank (`bl=0,4` on both at result time). Sampling began ~25 s after
start, so startup transients may still be included in the 180 s average.

| Metric | UT | AGNOS |
|---|---:|---:|
| Current mean | −394.3 mA | −284.6 mA |
| Current median | −382.8 mA | −277.3 mA |
| Current range | −313.0 … −550.8 mA | −263.2 … −387.2 mA |
| Avg voltage | 3.911 V | 3.681 V |
| **Mean power** | **1542 mW** (+196) | **1047 mW** (+82) |
| Battery | 80% → 79% | 28% → 27% |
| Skin / battery temp | 31.1 / 30.2 °C | 29.2 / 28.7 °C |

## Summary of staged bring-up

| Stage | UT mW | Δ UT | AGNOS mW | Δ AGNOS | UT−AGNOS |
|---|---:|---:|---:|---:|---:|
| 0 Bare baseline | 713 | — | 645 | — | +68 |
| 1 Loggers/keepers | 733 | +20 | 670 | +25 | +63 |
| 2 USB/display/audio helpers | 1308 | +575 | 960 | +290 | +348 |
| 3 Sensor stack | 1340 | +32 | 945 | −15 | +395 |
| 4 GPS + sunny prep | 1346 | +6 | 965 | +20 | +381 |
| 5 Full sunny stack | 1542 | +196 | 1047 | +82 | +495 |

Observations:

- Bare baselines are close (~68 mW apart, both ~0.65–0.71 W).
- The largest divergence appears at **stage 2** (UT `g8-drm-broker`/
  `g8-audio-up`/`g8-usb-host` vs AGNOS `g8-magic`/`g8-usb-host`): UT adds
  ~575 mW vs AGNOS ~290 mW. Re-measuring UT with backlight forced off did not
  change it, so this is not backlight brightness; it is likely panel modeset /
  audio amp / host-mode differences, not yet isolated further.
- UT sensor + GPS helpers add ~38 mW; AGNOS sensor/prep helpers are within
  noise (~+5 mW net).
- Full sunny stack adds ~196 mW on UT and ~82 mW on AGNOS over their stage-4
  states; total stack overhead from bare is ~829 mW UT vs ~402 mW AGNOS.
- The gap at full stack (~495 mW) is roughly the stage-2 helper gap (~348 mW)
  plus the sunny-stack delta (~114 mW) and baseline/sensor noise.

## Stage 2 drill-down (13:30–13:50)

Both phones were returned to the stage-1 baseline: only loggers active (`UT:
g8-battlog`; `AGNOS: g8-battlog`, `g8-kmsg-capture`, `g8-kmsg-log`), all
sunny/helper services stopped, WiFi/SSH up, screen off, USB role `peripheral`.
Then stage-2 services were added one at a time with a 180 s simultaneous
matched sample after each addition.

Protocol note: the UT baseline re-run measured ~1006 mW vs the original
stage-1 733 mW. After `g8-drm-broker` had been started once earlier, its DRM
modeset leaves the panel/display pipeline partly powered even after the unit
stops and backlight is forced off (`bl=0,4`) — a ~270 mW hysteresis. The
additive deltas below are still valid for ranking services; the pristine total
display effect is ~575–620 mW (hysteresis + `g8-drm-broker` incremental).

| Sub-step | Change | UT mW | Δ UT | AGNOS mW | Δ AGNOS |
|---|---|---:|---:|---:|---:|
| Base | loggers only | 1006 | — | 664 | — |
| 2A | `g8-usb-host` on both | 993 | −13 | 623 | −41 |
| 2B | UT `g8-audio-up`; AGNOS `g8-magic` | 983 | −10 | 962 | +339 |
| 2C | UT `g8-drm-broker`; AGNOS control | 1307 | +324 | 990 | +28 |

Details:

- **2A (`g8-usb-host`, both):** UT 993 mW (−13), AGNOS 623 mW (−41); both USB
  modes became `host` and WiFi stayed up. Effect is within run-to-run drift —
  USB host mode alone is not a material contributor.
- **2B (UT `g8-audio-up` / AGNOS `g8-magic`):** UT 983 mW (−10 vs 2A) — audio
  keeper has no measurable impact. AGNOS 962 mW (+339 vs 2A) — **`g8-magic` is
  the dominant stage-2 service on AGNOS**. Screen stayed `bl=0,0` (off).
- **2C (UT `g8-drm-broker`, AGNOS control):** after the broker's 2-min
  brightness loop, backlight was forced off (`bl=0,4`) and sampled: UT
  **1307 mW (+324 vs 2B)**, while AGNOS control drifted +28 mW. **`g8-drm-broker`
  is the dominant stage-2 service on UT** (incremental ~324 mW on top of the
  already-powered panel state; ~575–620 mW total display effect from pristine).
  First 2C attempt hit a transient SSH timeout before sampling; the successful
  rerun is recorded above.
- Both phones' WiFi/SSH stayed up; no other processes were added.

**Conclusion:** Stage 2's impact is almost entirely the DRM/display broker:
`g8-drm-broker` on UT (+~324 mW incremental / ~575–620 mW total) and
`g8-magic` on AGNOS (+~339 mW). `g8-usb-host` and `g8-audio-up` are within
noise. The UT-vs-AGNOS stage-2 gap is therefore not audio/USB; it is the UT
DRM broker + panel modeset path and residual panel power.

### Correction: no broker-stop residual on a clean session (14:00–14:30)

Follow-up tests (before and after a UT reboot) did **not** reproduce the
~270 mW "residual" attributed to `g8-drm-broker`:

- Original UT broker start→stop, clean session: 765 mW → 736 mW (no residual).
- AGNOS-style broker start→stop: 787 mW → 746 mW (no residual).
- The earlier 1006 mW "stage-1 base" in the drill-down was therefore likely
  left over from the full sunny/UI session, not a permanent modeset side
  effect. The additive 2A/2B/2C deltas remain valid for **ranking** services,
  but the "~575–620 mW pristine display effect" figure is not confirmed.

### Cold AGNOS-style bootstrap test (14:21–14:30)

Deployed the AGNOS `magic.py` (+ `chmod 0666 /tmp/drmfd.sock`) and the older
234-line `g8_drm_bootstrap.py` to UT, then rebooted so the broker would run
from a cold boot. Result:

- Boot reported `continuous splash status:1`; broker modeset PASS and socket
  created `srw-rw-rw-`.
- `g8-sunny` auto-started and the UI ran (`openpilot.selfdrive.ui` ~70% CPU).
- dmesg shows the backlight was actually programmed without the UT
  LP-recovery/CRTC power-cycle sequence: `BR:237 BL:655`, then `BR:182 BL:356`.
- Full-stack 180 s sample: **1220 mW** (cap 66%, 3.80 V, `bl=0,4`). Not
  directly comparable to stage 5 (1542 mW at cap 80%, 3.91 V) because battery
  state/voltage differ.
- After stopping `g8-sunny` + `g8-drm-broker` and forcing `bl=0,4`, the
  residual sample was **704 mW** with `g8-audio-up`/`g8-usb-host` still active
  — i.e. no broker-stop residual with the AGNOS-style bootstrap.

Caveat: this reboot reported `continuous splash status:1`, so it did **not**
reproduce the original `status:0` deferred-backlight condition. AGNOS-style
appears sufficient when the splash/latch is already enabled; a `status:0`
boot may still need the LP-recovery path. Recommended adoption shape: use the
AGNOS-style simple modeset, but keep a conditional LP-recovery fallback that
runs only when dmesg/sysfs still shows `differed (not allow)` / `status:0`.

UT was restored to the original `magic.py`/`g8_drm_bootstrap.py` (md5s match
the backup in `/userdata/g8-work/runtime/backup-power-exp/`) and left at
baseline: `g8-sunny`/`g8-drm-broker` stopped, `g8-battlog`/`g8-audio-up`/
`g8-usb-host` active, `bl=0,4`, USB `host`, WiFi/SSH up. No repo files were
changed by this test.

### Hybrid adoption: `G8_BL_GATE_V1` (14:45–14:59)

Implemented and deployed the hybrid in `runtime/g8_drm_bootstrap.py`: AGNOS-
style simple modeset always; `G8_LP_RECOVER_V1` recovery now runs only when
the last dmesg `continuous splash status` line reads 0 (or is missing) — the
documented deferred-backlight condition. `magic.py` unchanged. Deployed md5
`58e9e6a0f1ca9f84511f4523f00ed552` to `/userdata/g8-work/runtime/`.

Verified both gate paths:

- **Recover path** (broker started on a blanked panel): the modeset's own host
  re-init reports `status:0`, gate runs recovery (old behavior); lamp lit
  (`BR:136 BL:186`), UI rendered.
- **Skip path** (reboot, splash on at boot): `G8_BL_GATE_V1 skip: continuous
  splash on, allow_bl_update latched`; broker brightness write accepted with
  no recovery at all (`BR:136 BL:186` at 36.08 s); `g8-sunny` auto-started,
  UI ran (~52–71% CPU).

180 s samples (full stack / after stopping sunny+broker with `bl=0,4`):

| Variant | Full stack mW | Residual mW | Battery / V at sample |
|---|---:|---:|---|
| Hybrid, recover path | 1208 | 716 | 64→63%, 3.777 V |
| Hybrid, skip path | 1231 | 716 | 63→62%, 3.763 V |
| AGNOS-style, no recovery | 1220 | 704 | 66%, 3.800 V |

All three within run-to-run noise: the gate costs nothing measurable, and
stopping the broker leaves no residual on any variant. Context: UT full stack
(~1.21–1.23 W at cap 62–66%) vs AGNOS stage 5 (1047 mW at cap 27–28%) still
shows the broader UT-vs-AGNOS gap (~+180 mW), consistent with the baseline
gap (~+70–120 mW) rather than the broker; that gap was not addressed by this
change.

Device left at baseline after the test: `g8-sunny`/`g8-drm-broker` stopped,
`g8-battlog`/`g8-audio-up`/`g8-usb-host` active, `bl=0,4`, WiFi/SSH up. The
hybrid `g8_drm_bootstrap.py` stays deployed; `magic.py` is the original.

### Android LXC / boot-hal crash-loop probe (15:07–15:20) — W3 ABORTED, phone froze

Goal: attribute the UT-vs-AGNOS gap to the Android LXC container and its
`vendor.boot-hal-1-1` crash loop (init restarts it at ~1 Hz forever).

- **Cause identified (read-only):** the QTI BootControl HAL
  (`/vendor/bin/hw/android.hardware.boot@1.1-service`) fails at init —
  logcat: `[libfs_mgr]ReadDefaultFstab(): failed to find device default fstab`,
  `Could not read merge status: failed to find /misc partition`,
  `Could not initialize BootControl module` → exit status 1 → init restarts at
  1 Hz (measured 60 cycles/60 s). The UT container has no `/misc`/fstab for
  libfs_mgr, so it can never succeed as-is.
- **W1** (LXC up, loop active), 180 s matched: UT **704 mW** vs AGNOS
  **667 mW** (+37; AGNOS at cap 14–15%).
- **W2 invalid:** `setprop ctl.stop vendor.boot-hal-1-1` inside the container
  does **not** stop it (init ignores ctl.stop while the service is in
  `restarting` state; plain `stop` via lxc-attach is not a binary). Loop kept
  running during the window (707 mW ≈ W1). No remote surgical stop exists
  without container-level changes.
- **W3 ABORTED — phone froze:** `systemctl stop lxc-android-config.service`
  (ExecStop = `lxc-stop -n android -k`) killed the link. Journal's last
  entries 15:15:08 (teardown sudo session closed), then silence; ping/SSH dead
  for 5+ min, "no route to host"; pstore empty; required a physical power
  cycle. This looks like a host hang in/after container teardown. **Do not
  retry stopping the LXC on this port.**
- **Loop cost measured safely instead:** container init (pid in
  `/lxc.payload.android`) 40 ticks/60 s = **0.4% of one core** (~6.7 ms per
  cycle); logd 4 ticks/60 s. Total ≈ well under 1% of one core (tens of mW).
  Not worth fixing at the risk demonstrated by W3; permanent-fix options if
  ever wanted (need separate approval): container init override/mask of the
  service, or supplying `/misc`+fstab into the container so the HAL
  initializes.
- After the power cycle the phone booted normally: LXC active, hybrid gate on
  its skip path (`G8_BL_GATE_V1 skip`), boot-hal loop running, WiFi connected.






