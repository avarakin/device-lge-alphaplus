#!/usr/bin/env python3
# LG G8 cold-boot DRM bootstrap for the existing g8-magic DRM file.
# Creates one black dumb framebuffer and performs the missing connector->CRTC
# legacy modeset. Objects intentionally remain owned by the same DRM file held
# by magic.py; they are released automatically when g8-magic exits.
# G8_BL_GATE_V1: the G8_LP_RECOVER_V1 power cycle runs only when this boot's
# DSI host init reported continuous splash off (backlight writes deferred).

import ctypes
import ctypes.util
import fcntl
import mmap
import os
import struct
import time

DRM_MODE_CONNECTED = 1
DRM_MODE_OBJECT_CONNECTOR = 0xc0c0c0c0
TARGET_W = 1440
TARGET_H = 3120

DRM_IOCTL_MODE_CREATE_DUMB = 0xC02064B2
DRM_IOCTL_MODE_MAP_DUMB = 0xC01064B3

class drmModeModeInfo(ctypes.Structure):
  _fields_ = [
    ("clock", ctypes.c_uint32),
    ("hdisplay", ctypes.c_uint16), ("hsync_start", ctypes.c_uint16),
    ("hsync_end", ctypes.c_uint16), ("htotal", ctypes.c_uint16),
    ("hskew", ctypes.c_uint16),
    ("vdisplay", ctypes.c_uint16), ("vsync_start", ctypes.c_uint16),
    ("vsync_end", ctypes.c_uint16), ("vtotal", ctypes.c_uint16),
    ("vscan", ctypes.c_uint16), ("vrefresh", ctypes.c_uint32),
    ("flags", ctypes.c_uint32), ("type", ctypes.c_uint32),
    ("name", ctypes.c_char * 32),
  ]

class drmModeRes(ctypes.Structure):
  _fields_ = [
    ("count_fbs", ctypes.c_int), ("fbs", ctypes.POINTER(ctypes.c_uint32)),
    ("count_crtcs", ctypes.c_int), ("crtcs", ctypes.POINTER(ctypes.c_uint32)),
    ("count_connectors", ctypes.c_int), ("connectors", ctypes.POINTER(ctypes.c_uint32)),
    ("count_encoders", ctypes.c_int), ("encoders", ctypes.POINTER(ctypes.c_uint32)),
    ("min_width", ctypes.c_uint32), ("max_width", ctypes.c_uint32),
    ("min_height", ctypes.c_uint32), ("max_height", ctypes.c_uint32),
  ]

class drmModeConnector(ctypes.Structure):
  _fields_ = [
    ("connector_id", ctypes.c_uint32), ("encoder_id", ctypes.c_uint32),
    ("connector_type", ctypes.c_uint32), ("connector_type_id", ctypes.c_uint32),
    ("connection", ctypes.c_int),
    ("mmWidth", ctypes.c_uint32), ("mmHeight", ctypes.c_uint32),
    ("subpixel", ctypes.c_uint32),
    ("count_modes", ctypes.c_int), ("modes", ctypes.POINTER(drmModeModeInfo)),
    ("count_props", ctypes.c_int), ("props", ctypes.POINTER(ctypes.c_uint32)),
    ("prop_values", ctypes.POINTER(ctypes.c_uint64)),
    ("count_encoders", ctypes.c_int), ("encoders", ctypes.POINTER(ctypes.c_uint32)),
  ]

class drmModeEncoder(ctypes.Structure):
  _fields_ = [
    ("encoder_id", ctypes.c_uint32), ("encoder_type", ctypes.c_uint32),
    ("crtc_id", ctypes.c_uint32), ("possible_crtcs", ctypes.c_uint32),
    ("possible_clones", ctypes.c_uint32),
  ]

class drmModeObjectProperties(ctypes.Structure):
  _fields_ = [
    ("count_props", ctypes.c_uint32),
    ("props", ctypes.POINTER(ctypes.c_uint32)),
    ("prop_values", ctypes.POINTER(ctypes.c_uint64)),
  ]

