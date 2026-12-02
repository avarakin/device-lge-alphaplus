# Installing Ubuntu Touch (Halium 13) on LG G8 ThinQ (`alphaplus`)

## Requirements
- LG G8 ThinQ (`alphaplus` / `LM-G820UM`) with an **unlocked bootloader**
- Compatible stock LG vendor firmware on your active slot
- A PC with **QFIL / EDL (9008)** (or TWRP already installed) + `adb` / `fastboot` (`platform-tools`) and `zstd`

> **Note:** The LG G8 bootloader (ABL) does not provide stock `fastboot` mode and has no separate `recovery` partition. The provided `boot.img` embeds both the Halium boot ramdisk and **UBports Unified Recovery (with FastbootD)**.

## Step 1: Download the images
Download from the repository **Releases** (or GitLab CI `devel-flashable` job artifacts):
- `boot.img`
- `ubuntu.img.zst`

Decompress `ubuntu.img.zst`:
```bash
zstd -d ubuntu.img.zst
```
This produces `ubuntu.img`.

## Step 2: Flash `boot.img` to your active slot (first-time bootstrap)
1. Identify your active slot (`_a` or `_b`).
2. Using **QFIL (EDL 9008)** (or TWRP), flash `boot.img` to `boot_a` or `boot_b` matching your active slot.
3. Boot into **UBports Recovery** (e.g., via recovery key combo or `adb reboot recovery` if coming from TWRP/Android).

## Step 3: Flash `ubuntu.img` via FastbootD
1. On the **UBports Recovery** screen, select **Enter fastboot** (FastbootD).
2. Connect the phone to your PC via USB and verify it is detected:
   ```bash
   fastboot devices
   fastboot getvar current-slot
   ```
3. Flash `ubuntu.img` to your active slot (`system_a` if `current-slot` is `a`, or `system_b` if `b`):
   ```bash
   # Example for slot b (replace with system_a if current-slot is a)
   fastboot flash system_b ubuntu.img
   ```
4. If coming from Android (first install):
   - Reboot back to **UBports Recovery** (`fastboot reboot recovery`), select **Wipe data/factory reset** (formats `userdata` as `ext4`).
   *(If upgrading an existing Ubuntu Touch install, skip the wipe to keep your `/data`).*
5. Reboot normally (`Reboot system now` or `fastboot reboot`). The kernel ignores the bootloader's `skip_initramfs` flag and boots straight into **Ubuntu Touch**.

## Useful notes
- **Normal boot:** boots Ubuntu Touch.
- **Recovery (`sudo reboot recovery`):** boots **UBports Unified Recovery** (ADB + FastbootD + OTA support).
- **USB SSH:** Enable *Developer mode* in Settings (`192.168.2.15` port `8022` in `developer_mode`, or `adb` + MTP in `mtp_adb`).
