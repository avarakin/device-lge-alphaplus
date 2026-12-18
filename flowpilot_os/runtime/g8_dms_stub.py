#!/usr/bin/env python3
"""g8_dms_stub.py — DMS-OFF stand-in publisher (COMMA_PORT.md §50).

Started by launch-g8-ut.sh ONLY when the unified DMS switch is OFF
(G8_DMS_ENABLE=0): driver camera off (DISABLE_DRIVER=1), dmonitoringmodeld/
dmonitoringd disabled. In that state two services selfdrived needs for
engagement die:

  - driverMonitoringState (dmonitoringd's output) -> all_alive() False ->
    commIssue (NO_ENTRY)            [selfdrived.py:447-454, events.py:682-685]
  - cabinCameraState (camerad's cabin stream)    -> cameraMalfunction
    (NO_ENTRY)                      [selfdrived.py:424-425, events.py:466-469]

Both are engagement-blocking (state.py:78-81 stays disabled on any NO_ENTRY),
and the init auto-ignore covers narrow/wide road streams but NEVER cabin
(selfdrived.py:546-552). This stub publishes both at the SERVICE_LIST rate
(20 Hz, cereal/services.py:68) with valid=True and deliberately inert capnp
defaults — lockout=False, alwaysOnLockout=False, alertLevel=none@0,
activePolicy=wheeltouch@0, noResponseForceDecel=False, FrameData zeros — so
selfdrived's all_checks()/camera_packets gates stay green and engagement
works WITHOUT real driver monitoring.

Switch ON (BAU): this process is not started; the real daemons + real cabin
stream publish these services instead.

Schema notes (verified 2026-12-17, cereal/log.capnp): DriverMonitoringState
(@151) has NO frameId field; cabinCameraState (@70) is FrameData.
new_message() defaults valid=False and auto-sets logMonoTime
(cereal/messaging/__init__.py:67-77), so valid=True is passed explicitly
(policy.py:452 pattern). No message fields are set beyond defaults — the
inertness is the point. Publish profile matches BAU (real DMS + real cabin
stream publish the same two services at the same 20 Hz), so loggerd load is
unchanged vs. stock.
"""
import sys
import time

if "/userdata/openpilot" not in sys.path:
  sys.path.insert(0, "/userdata/openpilot")

import openpilot.cereal.messaging as messaging

HZ = 20.0  # SERVICE_LIST rate for both services
DT = 1.0 / HZ
SERVICES = ("driverMonitoringState", "cabinCameraState")


def main():
  pm = messaging.PubMaster(list(SERVICES))
  next_tx = time.monotonic()
  while True:
    next_tx += DT
    for service in SERVICES:
      # valid=True is required: SubMaster.valid[s] = msg.valid (top-level
      # Event field) and all_valid() gates all_checks() -> commIssue trap.
      pm.send(service, messaging.new_message(service, valid=True))
    delay = next_tx - time.monotonic()
    if delay > 0:
      time.sleep(delay)
    else:
      next_tx = time.monotonic()  # resync after an overrun; no burst catch-up


if __name__ == "__main__":
  main()