class drm_mode_property_enum(ctypes.Structure):
  _fields_ = [
    ("value", ctypes.c_uint64),
    ("name", ctypes.c_char * 32),
  ]

class drmModePropertyRes(ctypes.Structure):
  _fields_ = [
    ("prop_id", ctypes.c_uint32),
    ("flags", ctypes.c_uint32),
    ("name", ctypes.c_char * 32),
    ("count_values", ctypes.c_int),
    ("values", ctypes.POINTER(ctypes.c_uint64)),
    ("count_enums", ctypes.c_int),
    ("enums", ctypes.POINTER(drm_mode_property_enum)),
    ("count_blobs", ctypes.c_int),
    ("blob_ids", ctypes.POINTER(ctypes.c_uint32)),
  ]


def _find_lp_prop(drm, fd, conn_id):
  """Return (prop_id, {enum_name: value}) for the connector's LP property."""
  pr = drm.drmModeObjectGetProperties(fd, conn_id, DRM_MODE_OBJECT_CONNECTOR)
  if not pr:
    raise RuntimeError(f"drmModeObjectGetProperties errno={ctypes.get_errno()}")
  p = pr.contents
  prop_id = None
  enums = {}
  try:
    for i in range(p.count_props):
      prop = drm.drmModeGetProperty(fd, p.props[i])
      if not prop:
        continue
      name = prop.contents.name.decode(errors="replace")
      if name == "LP":
        prop_id = int(p.props[i])
        for j in range(prop.contents.count_enums):
          e = prop.contents.enums[j]
          enums[e.name.decode(errors="replace")] = int(e.value)
      drm.drmModeFreeProperty(prop)
      if prop_id is not None:
        break
  finally:
    drm.drmModeFreeObjectProperties(pr)
  if prop_id is None:
    raise RuntimeError("connector has no LP property")
  return prop_id, enums


def _set_lp(drm, fd, conn_id, enum_name):
  prop_id, enums = _find_lp_prop(drm, fd, conn_id)
  if enum_name not in enums:
    raise RuntimeError(f"LP enum {enum_name!r} not found (have {sorted(enums)})")
  ctypes.set_errno(0)
  rc = drm.drmModeConnectorSetProperty(fd, conn_id, prop_id, enums[enum_name])
  if rc != 0:
    raise RuntimeError(f"set LP={enum_name} rc={rc} errno={ctypes.get_errno()}")


def lp_recover(drm, fd, conn_id, crtc_id, fb_id, mode):
  """G8_LP_RECOVER_V1 — LG's backlight driver defers every brightness write
  while panel->lge.allow_bl_update is false (continuous splash is off on this
  boot), so the lamp never lights. The vendor recovery path sets it:
    1. LP=LP1 then LP=ON makes the connector power mode transition through
       the cached LP state and runs post-kickoff backlight recovery.
    2. Reading /sys/class/panel/test/report_panel_dead (now that the cached
       power mode is ON) sets panel_dead=true and captures the deferred level.
    3. A CRTC off/on power cycle then runs dsi_panel_post_enable()'s
       panel_dead branch, which programs the backlight and latches
       allow_bl_update=true for good.
  Must run with the DRM master fd, before any raylib client connects."""
  time.sleep(0.5)
  _set_lp(drm, fd, conn_id, "LP1")
  print("G8_LP_RECOVER_V1 LP=LP1 set", flush=True)
  time.sleep(1.0)
  _set_lp(drm, fd, conn_id, "ON")
  print("G8_LP_RECOVER_V1 LP=ON set", flush=True)
  time.sleep(1.5)
  try:
    with open("/sys/class/panel/test/report_panel_dead") as f:
      f.read()
    print("G8_LP_RECOVER_V1 ESD trigger read", flush=True)
  except Exception as e:
    print(f"G8_LP_RECOVER_V1 ESD trigger skipped: {type(e).__name__}: {e}", flush=True)
  time.sleep(1.0)
  conn = ctypes.c_uint32(conn_id)
  ctypes.set_errno(0)
  rc = drm.drmModeSetCrtc(fd, crtc_id, 0, 0, 0, None, 0, None)
  print(f"G8_LP_RECOVER_V1 crtc off rc={rc} errno={ctypes.get_errno()}", flush=True)
  time.sleep(0.5)
  ctypes.set_errno(0)
  rc = drm.drmModeSetCrtc(fd, crtc_id, fb_id, 0, 0,
                          ctypes.byref(conn), 1, ctypes.byref(mode))
  print(f"G8_LP_RECOVER_V1 crtc on rc={rc} errno={ctypes.get_errno()}", flush=True)
  if rc != 0:
    raise RuntimeError(f"final SetCrtc rc={rc}")

