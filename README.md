# Ubuntu Touch & Sailfish OS on the LG G8 (alphaplus)

## Branches
- `halium-13.0`: Halium / Ubuntu Touch (tested).
- `sailfish-hybris`: Sailfish OS / libhybris port on Halium 13 (tested and functional).

## Current capabilities
- **Base:** Halium 13.0, kernel `4.14.355`.
- **Bootloader & Initramfs:** Halium 13 is functional (it boots, loads the environment, and provides early access). While the LG G8 ABL passes `skip_initramfs` on normal boots and lacks a separate recovery partition or stock fastboot, kernel commit `3432889d` (*init: ignore skip_initramfs from bootloader for Halium*) forces the kernel to always unpack the initramfs while keeping `skip_initramfs` readable in `/proc/cmdline`, removing that bootloader limitation once paired with a unified boot/recovery ramdisk.
- **Sailfish OS & Waydroid:** Boots into Lipstick/Wayland with working hardware adaptation (`libhybris`) and Waydroid container support (with `microG` / `NoGoolag` overlay).

## Installation instructions
See `INSTALL.md`.
