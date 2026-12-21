#!/usr/bin/env python3
"""Load-test the repacked PMV2 the way modeld_v2 does, before launching.

MODE=as-modeld mirrors modeld.py's device selection on non-AGNOS hardware
(DEV/QUEUE/WARP = CPU); MODE=qcom mirrors a comma device (everything QCOM --
what the pkl's parts record, and what the Adreno GPU here runs).
load_model(verify=True) executes every part's recorded reference frame on its
device, so a clean load also proves the GPU binaries run on this kernel.
Adapter construction additionally exercises the queue/device binding (the
LegacyModelAdapter init warm-up call feeds run_warp from the queue device).
"""
import os
import sys
import time

os.environ.setdefault("GMMU", "0")
sys.path.insert(0, "/userdata/openpilot")
sys.path.insert(0, "/userdata/openpilot/tinygrad_repo")

MODE = sys.argv[1] if len(sys.argv) > 1 else "as-modeld"
PKL = "/userdata/g8-work/models/pmv2_g8.pkl"
CAM_W, CAM_H = 2016, 1136

from openpilot.sunnypilot.modeld_v2.frame_fusion import fused_with_warp
from openpilot.sunnypilot.modeld_v2.helpers import load_model
from openpilot.sunnypilot.modeld_v2.model_adapters import get_model_adapter

comma = MODE == "qcom"
DEV = "QCOM" if comma else "CPU"
QUEUE_DEV = DEV
WARP_DEV = "QCOM" if comma else "CPU"  # metadata warp_dev=QCOM; modeld honors it only on comma hw

t0 = time.monotonic()
jits = load_model(PKL, extend=fused_with_warp(CAM_W, CAM_H, False))
print(f"[{MODE}] loaded in {time.monotonic() - t0:.1f}s")
meta = jits["metadata"]
policy_keys = [k for k in meta if k not in ("vision", "warp_dev")]
print(f"[{MODE}] metadata: {sorted(meta)} | policy keys: {policy_keys}")

t1 = time.monotonic()
adapter = get_model_adapter(jits, CAM_W, CAM_H, DEV, QUEUE_DEV, WARP_DEV, False)
print(f"[{MODE}] adapter built in {time.monotonic() - t1:.1f}s: {type(adapter).__name__}")
print(f"[{MODE}] combined={adapter._combined_model_type} vision={adapter._vision_input_names} "
      f"policy={adapter._policy_keys} on_policy={adapter._has_on_policy} "
      f"warp_frame_size={getattr(adapter, 'warp_frame_size', None)}")
print(f"[{MODE}] OK")