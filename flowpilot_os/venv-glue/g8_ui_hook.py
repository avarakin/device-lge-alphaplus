# g8_ui_hook.py — meta_path overlay hook for the G8/Ubuntu Touch port.
#
# The openpilot tree at /userdata/openpilot stays git-pristine; G8 UI
# adaptations ship as full-module replacements here, loaded via a
# MetaPathFinder that the venv's g8_ui_overlay.pth imports at interpreter
# startup. Only the exact module names in _MAP are redirected — everything
# else (including all tree submodules these files import) resolves normally.
#
# Source of truth: /tmp/opencode/g8delta/ui-overlay/ (host) ->
# /userdata/g8-work/ui-overlay/ (phone). Adapted from the AGNOS fork
# (commits db0c6cb1b..a9a1b9d41, battery_status.py + home.py +
# hud_renderer.py deltas).
import os
import sys
import importlib.abc
import importlib.util

OVERLAY_DIR = "/userdata/g8-work/ui-overlay"

_MAP = {
  "openpilot.selfdrive.ui.onroad.battery_status": "battery_status.py",
  "openpilot.selfdrive.ui.layouts.home": "home.py",
  "openpilot.selfdrive.ui.onroad.hud_renderer": "hud_renderer.py",
}


class _G8OverlayFinder(importlib.abc.MetaPathFinder):
  def find_spec(self, fullname, path=None, target=None):
    fname = _MAP.get(fullname)
    if fname is None:
      return None
    src = os.path.join(OVERLAY_DIR, fname)
    if not os.path.exists(src):
      return None
    return importlib.util.spec_from_file_location(fullname, src)


def _install():
  if not any(isinstance(f, _G8OverlayFinder) for f in sys.meta_path):
    sys.meta_path.insert(0, _G8OverlayFinder())


_install()