# Ubuntu Touch on the LG G8 (alphaplus)

This port was originally based on the Google Pixel 5 One Plus 7 Pro/Android 9/11 port, but is now Android 13-based.

## Current capabilities

Base: Halium 13.0, kernel 4.14.355.

Halium 13 is functional (it boots, loads the environment, and provides early access), but it runs from the recovery partition, leaving the boot partition free due to the behavior of the ABL (Android Bootloader).

Full overlays are pending while the current manual patches—covering LXC containers/cgroup v1 for devices, repowerd, OLED brightness (with `max_brightness` set to 365), audio, camera, and video playback—are being stabilized.

| Status | Meaning |
|---|---|
| `+` | Working |
| `+-` | Partially working |
| `-` | Not working (hardware is present) |
| `x` | No hardware on this device |
| `?` | Not yet tested |

### Actors

| Feature | Status |
|---|---|
| Manual screen brightness | + |
| Notification LED | x | 
| Flashlight / torch | + |
| Vibration | ? |

### Camera

| Feature | Status |
|---|---|
| Flash | + |
| Photo capture | + |
| Video capture | + |
| Front/rear camera switching | + |

### Cellular

| Feature | Status |
|---|---|
| Carrier name display | ? |
| Mobile data | ? |
| Dual SIM | x |
| Calls | ? |
| VoLTE | x |
| MMS | ? |
| SIM PIN unlock | ? |
| SMS | ? |
| Call audio routing (earpiece/speaker/headset) | ? |
| Voice call audio | ? |
| In-call volume control | ? |

### Endurance

| Feature | Status |
|---|---|
| Battery lifetime test | ? |
| No spontaneous reboots | ? |

### GPU

| Feature | Status |
|---|---|
| GPU-accelerated UI at boot | + |
| Hardware video decode acceleration | +- |

### Misc

| Feature | Status |
|---|---|
| Waydroid (Android app support) | + |
| AppArmor confinement | + |
| Battery percentage display | + |
| Charging while powered off | - |
| Charging while powered on | + |
| Custom recovery | x |
| Factory reset | ? |
| Clock keeps time (RTC) | + |
| SD card slot | + |
| Shutdown / power off | + |
| Wireless (Qi) charging | ? |
| Wireless external display (e.g. Miracast) | ? |

### Network

| Feature | Status |
|---|---|
| Bluetooth | - |
| Airplane mode | - |
| FM radio | - |
| Wi-Fi hotspot | - |
| NFC | ? |
| Wi-Fi | + |

### Sensors

| Feature | Status |
|---|---|
| Automatic screen brightness | ? |
| Fingerprint sensor | - |
| GPS / location | ? |
| Proximity sensor (screen blanking during calls) | ? |
| Screen auto-rotation | + |
| Touchscreen | + |
| Double-tap to wake | - |

### Sound

| Feature | Status |
|---|---|
| Wired earphone output | + |
| Loudspeaker | + |
| Microphone | + |
| Media volume control | + |

### USB

| Feature | Status |
|---|---|
| MTP file transfer | ? |
| ADB | + |
| Wired external display (USB-C video out) | ? |