#!/usr/bin/env python3
"""modeld_bootstrap.py — OS-side qcom-mode entry for sunnypilot modeld_v2.

The G8 rootfs is read-only and has no /AGNOS marker, so the tree computes
COMMA_HARDWARE=False and modeld_v2 would queue everything on CPU devices --
wrong for this phone (the pkl's parts are compiled for QCOM, and FlowPilot's
proven config on the G8 is qcom device mode). This bootstrap rebinds
openpilot.common.hardware.COMMA_HARDWARE=True *inside the modeld process
only*, before modeld.py's top-level `from openpilot.common.hardware import
COMMA_HARDWARE` executes, then runs modeld.py as __main__ via runpy.

PC stays True: it is snapshotted at hardware-module import time (before the
rebind), which keeps Paths.model_root() on the comma_home branch
(/root/.comma/media/0/models) and every log/stats path where the rest of the
stack writes. The tree, the venv and all other daemons run exactly as shipped.

Invoked by runtime/shimbin/python3 (PATH shim) when the tree's ./modeld
wrapper execs modeld.py.

Usage: python3 modeld_bootstrap.py <path-to-modeld.py> [args...]
"""
import os
import runpy
import sys

if len(sys.argv) < 2:
  sys.exit("usage: modeld_bootstrap.py <modeld.py> [args...]")

script = os.path.abspath(sys.argv[1])

try:
  import openpilot.common.hardware as _hw
except ModuleNotFoundError:
  sys.path.insert(0, "/userdata/openpilot")
  import openpilot.common.hardware as _hw

_hw.COMMA_HARDWARE = True

# modeld.py's __main__ block expects argv[0] to be its own path
sys.argv = sys.argv[1:]

runpy.run_path(script, run_name="__main__")