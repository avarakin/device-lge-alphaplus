#!/usr/bin/env python3
"""Exact mirror of the PlainJit verify check, with verbose deltas instead of
ArtifactMismatch -- shows which part/output deviates and by how much, so we can
decide whether the delta is float-order drift (safe to re-baseline the
compile-time reference on this GPU) or a real incompatibility."""
import os
import sys

os.environ.setdefault("GMMU", "0")
sys.path.insert(0, "/userdata/openpilot")
sys.path.insert(0, "/userdata/openpilot/tinygrad_repo")

import numpy as np
from openpilot.sunnypilot.modeld_v2.helpers import read_parts, PlainJit, _device, flatten
from tinygrad import Tensor

PKL = "/userdata/g8-work/models/pmv2_g8.pkl"
parts, _ = read_parts(PKL)

for key, (header, blob) in parts.items():
  jit = PlainJit(header, blob, None, False, {})
  check = header.get("check")
  if not check:
    print(f"{str(key):14s} no check")
    continue

  def array(stored):
    return np.frombuffer(blob[slice(*stored["data"])], dtype=np.dtype(stored["dtype"])).reshape(stored["shape"]).copy()

  kwargs: dict = {}
  for path, stored, device in check["inputs"]:
    tensor = Tensor(array(stored), device=_device(device, None)).realize()
    kwargs[path[0]] = tensor if len(path) == 1 else {**kwargs.get(path[0], {}), path[1]: tensor}
  result = jit(**kwargs)
  outputs = kwargs[check["output_container"]].values() if check["output_container"] else flatten(result)
  print(f"{str(key):14s} ({len(check['outputs'])} refs)")
  for index, (got_t, stored) in enumerate(zip([t.numpy() for t in outputs], check["outputs"], strict=True)):
    expected = array(stored)
    if got_t.shape != expected.shape:
      print(f"  out {index}: SHAPE MISMATCH got {got_t.shape} want {expected.shape}")
      continue
    g, e = got_t.astype(np.float64), expected.astype(np.float64)
    d = np.abs(g - e)
    ok = np.allclose(got_t, expected, rtol=1e-3, atol=1e-3, equal_nan=True)
    print(f"  out {index}: shape={got_t.shape} allclose={ok} max_abs={d.max():.3e} "
          f"max_rel={(d / np.maximum(np.abs(e), 1e-12)).max():.3e} mean_abs={d.mean():.3e} "
          f"nan got/want={int(np.isnan(g).sum())}/{int(np.isnan(e).sum())} "
          f"want_absmax={np.abs(e).max():.3e}")