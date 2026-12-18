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
  2. screen-blank hooks — AGNOS parity for the idle display timeout:
     a) openpilot.common.hardware: after load, patch the HARDWARE instance's
        set_display_power/set_screen_brightness/get_screen_brightness to write
        the panel0-backlight sysfs (HardwarePc's base methods are no-ops).
        Port of AGNOS's system/hardware/g8/hardware.py implementation.
     b) openpilot.selfdrive.ui.ui_state: after load, set the module's PC
        global to False so the wakefulness trigger
          self._set_awake(ui_state.ignition or not interaction_timeout or PC)
        evaluates like AGNOS: offroad idle 30 s -> sleep -> display power off
        (bl_power=4) + rendering stops; touch resets the timer; ignition (and
        the 10 s onroad timeout) keep the screen on. PC occurs exactly twice
        in the file (import + this trigger), so the global flip is surgical.

Removing the shims: delete this file (or the pandad-shim directory — hook 1
no-ops without it) and restart g8-sunny.
"""

import hashlib
import importlib.abc
import importlib.machinery
import importlib.util
import os
import sys

# ---------------------------------------------------------------- pandad shim

_TARGET = "openpilot.selfdrive.pandad.pandad"
_SHIM_FILE = "/userdata/g8-work/pandad-shim/pandad.py"
_TREE_FILE = "/userdata/openpilot/openpilot/selfdrive/pandad/pandad.py"
_BASELINE_MD5 = "2fb0664c9b3c5c91211ac62ca138d18c"

# ------------------------------------------------------------- screen-blank

_HW_MODULE = "openpilot.common.hardware"
_UI_STATE_MODULE = "openpilot.selfdrive.ui.ui_state"
_UI_STATE_MD5 = "689c5d51cddb5dc235b031bc380f27c1"
_BL_ROOT = "/sys/class/backlight"
_BL_PRIMARY = "panel0-backlight"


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


def _post_ui_state(module) -> None:
    src = getattr(module, "__file__", None)
    if src is None or _md5(src) != _UI_STATE_MD5:
        print(f"[g8-shim] screen-blank ui_state patch INACTIVE: {src} md5 drift "
              "(UI stays always-awake)", file=sys.stderr)
        return
    # PC occurs exactly twice in the baseline file (import + the wakefulness
    # trigger); flipping the module global is the whole patch.
    module.PC = False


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