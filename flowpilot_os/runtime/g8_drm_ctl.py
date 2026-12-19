#!/usr/bin/env python3
"""G8_DRM_CTL_V1 — display-pipeline control channel for magic.py.

COMMA_PORT.md §55 (2026-12-18): parked-state power measurement shows the DSI
pipeline costs real power while the stack runs with the UI asleep (backlight
already 0): UT's stack delta is ~156 mA over its floor for ~20 core-% of
process CPU, while AGNOS's stack delta is ~12 mA (its screen-off panel state
sits inside its floor). This module adds a line-protocol control socket so
the pipeline can be blanked/restored manually (experiment) and later
automatically on the UI's sleep transitions:

  probe            JSON: live CRTC state + connector LP property + backlight
  blank            capture the live CRTC state, then turn the CRTC off (the
                   kernel does the same when the stack dies; lp_recover
                   proves CRTC off/on re-enables the panel via
                   dsi_panel_post_enable)
  unblank          restore the captured CRTC state; falls back to the
                   bootstrap FB + the connector's current matching mode if
                   raylib replaced the captured FB in the meantime
  status           result of the last command
  setlp <ENUM>     experimental: set the connector LP property raw (e.g. LP1)

Enabled only when magic.py sees G8_DRM_CTL=1. Socket: /tmp/g8-drm-ctl.sock.
EXPERIMENT code: blanking while raylib actively page-flips may interact with
the render loop — the §55 manual test sequence validates before any
automation on UI sleep transitions.
"""
import ctypes
import ctypes.util
import json
import os
import socket
import time

from g8_drm_bootstrap import (
  DRM_MODE_OBJECT_CONNECTOR,
  TARGET_H,
  TARGET_W,
  drmModeConnector,
  drmModeModeInfo,
  drmModeObjectProperties,
  drmModePropertyRes,
)

SOCK_PATH = "/tmp/g8-drm-ctl.sock"


class drmModeCrtc(ctypes.Structure):
  _fields_ = [
    ("crtc_id", ctypes.c_uint32),
    ("x", ctypes.c_uint32), ("y", ctypes.c_uint32),
    ("width", ctypes.c_uint32), ("height", ctypes.c_uint32),
    ("fb_id", ctypes.c_uint32),
    ("rotate", ctypes.c_uint8), ("softlinks", ctypes.c_uint8 * 2),
    ("mode_valid", ctypes.c_uint8),
    ("mode", drmModeModeInfo),
  ]


