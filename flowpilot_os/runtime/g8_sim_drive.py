#!/usr/bin/env python3
# g8_sim_drive.py — OS-side fake car for the G8 native-camera sim run.
# Publishes what tools/sim's bridge publishes (Honda CAN + pandaStates ignition +
# imu/gps/peripheral), at the bridge's rates (car 100Hz, sensors 20Hz), so
# hardwared sees ignition -> deviceState.started -> the manager goes onroad.
#
# It does NOT publish camera frames: the native out-of-tree camerad owns the road
# stream (VisionIpcServer "camerad"). SimulatedSensors' internal Camerad is stubbed
# out before import so no second server grabs the same shm ring name.
# Open-loop: no physics, no controls applied; speed 0 (parked demo).
import sys, time, functools, threading

sys.path.insert(0, "/userdata/openpilot")

import openpilot.tools.sim.lib.camerad as simcam


class _StubCamerad:
  def __init__(self, dual_camera=False):
    pass

  def cam_send_yuv_road(self, yuv):
    pass

  def cam_send_yuv_wide_road(self, yuv):
    pass

  def rgb_to_yuv(self, rgb):
    return b""


simcam.Camerad = _StubCamerad  # must precede simulated_sensors import

from openpilot.tools.sim.lib.common import SimulatorState, World  # noqa: E402
from openpilot.tools.sim.lib.simulated_car import SimulatedCar  # noqa: E402
from openpilot.tools.sim.lib.simulated_sensors import SimulatedSensors  # noqa: E402


class OpenLoopWorld(World):
  """No physics: the road feed comes from the native camerad, not from here."""

  def __init__(self):
    super().__init__(dual_camera=False)

  def apply_controls(self, steer_sim, throttle_out, brake_out, /):
    pass

  def tick(self):
    pass

  def read_state(self, simulator_state, /):
    pass

  def read_sensors(self, simulator_state, /):
    pass

  def read_cameras(self):
    return self.road_image

  def close(self, reason):
    pass

  def reset(self):
    pass


def rk_loop(fn, hz, stop):
  period = 1.0 / hz
  nxt = time.monotonic()
  while not stop.is_set():
    fn()
    nxt += period
    delta = nxt - time.monotonic()
    if delta > 0:
      time.sleep(delta)
    else:
      nxt = time.monotonic()


def main():
  state = SimulatorState()
  state.valid = True          # send_can_messages/send_gps_message gate on this
  state.gps.from_xy((0.0, 0.0))
  world = OpenLoopWorld()
  car = SimulatedCar()
  sensors = SimulatedSensors(dual_camera=False)

  stop = threading.Event()
  threads = [
    threading.Thread(target=rk_loop, args=(functools.partial(car.update, state), 100, stop), daemon=True),
    threading.Thread(target=rk_loop, args=(functools.partial(sensors.update, state, world), 20, stop), daemon=True),
  ]
  for t in threads:
    t.start()
  print("SIM-DRIVE-RUNNING ignition=True engaged=False speed=0", flush=True)
  try:
    while True:
      time.sleep(3600)
  except KeyboardInterrupt:
    stop.set()


if __name__ == "__main__":
  main()