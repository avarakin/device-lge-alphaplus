#!/usr/bin/env python3
"""Sample model message rates during a live sim run (OS-side bench).
Usage: bench_pmv2.py [duration_s]"""
import sys
import time

sys.path.insert(0, "/userdata/openpilot")
import openpilot.cereal.messaging as messaging

DUR = float(sys.argv[1]) if len(sys.argv) > 1 else 60.0
NAMES = ["narrowRoadCameraState", "modelV2", "drivingModelData", "modelDataV2SP"]

sm = messaging.SubMaster(NAMES)
counts = {n: 0 for n in NAMES}
t0 = time.monotonic()
last_report = t0
while time.monotonic() - t0 < DUR:
  sm.update(100)
  for n in NAMES:
    if sm.updated.get(n):
      counts[n] += 1
  now = time.monotonic()
  if now - last_report >= 10.0:
    el = now - last_report
    print(f"t={now - t0:5.1f}s " + " ".join(f"{n}={counts[n] / el:.1f}Hz" for n in NAMES), flush=True)
    last_report = now
    counts = {n: 0 for n in NAMES}

sm.update(0)
for n in ("drivingModelData", "modelDataV2SP"):
  try:
    print(f"--- {n}: {str(sm[n])[:400]}")
  except Exception as e:  # noqa: BLE001
    print(f"--- {n}: not seen ({e})")