def _continuous_splash_status(timeout=25.0):
  """G8_BL_GATE_V1 — LG's backlight driver only accepts brightness writes
  while panel->lge.allow_bl_update is latched. The latch precondition is
  announced once per boot by the DSI host init as
  "continuous splash status:0|1": 0 = splash off = writes deferred, the
  condition G8_LP_RECOVER_V1 exists for; 1 = writes accepted directly.
  Returns the last-seen status (0/1), or None when the line never appears
  within timeout (caller then recovers conservatively, as before)."""
  import re
  import subprocess
  deadline = time.time() + timeout
  pat = re.compile(r"continuous splash status:\s*(\d)")
  while True:
    try:
      out = subprocess.run(["dmesg"], capture_output=True,
                           timeout=5).stdout.decode(errors="replace")
    except Exception:
      out = ""
    last = pat.findall(out)
    if last:
      return int(last[-1])
    if time.time() >= deadline:
      return None
    time.sleep(1.0)


def _ioctl_mut(fd, req, payload):
  b = bytearray(payload)
  fcntl.ioctl(fd, req, b, True)
  return bytes(b)

def bootstrap_modeset(fd):
  libname = ctypes.util.find_library("drm") or "libdrm.so.2"
  drm = ctypes.CDLL(libname, use_errno=True)

  drm.drmModeGetResources.argtypes = [ctypes.c_int]
  drm.drmModeGetResources.restype = ctypes.POINTER(drmModeRes)
  drm.drmModeFreeResources.argtypes = [ctypes.POINTER(drmModeRes)]

  drm.drmModeGetConnector.argtypes = [ctypes.c_int, ctypes.c_uint32]
  drm.drmModeGetConnector.restype = ctypes.POINTER(drmModeConnector)
  drm.drmModeFreeConnector.argtypes = [ctypes.POINTER(drmModeConnector)]

  drm.drmModeGetEncoder.argtypes = [ctypes.c_int, ctypes.c_uint32]
  drm.drmModeGetEncoder.restype = ctypes.POINTER(drmModeEncoder)
  drm.drmModeFreeEncoder.argtypes = [ctypes.POINTER(drmModeEncoder)]

  drm.drmModeAddFB.argtypes = [
    ctypes.c_int, ctypes.c_uint32, ctypes.c_uint32,
    ctypes.c_uint8, ctypes.c_uint8, ctypes.c_uint32,
    ctypes.c_uint32, ctypes.POINTER(ctypes.c_uint32),
  ]
  drm.drmModeAddFB.restype = ctypes.c_int

  # G8_DRM_BOOTSTRAP_AB24_V1
  # Match the native raylib/Qualcomm EGL surface format (AB24 / ABGR8888)
  # so legacy drmModePageFlip switches AB24 -> AB24 instead of XR24 -> AB24.
  drm.drmModeAddFB2.argtypes = [
    ctypes.c_int, ctypes.c_uint32, ctypes.c_uint32, ctypes.c_uint32,
    ctypes.POINTER(ctypes.c_uint32), ctypes.POINTER(ctypes.c_uint32),
    ctypes.POINTER(ctypes.c_uint32), ctypes.POINTER(ctypes.c_uint32),
    ctypes.c_uint32,
  ]
  drm.drmModeAddFB2.restype = ctypes.c_int

  drm.drmModeSetCrtc.argtypes = [
    ctypes.c_int, ctypes.c_uint32, ctypes.c_uint32,
    ctypes.c_uint32, ctypes.c_uint32,
    ctypes.POINTER(ctypes.c_uint32), ctypes.c_int,
    ctypes.POINTER(drmModeModeInfo),
  ]
  drm.drmModeSetCrtc.restype = ctypes.c_int

  drm.drmModeObjectGetProperties.argtypes = [ctypes.c_int, ctypes.c_uint32, ctypes.c_uint32]
  drm.drmModeObjectGetProperties.restype = ctypes.POINTER(drmModeObjectProperties)
  drm.drmModeFreeObjectProperties.argtypes = [ctypes.POINTER(drmModeObjectProperties)]
  drm.drmModeGetProperty.argtypes = [ctypes.c_int, ctypes.c_uint32]
  drm.drmModeGetProperty.restype = ctypes.POINTER(drmModePropertyRes)
  drm.drmModeFreeProperty.argtypes = [ctypes.POINTER(drmModePropertyRes)]
  drm.drmModeConnectorSetProperty.argtypes = [
    ctypes.c_int, ctypes.c_uint32, ctypes.c_uint32, ctypes.c_uint64,
  ]
  drm.drmModeConnectorSetProperty.restype = ctypes.c_int

  res_p = drm.drmModeGetResources(fd)
  if not res_p:
    e = ctypes.get_errno()
    raise RuntimeError(f"drmModeGetResources errno={e} {os.strerror(e)}")

  conn_p = None
  enc_p = None
  try:
    res = res_p.contents
    selected_mode = None
    connector_id = None
    encoder_id = None

    for i in range(res.count_connectors):
      cid = int(res.connectors[i])
      cp = drm.drmModeGetConnector(fd, cid)
      if not cp:
        continue
      c = cp.contents
      found = None
      if c.connection == DRM_MODE_CONNECTED:
        for j in range(c.count_modes):
          m = c.modes[j]
          if int(m.hdisplay) == TARGET_W and int(m.vdisplay) == TARGET_H:
            found = drmModeModeInfo()
            ctypes.memmove(ctypes.byref(found), ctypes.byref(m), ctypes.sizeof(found))
            break
      if found is not None:
        conn_p = cp
        connector_id = cid
        encoder_id = int(c.encoder_id)
        selected_mode = found
        break
      drm.drmModeFreeConnector(cp)

    if conn_p is None or selected_mode is None:
      raise RuntimeError("connected 1440x3120 DSI mode not found")

    crtc_id = 0
    possible = 0
    if encoder_id:
      enc_p = drm.drmModeGetEncoder(fd, encoder_id)
      if enc_p:
        enc = enc_p.contents
        crtc_id = int(enc.crtc_id)
        possible = int(enc.possible_crtcs)

    if not crtc_id:
      for i in range(res.count_crtcs):
        if possible == 0 or (possible & (1 << i)):
          crtc_id = int(res.crtcs[i])
          break
    if not crtc_id:
      raise RuntimeError("no usable CRTC")

    width = int(selected_mode.hdisplay)
    height = int(selected_mode.vdisplay)

    create = struct.pack("<IIIIIIQ", height, width, 32, 0, 0, 0, 0)
    out = _ioctl_mut(fd, DRM_IOCTL_MODE_CREATE_DUMB, create)
    _, _, _, _, handle, pitch, size = struct.unpack("<IIIIIIQ", out)

    fb_id = ctypes.c_uint32(0)
    # G8_DRM_BOOTSTRAP_AB24_V1
    DRM_FORMAT_ABGR8888 = 0x34324241  # 'AB24'
    handles = (ctypes.c_uint32 * 4)(handle, 0, 0, 0)
    pitches = (ctypes.c_uint32 * 4)(pitch, 0, 0, 0)
    offsets = (ctypes.c_uint32 * 4)(0, 0, 0, 0)
    ctypes.set_errno(0)
    rc = drm.drmModeAddFB2(
      fd, width, height, DRM_FORMAT_ABGR8888,
      handles, pitches, offsets, ctypes.byref(fb_id), 0,
    )
    e = ctypes.get_errno()
    if rc != 0:
      raise RuntimeError(f"drmModeAddFB2(AB24) rc={rc} errno={e} {os.strerror(e)}")

    map_req = struct.pack("<IIQ", handle, 0, 0)
    map_out = _ioctl_mut(fd, DRM_IOCTL_MODE_MAP_DUMB, map_req)
    _, _, offset = struct.unpack("<IIQ", map_out)

    mm = mmap.mmap(fd, size, flags=mmap.MAP_SHARED,
                   prot=mmap.PROT_READ | mmap.PROT_WRITE, offset=offset)
    try:
      # Black ABGR8888/AB24 bootstrap frame. All-zero black is format-agnostic.
      zero = b"\x00" * min(size, 1024 * 1024)
      remaining = size
      while remaining:
        n = min(remaining, len(zero))
        mm.write(zero[:n])
        remaining -= n
    finally:
      mm.close()

    connector = ctypes.c_uint32(connector_id)
    ctypes.set_errno(0)
    rc = drm.drmModeSetCrtc(fd, crtc_id, fb_id.value, 0, 0,
                            ctypes.byref(connector), 1,
                            ctypes.byref(selected_mode))
    e = ctypes.get_errno()
    if rc != 0:
      raise RuntimeError(f"drmModeSetCrtc rc={rc} errno={e} {os.strerror(e)}")

    print(
      f"G8_DRM_BOOTSTRAP_V1 PASS connector={connector_id} crtc={crtc_id} "
      f"fb={fb_id.value} handle={handle} pitch={pitch} size={size}",
      flush=True,
    )
    # G8_BL_GATE_V1: run the LP-recovery power cycle only when this boot's
    # DSI host init reported continuous splash OFF (allow_bl_update not
    # latched yet). When splash is on, brightness writes are accepted
    # directly (verified cold-boot 2026-12-23: AGNOS-style modeset with no
    # recovery latched BR:237/BR:182 and the UI rendered), so the recovery
    # cycle is pure overhead. Splash status unknown -> recover (old
    # behavior). A failure here leaves the panel driven but dark, so it must
    # not kill the bootstrap.
    splash = _continuous_splash_status()
    if splash == 1:
      lp_state = "skipped"
      print("G8_BL_GATE_V1 skip: continuous splash on, allow_bl_update latched",
            flush=True)
    else:
      lp_state = "ran" if splash == 0 else "ran:no-splash-line"
      print(f"G8_BL_GATE_V1 recover: continuous splash status={splash}",
            flush=True)
      try:
        lp_recover(drm, fd, connector_id, crtc_id, fb_id.value, selected_mode)
      except Exception as e:
        lp_state = f"failed:{type(e).__name__}"
        print(f"G8_LP_RECOVER_V1 FAIL {type(e).__name__}: {e}", flush=True)
    # Do NOT rmfb or destroy the dumb handle here. magic.py retains fd, so
    # this bootstrap FB remains valid until raylib replaces it / service exits.
    return {
      "connector_id": connector_id,
      "crtc_id": crtc_id,
      "fb_id": int(fb_id.value),
      "handle": int(handle),
      "pitch": int(pitch),
      "size": int(size),
      "lp_recover": lp_state,
    }
  finally:
    if enc_p:
      drm.drmModeFreeEncoder(enc_p)
    if conn_p:
      drm.drmModeFreeConnector(conn_p)
    drm.drmModeFreeResources(res_p)
