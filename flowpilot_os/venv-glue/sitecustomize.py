"""sitecustomize.py — G8/Ubuntu Touch out-of-tree import shims (venv-wide).

Loaded automatically by CPython's site module at interpreter startup (before
any openpilot code), so the hooks below are registered for every venv python
process. Kept surgical on purpose: each hook matches exactly one module name,
and every hook that reinterprets tree code is md5-baseline-guarded — on tree
drift it disables itself (stock behavior) instead of running stale logic.

Hooks installed (rationale + measurements: COMMA_PORT.md §30/§31):
  1. pandad retry-sleep shim — /userdata/g8-work/pandad-shim/pandad.py
     replaces openpilot.selfdrive.pandad.pandad while the tree file's md5
     matches the baseline. Fixes the no-panda hot retry loop (~86% of a core)
     and its cloudlog flood (~18% on logmessaged). AGNOS fork fix, ported.
  2. backlight sysfs port — openpilot.common.hardware: after load, patch the
     HARDWARE instance's set_display_power/set_screen_brightness/
     get_screen_brightness to write the panel0-backlight sysfs (HardwarePc's
     base methods are no-ops). Port of AGNOS's system/hardware/g8/hardware.py
     implementation.
  3. idle-blank bridge — openpilot.selfdrive.ui.ui_state: after load (md5
     guarded), wrap Device._set_awake so the UI's sleep/wake transitions
     drive magic.py's G8_DRM_CTL_V1 control socket (/tmp/g8-drm-ctl.sock):
     sleep -> "blank" (CRTC off), wake -> "unblank" (restore, retry + log).
     Validated 2026-12-18 (COMMA_PORT.md §55): blanking the DSI pipeline
     while the UI sleeps saves ~100-110 mA parked (~25% of stack-up draw).
     The old screen-blank PC-flip patch is obsolete — the tree's §31
     wakefulness logic ("PC and not G8") now owns the sleep decision, and
     the flip was a no-op after §31; the hook baseline moved with it.

Removing the shims: delete this file (or the pandad-shim directory — hook 1
no-ops without it) and restart g8-sunny.
"""

import hashlib
import importlib.abc
import importlib.machinery
import importlib.util
import json
import os
import socket
import sys
import threading
import time

# ---------------------------------------------------------------- pandad shim

_TARGET = "openpilot.selfdrive.pandad.pandad"
_SHIM_FILE = "/userdata/g8-work/pandad-shim/pandad.py"
_TREE_FILE = "/userdata/openpilot/openpilot/selfdrive/pandad/pandad.py"
_BASELINE_MD5 = "2fb0664c9b3c5c91211ac62ca138d18c"

# ------------------------------------------------- backlight sysfs + idle-blank

_HW_MODULE = "openpilot.common.hardware"
_UI_STATE_MODULE = "openpilot.selfdrive.ui.ui_state"
_UI_STATE_MD5 = "a8c5f6f88e81fbfa89a7a7b9f6190cdf"
_BL_ROOT = "/sys/class/backlight"
_BL_PRIMARY = "panel0-backlight"
_CTL_SOCK = "/tmp/g8-drm-ctl.sock"


def _md5(path: str) -> str:
    h = hashlib.md5()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _tree_drifted() -> bool:
    try:
        return _md5(_TREE_FILE) != _BASELINE_MD5
    except OSError:
        return True


class _PandadShimFinder(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname, path=None, target=None):
        if fullname != _TARGET:
            return None
        if _tree_drifted():
            return None  # stock module imports instead
        if not os.path.isfile(_SHIM_FILE):
            return None
        return importlib.util.spec_from_file_location(fullname, _SHIM_FILE)


# ------------------------------------------------- backlight sysfs (AGNOS port)


def _backlight_dir():
    primary = os.path.join(_BL_ROOT, _BL_PRIMARY)
    if os.path.isdir(primary):
        return primary
    try:
        for name in sorted(os.listdir(_BL_ROOT)):
            return os.path.join(_BL_ROOT, name)
    except OSError:
        pass
    return None


def _bl_write(path: str, value) -> None:
    try:
        with open(path, "w") as f:
            f.write(f"{value}\n")
    except OSError:
        pass


def _hw_set_display_power(on: bool) -> None:
    b = _backlight_dir()
    if b is None:
        return
    _bl_write(os.path.join(b, "bl_power"), 0 if on else 4)


def _hw_set_screen_brightness(percentage) -> None:
    b = _backlight_dir()
    if b is None:
        return
    try:
        with open(os.path.join(b, "max_brightness")) as f:
            mx = int(f.read())
        val = max(0, min(mx, int(mx * float(percentage) / 100.0)))
        _bl_write(os.path.join(b, "brightness"), val)
    except (OSError, ValueError):
        pass


def _hw_get_screen_brightness() -> int:
    b = _backlight_dir()
    if b is None:
        return 0
    try:
        with open(os.path.join(b, "brightness")) as f:
            cur = int(f.read())
        with open(os.path.join(b, "max_brightness")) as f:
            mx = max(1, int(f.read()))
        return int(cur * 100 / mx)
    except (OSError, ValueError):
        return 0


