#!/usr/bin/env python3
"""g8-manager.py — out-of-tree manager entry: unified DMS switch (§50).

G8_DMS_ENABLE=1 -> ON/BAU: flips dmonitoringmodeld+dmonitoringd on (tree
default is disabled on this PC port) and redirects dmonitoringmodeld to
runtime/g8_dmonitoringmodeld.py (qcom); driver camera stays on; real DMS
gates engagement on driver presence (lockout/alerts).
G8_DMS_ENABLE=0 -> OFF: daemons stay disabled; the launcher turns the driver
camera off (DISABLE_DRIVER=1) and runs runtime/g8_dms_stub.py, which publishes
stand-in driverMonitoringState + cabinCameraState @20Hz valid=True so
selfdrived doesn't trip commIssue/cameraMalfunction (both NO_ENTRY -> no
engagement). Code default is ON; the deployment is CONFIGURED OFF via
g8-sunny.service Environment=G8_DMS_ENABLE=0 (2026-12-17 user decision).

Tree gating (process_config.py): dmonitoringmodeld/dmonitoringd are
`enabled=(WEBCAM or not PC)` — PC=True on this port (no /AGNOS marker; §14
rejects the fake-identity route because it flips COMMA_HARDWARE stack-wide)
and USE_WEBCAM is unusable (it would swap native camerad for webcamerad).
This wrapper flips just those two procs before the real manager runs — the
established OS-side pattern (§14 camerad symlink, §18 modeld bootstrap).

dmonitoringmodeld's module is additionally redirected to
runtime/g8_dmonitoringmodeld.py, which flips the tree helpers' AGNOS global
in-process so load_oob queues on the Adreno (G8_DMS_DEV=qcom; the §18
modeld_bootstrap pattern). G8_DMS_DEV=cpu runs the tree entrypoint unmodified
(the stock load_oob then picks CPU:LLVM, matching a CPU-compiled artifact).
G8_DMS_DEV must match how the artifacts in selfdrive/modeld/models/ were
compiled (model + warp are one device — see models/compile_dms_g8.sh).

Tree, venv and all other daemons run exactly as shipped.
"""
import os
import runpy
import sys

sys.path.insert(0, "/userdata/openpilot")

import openpilot.system.manager.process_config as pc

# ======================= UNIFIED DMS SWITCH (§50) =======================
# One switch, read here AND by launch-g8-ut.sh — the launcher always exports
# it (default below), so the env is the single source of truth and the two
# readers cannot diverge:
#   G8_DMS_ENABLE=1  ON / BAU: driver camera on, both DMS daemons flipped on,
#                    real driver monitoring gates engagement (driver present).
#   G8_DMS_ENABLE=0  OFF:     launcher exports DISABLE_DRIVER=1 (camera off),
#                    daemons stay disabled, launcher runs g8_dms_stub.py
#                    (stand-in driverMonitoringState + cabinCameraState @20Hz
#                    valid=True) so engagement still works without DMS.
#                    Necessity verified 2026-12-17: with both services dead,
#                    selfdrived trips commIssue (selfdrived.py:447-454) and
#                    cameraMalfunction (selfdrived.py:424-425) — both NO_ENTRY
#                    -> state.py:78-81 keeps engagement disabled.
# Code default: ON (BAU). Deployment configured OFF via
# g8-sunny.service Environment=G8_DMS_ENABLE=0 (2026-12-17 user decision).
# FLIP BACK TO BAU: remove that Environment line (or set it to 1), then
# systemctl daemon-reload && systemctl restart g8-sunny.service.
# The §35 shim (runtime/g8_dmonitoringmodeld.py, main()-contract-fixed) +
# compiled model artifacts stay on disk for when ON is wanted.
DMS_ENABLE_DEFAULT = "1"
# ========================================================================

DMS_ENABLED = os.environ.get("G8_DMS_ENABLE", DMS_ENABLE_DEFAULT) == "1"
DMS_DEV = os.environ.get("G8_DMS_DEV", "qcom")
patched = []
# managed_processes is a dict {name: ProcessConfig} (all 55, no enabled filter)
if DMS_ENABLED:
  for name in ("dmonitoringmodeld", "dmonitoringd"):
    p = pc.managed_processes.get(name)
    if p is not None:
      p.enabled = True
      patched.append(name)
      if name == "dmonitoringmodeld" and DMS_DEV == "qcom":
        p.module = "g8_dmonitoringmodeld"  # $WORK/runtime is on PYTHONPATH

if DMS_ENABLED:
  print(f"[g8-ut] DMS switch: ON (BAU): enabled {patched} (dev={DMS_DEV})", flush=True)
else:
  print("[g8-ut] DMS switch: OFF: daemons disabled, driver camera off "
        "(DISABLE_DRIVER=1); launcher runs g8_dms_stub.py for engage-safe "
        "stand-ins (COMMA_PORT.md §50)", flush=True)

runpy.run_path("/userdata/openpilot/openpilot/system/manager/manager.py", run_name="__main__")