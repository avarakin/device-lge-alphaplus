#!/usr/bin/env python3
"""Publish the LG G8 modem's GNSS fix as cereal `gpsLocation` (UT port).

Out-of-tree port of the AGNOS recipe (/data/g8-persistent/g8gpsd.py) to
Ubuntu Touch — the sunnypilot tree stays pristine; everything lives in
/userdata/g8-work/gps/ and the process is started by launch-g8-ut.sh.

The tree's `qcomgpsd` speaks the Quectel AT-command dialect and cannot drive
the G8's Qualcomm modem (and is disabled on this port anyway:
enabled=COMMA_HARDWARE is False). This process runs a small helper
(`g8-qmi-loc`, AGNOS's QMI-LOC-over-QRTR client) and republishes its output on
`gpsLocation` — the socket sunnypilot's `gps_fuser` listens to when
`UbloxAvailable` is false (it fuses to `gpsLocationSP` for mapd/locationd).

Differences vs the AGNOS original:
  - imports use the new tree layout (`openpilot.cereal.*`, PYTHONPATH=repo root)
  - paths point at /userdata/g8-work/gps (+ g8lib) and UT's g8-setclock.sh
  - interpreter is the venv python (no AF_QIPCRTR sockets in Python here; the
    helper binary does the QRTR work, unlike the IMU runner which needs the
    system python3)

The helper is restarted on death and this process never exits, so a missing
binary or dead modem can't turn into a manager crash loop.
"""

import math
import os
import select
import signal
import subprocess
import time

import openpilot.cereal.messaging as messaging
from openpilot.cereal import log
from openpilot.common.swaglog import cloudlog

PERSIST_DIR = "/userdata/g8-work/gps"
LOC_BIN = os.path.join(PERSIST_DIR, "g8-qmi-loc")
LOC_LIB_DIR = os.path.join(PERSIST_DIR, "g8lib")
LOC_NODE = os.getenv("G8_QMI_LOC_NODE", "0")

RESTART_DELAY = 5.0
SPAWN_RETRY_DELAY = 30.0
NO_FIX_TIMEOUT = 3.5
_last_timecheck = 0.0
SETCLOCK = "/data/g8-persistent/g8-setclock.sh"
CLOCK_FLOOR = 1_700_000_000  # 2023-11: system clock below this is garbage
CLOCK_TOL = 120  # seconds; GPS correction only when further off than this
HEARTBEAT_PERIOD = 1.0

SOURCE = log.GpsLocationData.SensorSource.qcomdiag


def _spawn():
  if not os.path.isfile(LOC_BIN) or not os.access(LOC_BIN, os.X_OK):
    cloudlog.error(f"g8gpsd: missing helper {LOC_BIN}")
    return None

  env = os.environ.copy()
  old_path = env.get("LD_LIBRARY_PATH")
  env["LD_LIBRARY_PATH"] = LOC_LIB_DIR + (f":{old_path}" if old_path else "")
  try:
    return subprocess.Popen(
      [LOC_BIN, LOC_NODE],
      stdout=subprocess.PIPE,
      stderr=None,
      env=env,
      text=True,
      bufsize=1,
      start_new_session=True,
    )
  except OSError as e:
    cloudlog.error(f"g8gpsd: failed to start {LOC_BIN}: {e}")
    return None


def _parse_kv(line):
  out = {}
  for token in line.split()[1:]:
    key, sep, value = token.partition("=")
    if sep:
      out[key] = value
  return out


def _parse_fix(line):
  try:
    d = _parse_kv(line)
    return {
      "lat": float(d["lat"]),
      "lon": float(d["lon"]),
      "alt": float(d["alt"]),
      "hs": float(d["hs"]),
      "vs": float(d["vs"]),
      "hdg": float(d["hdg"]),
      "hacc": float(d["hacc"]),
      "vacc": float(d["vacc"]),
      "sacc": float(d["sacc"]),
      "bacc": float(d["bacc"]),
      "sv": int(d["sv"]),
      "utc": int(d["utc"]),
    }
  except (KeyError, ValueError):
    return None