def _post_hardware(module) -> None:
    hw = getattr(module, "HARDWARE", None)
    if hw is None or getattr(hw, "_g8_bl_patched", False):
        return
    hw.set_display_power = _hw_set_display_power
    hw.set_screen_brightness = _hw_set_screen_brightness
    hw.get_screen_brightness = _hw_get_screen_brightness
    hw._g8_bl_patched = True


def _ctl_send(cmd: str, retries: int = 2) -> bool:
    """Fire-and-log a command on magic.py's control socket; True if ok.

    No-op (False) when the socket is absent — the G8_DRM_CTL gate in the
    launcher decides whether the bridge is live.
    """
    if not os.path.exists(_CTL_SOCK):
        return False
    for _ in range(max(1, retries)):
        try:
            s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            s.settimeout(2.0)
            s.connect(_CTL_SOCK)
            s.sendall((cmd + "\n").encode())
            data = s.recv(4096)
            s.close()
            if json.loads(data.decode()).get("ok"):
                return True
        except Exception:
            pass
        time.sleep(0.3)
    return False


_BLANK_SEQ_DELAYS = (0.0, 3.0, 5.0, 10.0, 20.0)


def _blank_sequence(dev) -> None:
    """Re-assert blank after the UI sleeps.

    raylib can re-modeset the CRTC right after the sleep transition (observed
    2026-12-18: single blank undone within seconds), so re-send over ~38 s;
    blank() is idempotent on the live CRTC state. Abort as soon as the UI is
    awake again (wake path owns the display then).
    """
    results = []
    for d in _BLANK_SEQ_DELAYS:
        if d:
            time.sleep(d)
        if getattr(dev, "_awake", True):
            break
        results.append(_ctl_send("blank", retries=1))
    print(f"[g8-idle-blank] sleep -> blank seq ok={results}", file=sys.stderr)


def _post_ui_state(module) -> None:
    src = getattr(module, "__file__", None)
    if src is None or _md5(src) != _UI_STATE_MD5:
        print(f"[g8-shim] idle-blank ui_state hook INACTIVE: {src} md5 drift",
              file=sys.stderr)
        return
    dev = getattr(module, "Device", None)
    orig = getattr(dev, "_set_awake", None) if dev is not None else None
    if orig is None or getattr(orig, "_g8_idle_blank", False):
        return

    def _set_awake(self, on, _ui_state=None, _orig=orig):
        was = getattr(self, "_awake", None)
        r = _orig(self, on, _ui_state)
        now = getattr(self, "_awake", None)
        if was is not None and now is not None and now != was \
                and os.path.exists(_CTL_SOCK):
            if was and not now:
                threading.Thread(target=_blank_sequence, args=(self,),
                                 daemon=True).start()
            else:
                ok = _ctl_send("unblank", retries=4)
                print(f"[g8-idle-blank] wake -> unblank ok={ok}", file=sys.stderr)
        return r

    _set_awake._g8_idle_blank = True
    dev._set_awake = _set_awake
    print("[g8-shim] idle-blank ui_state hook ACTIVE (sleep -> blank / "
          "wake -> unblank via G8_DRM_CTL)", file=sys.stderr)


class _PostLoadLoader(importlib.abc.Loader):
    """Delegates to the original loader, then runs a post-import patch."""

    def __init__(self, inner, post):
        self._inner = inner
        self._post = post

    def create_module(self, spec):
        if hasattr(self._inner, "create_module"):
            return self._inner.create_module(spec)
        return None

    def exec_module(self, module):
        self._inner.exec_module(module)
        try:
            self._post(module)
        except Exception as e:  # never break the import itself
            print(f"[g8-shim] post-import patch failed for {module.__name__}: {e}",
                  file=sys.stderr)

    def is_package(self, fullname):
        if hasattr(self._inner, "is_package"):
            return self._inner.is_package(fullname)
        return False


class _G8ScreenFinder(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname, path=None, target=None):
        if fullname == _HW_MODULE:
            post = _post_hardware
        elif fullname == _UI_STATE_MODULE:
            post = _post_ui_state
        else:
            return None
        # PathFinder (not importlib.util.find_spec) — no meta_path recursion.
        spec = importlib.machinery.PathFinder.find_spec(fullname, path)
        if spec is None or spec.loader is None:
            return None
        spec.loader = _PostLoadLoader(spec.loader, post)
        return spec


# ------------------------------------------------------------------ install


def _install() -> None:
    if not any(isinstance(f, _PandadShimFinder) for f in sys.meta_path):
        sys.meta_path.insert(0, _PandadShimFinder())
        if _tree_drifted() and os.path.isfile(_SHIM_FILE):
            print(f"[g8-shim] pandad shim INACTIVE: {_TREE_FILE} md5 != "
                  f"{_BASELINE_MD5} (using stock pandad)", file=sys.stderr)
    if not any(isinstance(f, _G8ScreenFinder) for f in sys.meta_path):
        sys.meta_path.insert(0, _G8ScreenFinder())


_install()