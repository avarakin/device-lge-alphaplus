# HANDOFF — LG G8 LM-G820TM (T-Mobile) → Ubuntu Touch bring-up
_Session of 2026-12-12/13. Read this fully before acting._

## 1. The device

| | |
|---|---|
| model | **LM-G820TM** (LG G8 ThinQ, T-Mobile US), serial `LMG820TM3955c4e0` |
| platform | SM8150 (msmnile), vendor product `alphalm_lao_com.TMO_US`, codename family **alphaplus/alphalm** — same family as the FlowPilot G8 (skill: `lg-g8-flowpilot`) |
| bootloader | **UNLOCKED** (done tonight), stock ABL restored, active slot **_a** |
| current OS | **Ubuntu Touch (Halium 13) on slot A** — boots to network but **display dead (LG logo)** |
| slot B | **untouched stock T-Mobile A12** (boot_b/system_b/vendor_b/...) = fallback |
| userdata | reformatted: 4 GB plain ext4 at partition start (rest of 100 GB untouched) |

⚠️ Treating this as single-OS now: if stock Android (slot B) ever boots against UT's userdata it may reformat it.

## 2. Backups (all verified, DO NOT LOSE)

- `~/Projects/lg-g8-flowpilot/31-g820tm/` — pre-UT: `abl_a/b.img` (1 MiB each, sha `a1df01…`), `boot_a/b.img`, `vbmeta_a/b.img`, `misc-orig.bin` (was all zeros), `SHA256SUMS.txt`, `tmobile-files/` (V50 eng ABL `V500ES_abl_a.img`, 20D Magisk boot, TWRP files).
- `~/Projects/lg-g8-ubuntu/backup-820tm/` — **full EDL backup, 105 partitions, 17.7 GiB, 0 failures** (everything except userdata): both slots' system/vendor/product/OP/carrier/els, full boot chain, **persist, modemst1/2, fsg, fsc, sid_a/b, secdata, devinfo, dip, frp** (IMEI/calibration — unrecoverable if lost). `SHA256SUMS.txt`, `gpt-dump.txt`, `partlist.txt` inside.
- UT images: `~/Projects/lg-g8-ubuntu/ut-images/{boot.img, ubuntu.img, ubuntu.img.zst, userdata-ext4-4g.img}` (release `1.0` CI artifacts from GitLab job 18555464508).
- Device repo clone: `~/Projects/lg-g8-ubuntu/lg-g8-alphaplus/` (main @ `8305a9f`).

## 3. What was done tonight (timeline)

1. **Bootloader unlock** — EDL → engineering ABL (`02-unlock/abl-engineering.bin`) to both abl slots → fastboot (`18d1:d00d`) → `fastboot oem unlock` (confirmed on-device; OEM-unlock toggle was already ON) → original ABLs flashed back → stock boots, touch works. **No fastboot anymore** (stock ABL hides it).
2. **Full EDL backup** (see §2) via `backup-820tm.sh`.
3. **Port research** — Ubuntu Touch 24.04 (noble-based; openssh 9.6p1) / Halium 13 / kernel 4.14.355 by **linkz1201**:
   - Device repo: https://gitlab.com/linkz-group/lg-g8-alphaplus (INSTALL.md, overlays, CI)
   - Kernel: https://gitlab.com/linkz-group/Linkz-project branch `halium-13.0`
   - XDA: https://xdaforums.com/t/wip-halium-13-ubuntu-touch-lg-g8-thinq-alphaplus.4810353/
   - UBports forum: https://forums.ubports.com/topic/12808/
   - Tested on **LM-G820UM**; **820TM explicitly untested**. Early PoC, dev is active (commits within days of this session).
