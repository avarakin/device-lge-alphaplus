#!/usr/bin/env python3
"""Per-part check diagnostic: rebuild each PMV2 PlainJit with verify=False and
run its recorded reference frame manually, printing the actual deviation from
the compile-time reference instead of raising ArtifactMismatch. Tells us which
part fails and whether the delta is float drift (tiny) or real incompatibility."""
import os
import sys

os.environ.setdefault("GMMU", "0")
sys.path.insert(0, "/userdata/openpilot")
sys.path.insert(0, "/userdata/openpilot/tinygrad_repo")

import numpy as np
from openpilot.sunnypilot.modeld_v2.helpers import read_parts, PlainJit, _dtype
from tinygrad import Tensor
from tinygrad.helpers import flatten

PKL = "/userdata/g8-work/models/pmv2_g8.pkl"

parts, extras = read_parts(PKL)
for key, (header, blob) in parts.items():
  jit = PlainJit(header, blob, None, False, {})
  check = header.get("check")
  if not check:
    print(f"{str(key):14s} no check section")
    continue

  def array(stored):
    return np.frombuffer(blob[slice(*stored["data"])], dtype=np.dtype(stored["dtype"])).reshape(stored["shape"]).copy()

  kwargs: dict = {}
  for path, stored, device in check["inputs"]:
    tensor = Tensor(array(stored), device=device).realize()
    kwargs[path[0]] = tensor if len(path) == 1 else {**kwargs.get(path[0], {}), path[1]: tensor}
  result = jit(**kwargs)
  outputs = kwargs[check["output_container"]].values() if check.get("output_container") else flatten(result)
  print(f"{str(key):14s} outputs={len(list(outputs))}")
  for index, (got_t, stored) in enumerate(zip([t.numpy() for t in outputs], check["outputs"], strict=True)):
    expected = array(stored)
    if got_t.shape != expected.shape:
      print(f"  out {index}: SHAPE MISMATCH got {got_t.shape} want {expected.shape}")
      continue
    diff = np.abs(got_t.astype(np.float64) - expected.astype(np.float64))
    denom = np.maximum(np.abs(expected.astype(np.float64)), 1e-9)
    ok = np.allclose(got_t, expected, rtol=1e-3, atol=1e-3, equal_nan=True)
    nan_match = (np.isnan(got_t) == np.isnan(expected)).all()
    print(f"  out {index}: shape={got_t.shape} allclose(1e-3)={ok} nan_pattern_match={nan_match} "
          f"max_abs_diff={diff.max():.3e} max_rel_diff={(diff / denom).max():.3e}")