class DrmCtl:
  def __init__(self, drm_fd, boot_state):
    self.fd = drm_fd
    self.boot = dict(boot_state or {})
    self.saved = None
    self.last = {}
    drm = ctypes.CDLL(ctypes.util.find_library("drm") or "libdrm.so.2",
                      use_errno=True)
    self.drm = drm
    drm.drmModeGetCrtc.argtypes = [ctypes.c_int, ctypes.c_uint32]
    drm.drmModeGetCrtc.restype = ctypes.POINTER(drmModeCrtc)
    drm.drmModeFreeCrtc.argtypes = [ctypes.POINTER(drmModeCrtc)]
    drm.drmModeSetCrtc.argtypes = [
      ctypes.c_int, ctypes.c_uint32, ctypes.c_uint32,
      ctypes.c_uint32, ctypes.c_uint32,
      ctypes.POINTER(ctypes.c_uint32), ctypes.c_int,
      ctypes.POINTER(drmModeModeInfo),
    ]
    drm.drmModeSetCrtc.restype = ctypes.c_int
    drm.drmModeGetConnector.argtypes = [ctypes.c_int, ctypes.c_uint32]
    drm.drmModeGetConnector.restype = ctypes.POINTER(drmModeConnector)
    drm.drmModeFreeConnector.argtypes = [ctypes.POINTER(drmModeConnector)]
    drm.drmModeObjectGetProperties.argtypes = [ctypes.c_int, ctypes.c_uint32,
                                               ctypes.c_uint32]
    drm.drmModeObjectGetProperties.restype = ctypes.POINTER(drmModeObjectProperties)
    drm.drmModeFreeObjectProperties.argtypes = [ctypes.POINTER(drmModeObjectProperties)]
    drm.drmModeGetProperty.argtypes = [ctypes.c_int, ctypes.c_uint32]
    drm.drmModeGetProperty.restype = ctypes.POINTER(drmModePropertyRes)
    drm.drmModeFreeProperty.argtypes = [ctypes.POINTER(drmModePropertyRes)]
    drm.drmModeConnectorSetProperty.argtypes = [
      ctypes.c_int, ctypes.c_uint32, ctypes.c_uint32, ctypes.c_uint64]
    drm.drmModeConnectorSetProperty.restype = ctypes.c_int

  def _crtc(self):
    p = self.drm.drmModeGetCrtc(self.fd, int(self.boot["crtc_id"]))
    if not p:
      raise RuntimeError(f"drmModeGetCrtc errno={ctypes.get_errno()}")
    return p

  def _crtc_state(self):
    p = self._crtc()
    try:
      c = p.contents
      return {
        "crtc_id": int(c.crtc_id), "fb_id": int(c.fb_id),
        "x": int(c.x), "y": int(c.y),
        "width": int(c.width), "height": int(c.height),
        "mode_valid": int(c.mode_valid),
        "hdisplay": int(c.mode.hdisplay), "vdisplay": int(c.mode.vdisplay),
        "active": bool(c.mode_valid and c.fb_id),
      }
    finally:
      self.drm.drmModeFreeCrtc(p)

  def _lp_info(self):
    conn_id = int(self.boot["connector_id"])
    out = {"prop_id": None, "enums": {}, "current": None, "current_name": None}
    pr = self.drm.drmModeObjectGetProperties(self.fd, conn_id,
                                             DRM_MODE_OBJECT_CONNECTOR)
    if not pr:
      raise RuntimeError(f"drmModeObjectGetProperties errno={ctypes.get_errno()}")
    try:
      p = pr.contents
      for i in range(p.count_props):
        prop = self.drm.drmModeGetProperty(self.fd, p.props[i])
        if not prop:
          continue
        name = prop.contents.name.decode(errors="replace")
        if name == "LP":
          out["prop_id"] = int(p.props[i])
          out["current"] = int(p.prop_values[i])
          for j in range(prop.contents.count_enums):
            e = prop.contents.enums[j]
            out["enums"][e.name.decode(errors="replace")] = int(e.value)
          for n, v in out["enums"].items():
            if v == out["current"]:
              out["current_name"] = n
        self.drm.drmModeFreeProperty(prop)
        if out["prop_id"] is not None:
          break
    finally:
      self.drm.drmModeFreeObjectProperties(pr)
    return out

  def probe(self):
    st = self._crtc_state()
    try:
      st["lp"] = self._lp_info()
    except Exception as e:
      st["lp_error"] = f"{type(e).__name__}: {e}"
    try:
      with open("/sys/class/backlight/panel0-backlight/brightness") as f:
        st["backlight"] = int(f.read().strip())
    except Exception:
      pass
    st["blanked"] = self.saved is not None
    st["last"] = self.last
    return st

  def blank(self):
    crtc_id = int(self.boot["crtc_id"])
    p = self._crtc()
    try:
      c = p.contents
      fb = int(c.fb_id)
      if fb == 0:
        # Idempotent re-assert: already off (or raylib hasn't re-modeset).
        self.last = {"action": "crtc_off", "ok": True,
                     "note": "already blanked", "ts": time.time()}
        return self.last
      m = drmModeModeInfo()
      ctypes.memmove(ctypes.byref(m), ctypes.byref(c.mode), ctypes.sizeof(m))
      self.saved = {
        "crtc_id": crtc_id, "conn_id": int(self.boot["connector_id"]),
        "fb_id": fb, "x": int(c.x), "y": int(c.y), "mode": m,
      }
    finally:
      self.drm.drmModeFreeCrtc(p)
    ctypes.set_errno(0)
    rc = self.drm.drmModeSetCrtc(self.fd, crtc_id, 0, 0, 0, None, 0, None)
    self.last = {
      "action": "crtc_off", "rc": rc,
      "errno": ctypes.get_errno() if rc else 0,
      "saved_fb": self.saved["fb_id"],
      "saved_mode": f"{self.saved['mode'].hdisplay}x{self.saved['mode'].vdisplay}",
      "ts": time.time(),
    }
    self.last["ok"] = rc == 0
    return self.last

  def unblank(self):
    if self.saved is None:
      return {"ok": False, "error": "not blanked"}
    s = self.saved
    conn = ctypes.c_uint32(s["conn_id"])
    ctypes.set_errno(0)
    rc = self.drm.drmModeSetCrtc(self.fd, s["crtc_id"], s["fb_id"], s["x"],
                                 s["y"], ctypes.byref(conn), 1,
                                 ctypes.byref(s["mode"]))
    note = "saved_state"
    if rc != 0:
      # Fallback: bootstrap FB (kept valid until magic.py exits) + the
      # connector's current TARGET mode.
      e1 = ctypes.get_errno()
      cp = self.drm.drmModeGetConnector(self.fd, s["conn_id"])
      if cp:
        try:
          c = cp.contents
          for j in range(c.count_modes):
            m = c.modes[j]
            if int(m.hdisplay) == TARGET_W and int(m.vdisplay) == TARGET_H:
              fb = int(self.boot.get("fb_id", 0))
              ctypes.set_errno(0)
              rc = self.drm.drmModeSetCrtc(self.fd, s["crtc_id"], fb, 0, 0,
                                           ctypes.byref(conn), 1,
                                           ctypes.byref(m))
              note = f"boot_fb_fallback(first_err={e1})"
              break
        finally:
          self.drm.drmModeFreeConnector(cp)
    self.last = {
      "action": "crtc_on", "rc": rc,
      "errno": ctypes.get_errno() if rc else 0,
      "fb": s["fb_id"], "note": note, "ts": time.time(),
    }
    self.last["ok"] = rc == 0
    if rc == 0:
      self.saved = None
    return self.last

  def set_lp(self, enum_name):
    info = self._lp_info()
    if enum_name not in info["enums"]:
      raise RuntimeError(f"LP enum {enum_name!r} not found (have {sorted(info['enums'])})")
    prop_id = info["prop_id"]
    ctypes.set_errno(0)
    rc = self.drm.drmModeConnectorSetProperty(self.fd,
                                              int(self.boot["connector_id"]),
                                              prop_id, info["enums"][enum_name])
    self.last = {"action": f"setlp {enum_name}", "rc": rc,
                 "errno": ctypes.get_errno() if rc else 0, "ts": time.time()}
    self.last["ok"] = rc == 0
    return self.last