4. **Flashed UT to active slot _a** (one EDL session): `ubuntu.img`→`system_a`, UT `boot.img`→`boot_a`, 4 GB ext4 (`-O ^orphan_file`)→userdata start. Layout per INSTALL.md (slot-agnostic: `systempart=/dev/disk/by-partlabel/system` resolves by slot suffix).
5. **Diagnosis & fixes** (via recovery, see §5) — the CI image lacks first-boot config; applied:
   - **lightdm enabled**: symlink `graphical.target.wants/lightdm.service` (image had NO display manager enabled → nothing ever took over the panel).
   - **`phablet` user created** (lightdm `autologin-user=phablet` but user didn't exist): uid **1002**, gid **1007** (1000=system, 1001=radio — collisions avoided), password **`1234`**, home + `.ssh/authorized_keys`, added to sudo/audio/video/input/render/plugdev/netdev/bluetooth groups.
   - **`/.writable_image` created** on rootfs — Halium initrd otherwise mounts the rootfs **read-only** ("user mode"); with the marker it stays rw ("developer mode"). RO rootfs = empty journals + broken lightdm/lomiri writes.
   - **ssh.service + ssh-generate-hostkeys enabled**; `/root/.ssh/authorized_keys` = host key `ws-q530-sync` (`SHA256:SMEUT0G5Lc5uOtf9MnvkuETRL17dIw6vfQ5Lrjhomlg`).
   - **usb-moded default mode changed** `developer_mode` → `rndis_adb` in `/etc/usb-moded/10-ubports-defaults.ini` (to get adb; `ADBD_SECURE=0` already shipped in `/etc/default/adbd`).
   - `sshd` drop-in in image sets `PasswordAuthentication=no` (keys only).

## 4. Current state (at handoff)

- Phone: **normal boot**, USB `18d1:0004` = **RNDIS only — NO adb interface** (rndis_adb mode change did NOT take effect, or adb function failed to bind — see §7.3).
- Network: phone side **192.168.2.15** (phone's udhcpd serves 192.168.2.x to host), ping OK.
- Screen: last user report was **LG logo** (before the mode change; unreported since).
- SSH: `root@192.168.2.15` and `phablet@…` both **rejected despite verified-correct keys/permissions** (open mystery, §7.2).
- BCB/misc: currently **zeros** (normal boot). Rootfs on system_a contains all §3 edits (persisted, synced).

## 5. Access methods (the crucial playbook)

**EDL** (user does this physically): Vol− + Power → hold until screen fully black → release Power keep Vol− → tap Vol+ 1–3× → black screen = EDL (`05c6:9008`, silent). Host: direct motherboard USB port, no hub.

**EDL tooling**:
```sh
EDL=~/Projects/lg-g8-flowpilot/tools/edl-venv/bin/edl   # bkerler edl (recreated this session)
LD=~/Projects/lg-g8-flowpilot/02-unlock/firehose.elf
timeout 120 $EDL --loader=$LD --memory=ufs --lun=4 r abl_a /path/out.bin   # read partition
timeout 120 $EDL --loader=$LD --memory=ufs --lun=4 w abl_a file.bin        # write
$EDL --loader=$LD --memory=ufs printgpt
$EDL --loader=$LD reset [--resetmode=poweroff]
```
LUN map: 0 = system/vendor/OP/userdata/misc/persist/etc, 4 = boot chain (boot/abl/dtbo/vbmeta/modem/…), 5 = modemst1/2+fsg/fsc, 6 = frp. GPT dump: `backup-820tm/gpt-dump.txt`.

**UBports Recovery** (adb + FastbootD): from EDL write the BCB, then reset:
```sh
$EDL --loader=$LD --memory=ufs --lun=0 w misc ~/Projects/lg-g8-ubuntu/misc-boot-recovery.bin  # "boot-recovery" command, 1 MiB of zeros otherwise
$EDL --loader=$LD reset
# → recovery adb appears as 18d1:d001, product halium_alphaplus
# to leave recovery: dd if=/dev/zero of=/dev/block/by-name/misc bs=4096 count=256 conv=notrunc  (from recovery adb shell), then reboot
```
NOTE: `boot-recovery` BCB **works**; the `bootloader` BCB command is ignored by LG ABL. Vol+ key combo → "firmware update" download-mode screen (NOT recovery).

**In recovery adb (root shell)**:
```sh
mount -o rw /dev/block/by-name/system_a /mnt/s          # UT rootfs
mount -t ext4 -o rw /dev/block/by-name/userdata /mnt/d # 4GB ext4 (may already be mounted by initrd remnants)
# recovery clock is ~1973 — file timestamps are lies; stat name-resolution uses ANDROID's passwd — trust numeric ids
```

**Host-side network gotcha (bit us hard)**: the RNDIS interface gets its DHCP address with **`noprefixroute`** → no route to 192.168.2.0/24 exists → traffic to 192.168.2.15 went out the **LAN** (enp5s0) and hit a *different device* that ran sshd! Always:
```sh
ip route get 192.168.2.15            # must show dev enp6s0f4u1 (USB), NOT enp5s0
sudo ip route add 192.168.2.0/24 dev enp6s0f4u1   # interface name is MAC-derived (72:e6:37:fa:7a:83 → enx72e637fa7a83); re-discover after replug
```

## 6. Credentials & identities

- SSH key (host→phone): `~/.ssh/id_ed25519` (`ws-q530-sync`) — installed for root and phablet on the phone.
- phablet password: `1234` (lightdm autologin doesn't use it).
- Phone IP on RNDIS: 192.168.2.15 (ssh :22, usb-moded-ssh :8022 binds 10.15.19.82 — unreachable on this link, mismatch in image).

## 7. Open problems (where the next session starts)

1. **Display dead (LG logo)** — lightdm enabled + rw rootfs were applied, but the last *reported* screen state was still the logo (later boots unreported). Need the boot journal to see if lightdm/mir/lomiri start and fail (suspect: Android **LXC container / vndservicemanager display HAL** not working on 820TM vendor, since the port was only tested on 820UM). Blocked by problems 2/3 (no shell).
2. **sshd rejects correct keys** (root AND phablet; file contents/permissions verified correct: 700/600, right owner, fingerprint match; `PasswordAuthentication=no` from `/etc/ssh/sshd_config.d/50-lxc-android-config.conf`; no PermitRootLogin/Allow/Deny/Match overrides). Need server-side auth logs — circular without a shell.
3. **rndis_adb mode didn't produce adb** — after reboot USB is still RNDIS-only `18d1:0004`. Hypotheses: (a) mode not actually applied (check `/usr/libexec/ubports-usb-moded-configurator`, what generates `/run/ubports-usb-moded-conf/dyn-modes/*.ini`, and where usb-moded reads the active mode — maybe a state file or the `[usbmode]` section isn't the one consulted); (b) **configfs adb function missing**: `/etc/usb-moded/90-device-specific-config.ini` [configfs] defines only `function_rndis = rndis.usb0` and `function_mtp = mtp.gs0` — **no `function_adb`** → usb-moded may not know how to create the adb function. Compare with a working UBports device's usb-moded config. Alt access: `/userdata/.force-adb` marker (force-adb script → `charging_only_adb` mode; note force-adb.path only triggers on `/etc/shadow` changes — may need to also wire it to run at boot).
4. **Journals not persisting** even with rw rootfs (`/var/log/journal` exists, drop-in only sets ReadKMsg=no/SystemMaxUse=500M, Storage defaults to auto→persistent). Suggests the booted system may not have been rw after all, or journald didn't run — verify once shell access exists.
5. userdata only 4 GB used of ~100 GB — `resize2fs` from a shell later.
6. **Variant risk**: everything here is untested-territory (820TM + stock A12 T-Mobile vendor base). The developer's known-good config was 820UM. If HALs fundamentally mismatch, plan B is asking linkz1201 (active on XDA/forum) or building from latest source.

## 8. Suggested next moves (in order)

1. **Get any shell**: debug the usb-moded mode/configfs adb question (7.3) — read `/usr/libexec/ubports-usb-moded-configurator` in the mounted image (`sudo mount -o loop,ro ~/Projects/lg-g8-ubuntu/ut-images/ubuntu.img /mnt/utroot`), fix `function_adb` or the mode source, reflash config via recovery, reboot, get adb.
2. With adb: read `journalctl -b` (sshd auth logs → solve 7.2; lightdm/mir/lomiri → solve 7.1), fix forward.
3. If HAL/variant is the wall: post findings to the XDA thread / UBports forum (they're responsive; 820TM is explicitly on their untested list) — include: stock A12 T-Mobile vendor base, slot-A install, writable_image dev mode, lightdm+phablet fixes applied, symptoms (RNDIS+sshd up, display dead, keys rejected).
4. **Undo/restore paths**: stock Android = boot_b/system_b (slot B, untouched) — but ABL boots slot _a; to fully restore stock: EDL-flash `backup-820tm/boot_a.img` + `system_a.img` (and vendor/product/OP were never touched). Identity partitions were never written at any point.

## 9. Hard-won gotchas (don't re-learn these)

- LG ABL: `boot-recovery` BCB works; `bootloader` BCB ignored. Engineering ABL (both slots) = fastboot returns + **touch dies by design** — always restore original ABL after.
- EDL screen is silent/black; confirm via `/sys/bus/usb/devices/*/idVendor` (05c6:9008). `1004:633a` = LG download mode ("firmware update" screen; Vol+ → real EDL). `1004:631c` = normal Android composite. `18d1:d001` = halium recovery adb. `18d1:0004` = UT RNDIS.
- Never `edl e userdata` (UNMAP wedge). Writes are fine.
- `fastboot` without `timeout` wedges; `pkill -9 -x fastboot` between attempts.
- Recovery-environment clock ≈ 1973; its `stat`/`ls` name resolution uses Android's uid/gid tables — numeric IDs are the truth.
- The initrd (`scripts/halium` inside boot.img ramdisk) mounts rootfs **RO unless** `/.writable_image` (rootfs) or `/userdata/.writable_image` exists.
- Host: don't trust `192.168.2.15` reachability without checking `ip route get` (LAN overlap!).
- bkerler `edl` venv was missing and recreated: `python3 -m venv tools/edl-venv && pip install git+https://github.com/bkerler/EDL` (PyPI `edl` is an UNRELATED package).

## 10. Session 2026-12-13 — FULL BRING-UP ACHIEVED ✅

**The device boots to a working, touch-usable Ubuntu Touch. Setup wizard completed by user. Cold-boot verified end-to-end with zero manual intervention.**

### Corrections to earlier assumptions
- **Vendor is A11, not A12**: live `/vendor` = `lge/alphalm_lao_com/alphalm:11/RKQ1.210420.001` (Oct 2022, release-keys). The §1 claim "slot B = untouched stock T-Mobile A12" is **FALSE**: EDL backup shows `vendor_b.img` = 1.7 GB of zeros, `system_b.img` ≈ empty, `boot_a`==`boot_b` byte-identical. No stock A12 exists on the device; there is no slot-B fallback.
- **UT image is the latest**: device repo remote HEAD = local clone (`8305a9f`); image built from tag `1.0` (`fdcecfb`); only docs/Sailfish commits after. Nothing newer exists.
- **Firmware verdict (why no reflash was needed)**: scanned A11 vendor (device backup), A12 vendor (LOS21 payload `29-loskernel/payloadout/vendor.img`, `SKQ1.211103.001`) and A12 system (donor) for the standard `android.hardware.graphics.allocator::IAllocator` impl — **zero `BnIAllocator` symbols in any of them**. No G8 firmware (A11 or A12) implements the standard allocator HAL; the A12 QTI manifest declares `@3.0/@4.0` fqnames with no server behind them. Reflashing could never fix the compositor's allocator wait.

### Root causes of the session/compositor failure & the fixes (all persistent)
1. **`MIR_ANDROID_FORCE_HWC2=1`** — pre-existing bind unit `lsc-wrapper-hwc2-fix.service` (clean HWC2 path; composer grabs DRM master, no EACCES). Unchanged, still required.
2. **NEW `vendor-hal-services.service`** (`/etc/systemd/system/`, script `/userdata/system-data/vendor-hal-fix/start-vendor-hal.sh`): the Halium LXC container **never fires init's `class hal`/`animation` triggers**, so stock-auto-started vendor HALs never run. Without them: no DRM master (display dead) and the graphics stack polls `graphics.allocator@4.0` forever (compositor never signals lightdm → 60s-timeout crash-loop). Fix: host-side `/usr/bin/setprop ctl.start vendor.hwcomposer-2-4` + `vendor.qti.hardware.display.allocator` — **`/dev/__properties__` is shared host↔container, so host setprop reaches container init directly** (no lxc-attach needed; bare command names FAIL under systemd's stripped env — use absolute paths if falling back to lxc-attach). Ordering: `After=lxc-android-config.service` (the real container unit — `lxc@android` is NOT it), `Before=lightdm.service`. Verified: services up ~3s into boot.
3. **NEW `etc-systemd-user-bind.service`** (copy of `/etc/systemd/user` at `/userdata/system-data/etc-systemd-user/`, bind-mounted; drop-in `lomiri-full-greeter.service.d/timeout.conf` = `TimeoutStartSec=600`): lomiri sends `READY=1` via `QTimer::singleShot(0)` **when its Qt event loop starts** (`src/main.cpp`). First-boot init (QML/icon caches, wizard) takes **~4–4.5 min on EVERY boot** on this device — far past the stock 120s → systemd killed the shell mid-load (it even ignores SIGTERM without a running event loop; SIGKILL after 90s stop-timeout; restart then races lightdm's greeter fallback → ABRT). With 600s: READY fires, session survives.

### Current working state (verified cold boot 2026-12-13)
- Boot → vendor HALs auto-start (~3s) → lightdm first cycle clean (compositor ready +0.5s, NRestarts=0) → autologin c-session → full-greeter READY ~4.5 min → shell renders (32ms frames). Setup wizard completed; **touch works**.
- Access: ssh `root@10.42.0.1` via USB rndis; host-side lease varies (DHCP from phone) — always confirm `ip route get 10.42.0.1` → USB iface first. Phone clock is wrong (~Oct 16); journal order is the truth.

### Remaining known issues (non-fatal, separate porting items)
- `lomiri-telephony-service-handler` hangs (never acquires its bus name; 120s dbus-activation timeouts loop) — ofonod IS running; radio/telephony features dead.
- pulseaudio: `pa_parse_droid_audio_config_xml` assertion → crash-loop (audio dead; port's `audio_policy_configuration.xml` bind suspect).
- `com.lomiri.URLDispatcher` activation timeout; `lomiri-location-service` start timeout (system-side).
- Minor QML warnings (Panel.qml nulls, UCLabel engine, theme image `start-here`); one-off unidentified Go "netpoll" runtime error (no journal trace, never repeated).
- `devices/alphaplus.yaml` in the port repo lists only LM-G820UM names — TM variant not in Names list (cosmetic; consider upstreaming).
- Cleaned: `/userdata/system-data/cores` (176 MB old dumps) deleted 2026-12-13.

### Key diagnostic techniques that cracked this
- `strings` + `readelf -d` on vendor HAL binaries vs host-extracted images (debugfs reads ext4 partition images without mounting) to compare implemented HIDL interfaces across firmwares.
- binder ftrace (`/sys/kernel/tracing/events/binder/*`) + per-thread `wchan` to identify the exact blocked call.
- systemd unit math: `ActiveEnterTimestamp + TimeoutStartUSec` == kill timestamp proves notify-timeout diagnosis.
-lomiri source (`gitlab.com/ubports/development/core/lomiri`, shallow clone in `/tmp/opencode/lomiri-src`) for READY-gating logic.