def _publish(pm, fix, sv):
  msg = messaging.new_message("gpsLocation", valid=True)
  gps = msg.gpsLocation
  gps.flags = 0
  gps.source = SOURCE
  gps.satelliteCount = max(0, min(127, int(sv)))
  gps.hasFix = fix is not None
  gps.vNED = [0.0, 0.0, 0.0]

  if fix is not None:
    if fix["sv"] > 0:
      gps.satelliteCount = max(0, min(127, int(fix["sv"])))
    heading = math.radians(fix["hdg"])
    hs = fix["hs"]
    vn = hs * math.cos(heading)
    ve = hs * math.sin(heading)
    vd = -fix["vs"]
    gps.latitude = fix["lat"]
    gps.longitude = fix["lon"]
    gps.altitude = fix["alt"]
    gps.speed = math.hypot(hs, fix["vs"])
    gps.bearingDeg = fix["hdg"] % 360.0
    gps.horizontalAccuracy = fix["hacc"]
    gps.verticalAccuracy = fix["vacc"]
    gps.speedAccuracy = fix["sacc"]
    gps.bearingAccuracyDeg = fix["bacc"]
    gps.vNED = [vn, ve, vd]
    # The modem's UTC timestamp is already leap-second corrected.
    now_ms = int(time.time() * 1000)
    # G8GPS_CLKSYNC: QMI utc is verified unix-epoch ms (delta ~0 vs system clock, Dec 2026).
    # Steer the system clock only when it is garbage (pre-floor) or clearly wrong (> CLOCK_TOL).
    # On UT the clock is normally held by systemd-timesyncd (NTP) + the poor-man's
    # RTC, so this is a backstop that should rarely fire.
    _utc = fix["utc"]
    if _utc > 1_600_000_000_000:
      _now = time.time()
      _gps_s = _utc // 1000
      if _now - _last_timecheck > 60:
        _last_timecheck = _now
        cloudlog.info(f"G8GPS_TIMECHECK utc={_utc} sys={int(_now)} delta_s={_gps_s - _now:.1f}")
      if _now < CLOCK_FLOOR or abs(_gps_s - _now) > CLOCK_TOL:
        try:
          subprocess.run(["sudo", "-n", SETCLOCK, str(_gps_s)], timeout=5, check=True)
          cloudlog.info(f"G8GPS_CLKSYNC applied: sys {int(_now)} -> gps {_gps_s}")
        except (subprocess.SubprocessError, OSError) as e:
          cloudlog.warning(f"G8GPS_CLKSYNC failed: {e}")
    gps.unixTimestampMillis = _utc if _utc > 1_000_000_000_000 else now_ms

  pm.send("gpsLocation", msg)


def main():
  pm = messaging.PubMaster(["gpsLocation"])
  cloudlog.info("g8gpsd: starting QMI LOC bridge")

  proc = None
  next_spawn = 0.0
  last_fix = 0.0
  last_pub = 0.0
  fix = None
  sv = 0
  announced_ready = False
  announced_fix = False
  stopping = False

  def _on_signal(signum, frame):
    nonlocal stopping
    stopping = True

  signal.signal(signal.SIGTERM, _on_signal)
  signal.signal(signal.SIGINT, _on_signal)

  while not stopping:
    now = time.monotonic()
    if proc is None and now >= next_spawn:
      proc = _spawn()
      if proc is None:
        next_spawn = now + SPAWN_RETRY_DELAY
      else:
        announced_ready = False
        next_spawn = now + RESTART_DELAY

    if proc is not None:
      try:
        readable = select.select([proc.stdout], [], [], 0.2)[0]
      except (OSError, ValueError):
        readable = []

      if readable:
        line = proc.stdout.readline()
        if line == "":
          cloudlog.warning(f"g8gpsd: helper exited rc={proc.poll()}")
          proc = None
          next_spawn = time.monotonic() + RESTART_DELAY
          fix = None
        else:
          line = line.strip()
          if line == "READY" and not announced_ready:
            cloudlog.info("g8gpsd: LOC engine ready")
            announced_ready = True
          elif line.startswith("SV "):
            try:
              sv = int(_parse_kv(line)["used"])
            except (KeyError, ValueError):
              pass
          elif line.startswith("FIX "):
            parsed = _parse_fix(line)
            if parsed is not None:
              fix = parsed
              last_fix = time.monotonic()
              _publish(pm, fix, sv)
              last_pub = last_fix
              if not announced_fix:
                cloudlog.info(
                  f"g8gpsd: first fix lat={fix['lat']:.6f} lon={fix['lon']:.6f} "
                  f"sv={fix['sv']} hacc={fix['hacc']:.1f} vacc={fix['vacc']:.1f}")
                announced_fix = True

      if proc is not None and proc.poll() is not None:
        cloudlog.warning(f"g8gpsd: helper exited rc={proc.returncode}")
        try:
          proc.stdout.close()
        except OSError:
          pass
        proc = None
        next_spawn = time.monotonic() + RESTART_DELAY
        fix = None
    else:
      time.sleep(0.2)

    now = time.monotonic()
    if fix is not None and now - last_fix > NO_FIX_TIMEOUT:
      fix = None
    if fix is None and now - last_pub >= HEARTBEAT_PERIOD:
      _publish(pm, None, sv)
      last_pub = now

  if proc is not None:
    try:
      proc.terminate()
      proc.wait(timeout=2.0)
    except (OSError, subprocess.TimeoutExpired):
      proc.kill()
  cloudlog.info("g8gpsd: stopped")


if __name__ == "__main__":
  main()