def serve(drm_fd, boot_state):
  try:
    os.unlink(SOCK_PATH)
  except FileNotFoundError:
    pass
  srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
  srv.bind(SOCK_PATH)
  srv.listen(4)
  ctl = DrmCtl(drm_fd, boot_state)
  print(f"G8_DRM_CTL_V1 listening on {SOCK_PATH} "
        f"boot={ {k: ctl.boot.get(k) for k in ('connector_id', 'crtc_id', 'fb_id')} }",
        flush=True)
  while True:
    try:
      client, _ = srv.accept()
    except Exception:
      continue
    try:
      client.settimeout(5)
      data = b""
      while not data.endswith(b"\n"):
        chunk = client.recv(512)
        if not chunk:
          break
        data += chunk
      cmd = data.decode(errors="replace").strip()
      t0 = time.time()
      if cmd == "probe":
        reply = ctl.probe()
      elif cmd == "blank":
        reply = ctl.blank()
      elif cmd == "unblank":
        reply = ctl.unblank()
      elif cmd == "status":
        reply = dict(ctl.last)
      elif cmd.startswith("setlp "):
        reply = ctl.set_lp(cmd.split(None, 1)[1].strip())
      elif cmd == "":
        reply = {"ok": False, "error": "empty command"}
      else:
        reply = {"ok": False, "error": f"unknown command: {cmd}",
                 "valid": ["probe", "blank", "unblank", "status", "setlp <ENUM>"]}
      reply["cmd"] = cmd
      reply["ms"] = int((time.time() - t0) * 1000)
      client.sendall((json.dumps(reply) + "\n").encode())
    except Exception as e:
      try:
        client.sendall((json.dumps({"ok": False,
                                    "error": f"{type(e).__name__}: {e}"}) + "\n").encode())
      except Exception:
        pass
    finally:
      try:
        client.close()
      except Exception:
        pass