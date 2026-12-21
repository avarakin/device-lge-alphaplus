#!/usr/bin/env python3
"""Compile the G8 camera warp (2016x1136) for the PMV2 bundle.

Mirrors openpilot/sunnypilot/modeld_v2/compile_warp.py --split-frames, except
the transforms are separate tfm/big_tfm (3,3) inputs instead of a stacked
M_inv -- matching the warp parts the PMV2 bundle ships and the call signature
LegacyModelAdapter.run() uses:
    run_warp(tfm=..., big_tfm=..., frame=..., big_frame=...)
Uses the tree's own compiler machinery (plain_artifact_compiler + helpers).
Run with the CI qcom env flags (GMMU IMAGE FLOAT16 NOLOCALS JIT_BATCH_SIZE
OPENPILOT_HACKS) so codegen conventions match the bundle's kernels.
"""
import sys

import numpy as np

sys.path.insert(0, "/userdata/openpilot")
sys.path.insert(0, "/userdata/openpilot/tinygrad_repo")

# The SM8150's Adreno 640v2 reports chip_id bytes (6,4,0) -> arch "a640", but
# tinygrad's qcom compiler lineage only accepts "a630" -- the canonical target
# (compiler_qcom hardcodes chip_id 0x6030001 when compiling on aarch64, and CI
# compiles a630 binaries for every comma device). Adreno 640v2 is the same a6xx
# ISA family, so report the canonical a630 chip_id for this compile-only run.
# The patch must land before ANY import can instantiate the QCOM device (the
# instance caches its arch); the tree, the venv and the runtime device stay
# untouched -- this affects the capture process only.
import tinygrad.runtime.ops_qcom as _oq

_orig_kgsl_init = _oq.KGSLIface.__init__

def _a630_kgsl_init(self, dev, device_id):
  _orig_kgsl_init(self, dev, device_id)
  self.chip_id = 0x06030001  # (6,3,0) -> arch "a630"

_oq.KGSLIface.__init__ = _a630_kgsl_init

FRAME = "2016,1136,2048,1152,576,4608000"  # get_nv12_info(2016, 1136)
# Model input WxH = MEDMODEL_INPUT_SIZE (what CI compiles the bundle warps with):
# make_frame_prepare emits [6, model_h//2, model_w//2] per frame -> [6, 128, 256],
# and the 2-frame stack is exactly the PMV2 vision input [1, 12, 128, 256].
WARP_TO = "512x256"
OUT = "/userdata/g8-work/models/driving_warp_2016x1136_g8.pkl"

from examples.openpilot.compile_warp import make_frame_prepare, parse_frame, parse_size
from openpilot.sunnypilot.modeld_v2.helpers import PlainJit, write_bundle
from openpilot.sunnypilot.modeld_v2.plain_artifact_compiler import (capture_frame,
                                                                    record_kernel_linear,
                                                                    serialize_jit)
from tinygrad import Device, Tensor, TinyJit

frame = parse_frame(FRAME)
warp = make_frame_prepare(frame, *parse_size(WARP_TO))

rng = np.random.default_rng(42)
frames = rng.integers(0, 256, (2, frame.size), dtype=np.uint8)
tfm_np = (rng.standard_normal((3, 3)) * 8).astype(np.float32)
big_tfm_np = (rng.standard_normal((3, 3)) * 8).astype(np.float32)

run = TinyJit(lambda tfm, big_tfm, frame, big_frame:
              Tensor.stack(warp(frame, tfm), warp(big_frame, big_tfm)), prune=True)
inputs = {"frame": Tensor(frames[0], device=Device.DEFAULT).realize(),
          "big_frame": Tensor(frames[1], device=Device.DEFAULT).realize(),
          "tfm": Tensor(tfm_np, device=Device.DEFAULT).realize(),
          "big_tfm": Tensor(big_tfm_np, device=Device.DEFAULT).realize()}
specs = {"frame": ((frame.size,), "|u1", Device.DEFAULT),
         "big_frame": ((frame.size,), "|u1", Device.DEFAULT),
         "tfm": ((3, 3), "<f4", Device.DEFAULT),
         "big_tfm": ((3, 3), "<f4", Device.DEFAULT)}

with record_kernel_linear() as recorded:
  run(**inputs)
  run(**inputs)
  check, _ = capture_frame(run, inputs)
assert len(recorded) == 1, f"expected one captured kernel list, got {len(recorded)}"

part = serialize_jit(run, recorded[0], check)
PlainJit(*part)  # sanity: the part loads and verifies on-device
write_bundle(OUT, {"run": part}, {"input_specs": specs, "metadata": {}})
print(f"Saved warp to {OUT} ({len(part[0]['calls'])} kernels, device={Device.DEFAULT})")