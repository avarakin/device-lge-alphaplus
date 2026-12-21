#!/usr/bin/env python3
"""Repack the verified PMV2 bundle + the G8 2016x1136 warp into one artifact
outside the tree (loaded via COMBINED_MODEL_PKL). Every model part is copied
byte-for-byte; only a new (2016, 1136) warp part is added under its key, which
is exactly what LegacyModelAdapter._load_warp looks up for our camera res."""
import sys

sys.path.insert(0, "/userdata/openpilot")
from openpilot.sunnypilot.modeld_v2.helpers import read_parts, write_bundle

SRC = "/userdata/g8-work/models/pmv2_popv2.pkl"
WARP = "/userdata/g8-work/models/driving_warp_2016x1136_g8.pkl"
OUT = "/userdata/g8-work/models/pmv2_g8.pkl"

parts, extras = read_parts(SRC)
warp_parts, _ = read_parts(WARP)
assert set(warp_parts) == {"run"}, warp_parts.keys()

parts[(2016, 1136)] = warp_parts["run"]
write_bundle(OUT, parts, extras)

# round-trip verify. Note: write_bundle rewrites the layout -- lib/init/data
# refs become content-deduped absolute locations in the shared blob and every
# part's blob range spans the whole file -- so verify reference validity and
# interface equality, not blob-size parity with the source file.
rp, rp_extras = read_parts(OUT)
assert set(rp) == set(parts), (sorted(map(str, rp)), sorted(map(str, parts)))
assert rp_extras == extras, "extras differ after repack"
for k in parts:
  h_src, _ = parts[k]
  h_rp, b_rp = rp[k]
  assert set(h_rp.get("input_names", [])) == set(h_src.get("input_names", [])), f"part {k} inputs differ"
  assert len(h_rp.get("calls", [])) == len(h_src.get("calls", [])), f"part {k} calls differ"
  for c in h_rp.get("calls", []):
    if c.get("kind") == "program":
      lo, hi = c["lib"]
      assert 0 <= lo < hi <= len(b_rp), f"part {k} lib ref [{lo},{hi}] out of bounds ({len(b_rp)})"
  print(f"  {str(k):14s} inputs={h_rp.get('input_names')} blob={len(b_rp)} calls={len(h_rp.get('calls', []))}")

# interface parity: the new warp must match the bundle warps' signature/return
ref, new = rp[(1928, 1208)][0], rp[(2016, 1136)][0]
assert set(new.get("input_names", [])) == set(ref.get("input_names", [])), (new.get("input_names"), ref.get("input_names"))
ref_shape = ref["returns"]["tensors"][0]["shape"]
new_shape = new["returns"]["tensors"][0]["shape"]
assert new_shape == ref_shape, (new_shape, ref_shape)
print(f"warp interface parity OK: {new.get('input_names')} -> {new_shape}")
print(f"OK: {OUT}")