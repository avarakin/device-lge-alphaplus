#!/usr/bin/env python3
"""g8_dmonitoringmodeld.py — out-of-tree G8 entry for the stock dmonitoringmodeld.

Mirrors runtime/modeld_bootstrap.py (§18) for the stock DMS daemon: the tree's
load_oob (selfdrive/modeld/helpers.py) picks the QCOM device only when the
/AGNOS marker file exists — this port has none (ro rootfs; §14 rejects the
fake-identity route), so it would default to CPU:LLVM. Instead, flip the
helpers module's AGNOS global INSIDE THIS PROCESS ONLY before the daemon's
model load runs: load_oob then queues on the Adreno. Everything the QCOM
runtime needs is already launcher-global: a630 relabel (g8_touch_fix.pth),
libllvm-qcom (LD_LIBRARY_PATH qcomcl/), dcache_flush (CC=runtime/cc-clang).
GMMU=0 mirrors modeld.py (set before the tinygrad import). Tree untouched.

Invoked by runtime/g8-manager.py via the proc module redirect (qcom mode).
The manager's launcher contract is import_module(proc) -> mod.main(), so ALL
of the setup + runpy lives in main(). The previous module-level runpy version
ran the daemon inside the import call and, on every clean stop (SIGINT caught
by the tree's guard -> import "completes"), hit mod.main() -> AttributeError,
which the manager logged as a crash (restart churn, COMMA_PORT.md §48).
The cpu fallback (G8_DMS_DEV=cpu) runs the tree entrypoint unmodified.
"""
import runpy

import os


def main():
  os.environ.setdefault("GMMU", "0")

  try:
    import openpilot.selfdrive.modeld.helpers as _h
    _h.AGNOS = True  # in-process device-selection flip -> load_oob DEV=QCOM
  except Exception as e:  # never brick the daemon over the flip
    print(f"g8_dmonitoringmodeld: AGNOS flip failed ({e!r}); running tree entry",
          flush=True)

  runpy.run_path("/userdata/openpilot/openpilot/selfdrive/modeld/dmonitoringmodeld.py",
                 run_name="__main__")
