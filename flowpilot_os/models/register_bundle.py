#!/usr/bin/env python3
"""Register the PMV2 catalog bundle in params so the manager selects the
tinygrad runner. The bundle param (not just ModelRunnerTypeCache) is what
survives offroad force-check recomputes; the cache then self-corrects to
tinygrad=1 on the next manager evaluation."""
import json
import sys

sys.path.insert(0, "/userdata/openpilot")
from openpilot.common.params import Params
from openpilot.sunnypilot.models.fetcher import ModelParser

entry = json.load(open("/userdata/g8-work/models/pmv2_bundle_entry.json"))
bundles = ModelParser().parse_models({"bundles": [entry]})
assert len(bundles) == 1, f"expected 1 compatible bundle, got {len(bundles)}"
b = bundles[0]
assert b.displayName.startswith("Pop Model v2"), b.displayName
params = Params()
params.put("ModelManager_ActiveBundle", b.to_dict(), block=True)
print("registered:", b.displayName)
print("runner:", b.runner, "| generation:", b.generation, "| 20hz:", b.is20hz)
print("artifact:", b.models[0].artifact.fileName)
print("params round-trip ok:", params.get("ModelManager_ActiveBundle") is not None)