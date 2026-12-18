# G8 SSC IMU sensord — UT port (out-of-tree; the tree's sensord stays pristine
# and disabled: process_config gates it `enabled=not PC`, and this port runs
# HardwarePc). Adapted from the AGNOS fork's system/sensord/g8_ssc.py
# (commits up to f3094b0b8) for the sunnypilot tree at /userdata/openpilot.
#
# Differences vs the fork, with rationale:
#  - imports use this tree's package layout (openpilot.cereal.*, not bare
#    cereal.* — the fork's tree root differs).
#  - publishes the RAW SSC frame (no _phone_to_openpilot transform). The fork
#    remaps here AND its locationd skips its own remap (guarded by
#    /opt/lg-android/vendor). This tree's locationd applies [-z,-y,-x] to
#    accelerometer/gyroscope inputs itself (locationd.py handle_log), and
#    [-z,-y,-x] is an involution — so publishing raw SSC lets the single
#    stock remap land the data in the openpilot frame. No locationd change.
#  - standalone entry point (the fork invokes run_g8_ssc_sensord() from a
#    boot-patched sensord.py; here a runner script execs this file).
#  - clock discipline (2026-12-16, post-first-drive): the fork's frozen
#    running-minimum clock offset accumulated SLPI-vs-AP drift until
#    locationd's 100 ms tolerance dropped every IMU reading ("Sensor reading
#    ignored" spam -> locationdTemporaryError blocked engagement at end of
#    drive). Replaced with a windowed linear fit (offset + drift rate); see
#    _discipline_clock. Single-line status: imu/ssc-clock-status.txt.
#
# Shows the phone's ICM-426xx (accel+gyro) streamed by the SLPI-side sensor
# framework over QRTR (QMI SNS service 400) at G8_SSC_IMU_RATE (default 100Hz).
import os
import socket
import struct
import time
from collections import Counter, deque

import openpilot.cereal.messaging as messaging
from openpilot.cereal import log
from openpilot.common.swaglog import cloudlog

AF_QIPCRTR = getattr(socket, "AF_QIPCRTR", 42)
QRTR_PORT_CTRL = 0xFFFFFFFE
QRTR_TYPE_NEW_SERVER = 4
QRTR_TYPE_NEW_LOOKUP = 10

SNS_SERVICE = 400
SNS_VERSION = 1
SNS_INSTANCE = 0
SNS_CLIENT_REQ_MSG_ID = 0x20
SNS_SUID_REQ = 512
SNS_SUID_EVENT = 768
SNS_STD_SENSOR_CONFIG = 513
SNS_STD_SENSOR_EVENT = 1025
LOOKUP_SUID = 0xABABABABABABABAB
SSC_TICK_HZ = 19_200_000.0
SAMPLE_RATE_HZ = float(os.getenv("G8_SSC_IMU_RATE", "100"))

# Clock discipline constants (see _discipline_clock): windowed linear fit of
# the SLPI->AP clock offset. ~2x100 Hz samples -> WINDOW ~= 20 s, refit every
# ~2.5 s; single-line status file rewritten each refit.
CLOCK_FIT_WINDOW = 4000
CLOCK_FIT_MIN = 200
CLOCK_FIT_EVERY = 500
CLOCK_JUMP_NS = 1_000_000_000  # |obs - pred| beyond this = SLPI clock discontinuity
CLOCK_STARVE_NS = 10_000_000_000  # gap > 10 s = SLPI gated the stream; fit is stale
CLOCK_STATUS_PATH = "/userdata/g8-work/imu/ssc-clock-status.txt"

EXPECTED_SUIDS = {
  "accel": (int.from_bytes(b"invensen", "little"), int.from_bytes(b"seicmacc", "little")),
  "gyro": (int.from_bytes(b"invensen", "little"), int.from_bytes(b"seicmgyr", "little")),
}


def _enc_varint(n):
  out = bytearray()
  while True:
    b = n & 0x7F
    n >>= 7
    if n:
      out.append(b | 0x80)
    else:
      out.append(b)
      return bytes(out)


def _key(field, wire):
  return _enc_varint((field << 3) | wire)


def _fld_varint(field, value):
  return _key(field, 0) + _enc_varint(value)


def _fld_fixed32(field, value):
  return _key(field, 5) + struct.pack("<I", value)


def _fld_float(field, value):
  return _key(field, 5) + struct.pack("<f", float(value))


def _fld_fixed64(field, value):
  return _key(field, 1) + struct.pack("<Q", value)


def _fld_bytes(field, value):
  return _key(field, 2) + _enc_varint(len(value)) + value


def _make_suid(low, high):
  return _fld_fixed64(1, low) + _fld_fixed64(2, high)


def _make_client_request(low, high, msg_id, payload):
  std_req = _fld_bytes(2, payload)
  susp = _fld_varint(1, 1) + _fld_varint(2, 0)
  return (
    _fld_bytes(1, _make_suid(low, high))
    + _fld_fixed32(2, msg_id)
    + _fld_bytes(3, susp)
    + _fld_bytes(4, std_req)
  )


def _make_suid_query(datatype):
  req = _fld_bytes(1, datatype.encode("ascii")) + _fld_varint(2, 0) + _fld_varint(3, 0)
  return _make_client_request(LOOKUP_SUID, LOOKUP_SUID, SNS_SUID_REQ, req)


def _make_sensor_config(low, high, rate):
  return _make_client_request(low, high, SNS_STD_SENSOR_CONFIG, _fld_float(1, rate))


def _make_qmi_request(txn, pb):
  value = struct.pack("<H", len(pb)) + pb
  tlv1 = b"\x01" + struct.pack("<H", len(value)) + value
  return struct.pack("<BHHH", 0x00, txn, SNS_CLIENT_REQ_MSG_ID, len(tlv1)) + tlv1


def _read_varint(buf, pos):
  value = 0
  shift = 0
  while pos < len(buf):
    b = buf[pos]
    pos += 1
    value |= (b & 0x7F) << shift
    if not (b & 0x80):
      return value, pos
    shift += 7
    if shift > 70:
      raise ValueError("varint too long")
  raise ValueError("truncated varint")


def _pb_fields(buf):
  pos = 0
  while pos < len(buf):
    tag, pos = _read_varint(buf, pos)
    field = tag >> 3
    wire = tag & 7
    if wire == 0:
      value, pos = _read_varint(buf, pos)
    elif wire == 1:
      if pos + 8 > len(buf):
        raise ValueError("truncated fixed64")
      value = buf[pos:pos + 8]
      pos += 8
    elif wire == 2:
      ln, pos = _read_varint(buf, pos)
      if pos + ln > len(buf):
        raise ValueError("truncated bytes")
      value = buf[pos:pos + ln]
      pos += ln
    elif wire == 5:
      if pos + 4 > len(buf):
        raise ValueError("truncated fixed32")
      value = buf[pos:pos + 4]
      pos += 4
    else:
      raise ValueError(f"unsupported protobuf wire={wire}")
    yield field, wire, value


def _parse_qmi(pkt):
  if len(pkt) < 7:
    return None
  flags, txn, msg_id, msg_len = struct.unpack_from("<BHHH", pkt, 0)
  end = min(len(pkt), 7 + msg_len)
  pos = 7
  tlvs = []
  while pos + 3 <= end:
    typ = pkt[pos]
    ln = struct.unpack_from("<H", pkt, pos + 1)[0]
    pos += 3
    if pos + ln > end:
      break
    tlvs.append((typ, pkt[pos:pos + ln]))
    pos += ln
  return flags, txn, msg_id, tlvs


def _extract_client_event(pkt):
  parsed = _parse_qmi(pkt)
  if not parsed or parsed[0] != 0x04:
    return None
  for typ, val in parsed[3]:
    if typ == 0x02 and len(val) >= 2:
      ln = struct.unpack_from("<H", val, 0)[0]
      if ln <= len(val) - 2:
        return val[2:2 + ln]
  return None


def _outer_event_suid(client_event):
  low = high = None
  for field, wire, value in _pb_fields(client_event):
    if field != 1 or wire != 2:
      continue
    for sf, sw, sv in _pb_fields(value):
      if sf == 1 and sw == 1:
        low = struct.unpack("<Q", sv)[0]
      elif sf == 2 and sw == 1:
        high = struct.unpack("<Q", sv)[0]
    break
  return (low, high) if low is not None and high is not None else None


def _parse_client_events(client_event):
  for field, wire, value in _pb_fields(client_event):
    if field != 2 or wire != 2:
      continue
    msg_id = timestamp = payload = None
    for ef, ew, ev in _pb_fields(value):
      if ef == 1 and ew == 5:
        msg_id = struct.unpack("<I", ev)[0]
      elif ef == 2 and ew == 1:
        timestamp = struct.unpack("<Q", ev)[0]
      elif ef == 3 and ew == 2:
        payload = ev
    yield msg_id, timestamp, payload


def _parse_suid_event(payload):
  datatype = None
  suids = []
  for field, wire, value in _pb_fields(payload):
    if field == 1 and wire == 2:
      datatype = value.decode("ascii", errors="replace")
    elif field == 2 and wire == 2:
      low = high = None
      for sf, sw, sv in _pb_fields(value):
        if sf == 1 and sw == 1:
          low = struct.unpack("<Q", sv)[0]
        elif sf == 2 and sw == 1:
          high = struct.unpack("<Q", sv)[0]
      if low is not None and high is not None:
        suids.append((low, high))
  return datatype, suids


def _parse_std_sensor_event(payload):
  data = []
  status = None
  for field, wire, value in _pb_fields(payload):
    if field == 1 and wire == 5:
      data.append(struct.unpack("<f", value)[0])
    elif field == 1 and wire == 2 and len(value) % 4 == 0:
      for off in range(0, len(value), 4):
        data.append(struct.unpack_from("<f", value, off)[0])
    elif field == 2 and wire == 0:
      status = int(value)
  return data, status


def _qrtr_lookup(service, wanted_version, wanted_instance, timeout=3.0):
  sock = socket.socket(AF_QIPCRTR, socket.SOCK_DGRAM)
  sock.settimeout(0.5)
  try:
    local_node, _ = sock.getsockname()
    sock.sendto(struct.pack("<IIIII", QRTR_TYPE_NEW_LOOKUP, service, 0, 0, 0),
                (local_node, QRTR_PORT_CTRL))
    deadline = time.monotonic() + timeout
    found = []
    while time.monotonic() < deadline:
      try:
        data, _ = sock.recvfrom(256)
      except socket.timeout:
        continue
      if len(data) < 20:
        continue
      cmd, srv, instver, node, port = struct.unpack_from("<IIIII", data, 0)
      if cmd != QRTR_TYPE_NEW_SERVER:
        continue
      if srv == 0 and instver == 0 and node == 0 and port == 0:
        break
      if srv != service:
        continue
      version = instver & 0xFF
      instance = instver >> 8
      found.append((version, instance, node, port))
    for version, instance, node, port in found:
      if version == wanted_version and instance == wanted_instance:
        return node, port
    raise RuntimeError(f"SNS service {service} not found; candidates={found}")
  finally:
    sock.close()


class G8SSCConnection:
  def __init__(self):
    self.sock = None
    self.suids = {}
    self.name_by_suid = {}
    # Clock discipline state — see _discipline_clock. Replaces the frozen
    # best_clock_offset_ns (running-minimum) that accumulated SLPI-vs-AP clock
    # drift until locationd's 100 ms tolerance dropped every reading
    # (first drive 2026-12-16 -> locationdTemporaryError blocked engagement).
    self.clock_t = deque(maxlen=CLOCK_FIT_WINDOW)
    self.clock_o = deque(maxlen=CLOCK_FIT_WINDOW)
    self.clock_fitted = False
    self.clock_warm_min = None
    self.clock_off = None
    self.clock_rate = 0.0
    self.clock_bias = 0.0
    self.clock_ref_t = 0
    self.clock_since_fit = 0
    self.clock_refits = 0
    self.clock_last_rx = None
    self.last_event_ts_ns = {"accel": 0, "gyro": 0}
    self.dropped_status = Counter()

  def close(self):
    if self.sock is not None:
      try:
        self.sock.close()
      except OSError:
        pass
      self.sock = None

  def connect(self):
    node, port = _qrtr_lookup(SNS_SERVICE, SNS_VERSION, SNS_INSTANCE)
    cloudlog.info(f"G8 SSC sensord: SNS endpoint {node}:{port}")
    self.sock = socket.socket(AF_QIPCRTR, socket.SOCK_DGRAM)
    self.sock.settimeout(1.0)
    self.dest = (node, port)

    txn = 1
    for datatype in ("accel", "gyro"):
      self.sock.sendto(_make_qmi_request(txn, _make_suid_query(datatype)), self.dest)
      deadline = time.monotonic() + 3.0
      while time.monotonic() < deadline and datatype not in self.suids:
        try:
          raw, _ = self.sock.recvfrom(65535)
        except socket.timeout:
          continue
        client_event = _extract_client_event(raw)
        if client_event is None:
          continue
        for msg_id, _, payload in _parse_client_events(client_event):
          if msg_id != SNS_SUID_EVENT or payload is None:
            continue
          got_datatype, found = _parse_suid_event(payload)
          if got_datatype == datatype and found:
            self.suids[datatype] = found[0]
      txn += 1

    for datatype in ("accel", "gyro"):
      got = self.suids.get(datatype)
      expected = EXPECTED_SUIDS[datatype]
      if got != expected:
        raise RuntimeError(f"unexpected {datatype} SUID: got={got}, expected={expected}")

    self.name_by_suid = {self.suids["accel"]: "accel", self.suids["gyro"]: "gyro"}

    self.sock.sendto(_make_qmi_request(
      txn, _make_sensor_config(*self.suids["accel"], SAMPLE_RATE_HZ)), self.dest)
    txn += 1
    self.sock.sendto(_make_qmi_request(
      txn, _make_sensor_config(*self.suids["gyro"], SAMPLE_RATE_HZ)), self.dest)

    cloudlog.info(f"G8 SSC sensord: accel+gyro configured at {SAMPLE_RATE_HZ:.1f} Hz")

  def recv_event(self):
    raw, _ = self.sock.recvfrom(65535)
    client_event = _extract_client_event(raw)
    if client_event is None:
      return []

    sensor = self.name_by_suid.get(_outer_event_suid(client_event))
    if sensor is None:
      return []

    out = []
    for msg_id, ssc_ticks, payload in _parse_client_events(client_event):
      if msg_id != SNS_STD_SENSOR_EVENT or ssc_ticks is None or payload is None:
        continue

      values, status = _parse_std_sensor_event(payload)
      if len(values) < 3:
        continue

      # Qualcomm status 0 is unreliable. The LG G8's first gyro status-0 frame
      # is saturated at roughly +/-34.9 rad/s, so never publish status 0.
      if status is None or status <= 0:
        self.dropped_status[(sensor, status)] += 1
        continue

      ssc_ns = int((ssc_ticks * 1_000_000_000) / SSC_TICK_HZ)
      rx_mono_ns = time.monotonic_ns()
      observed_offset_ns = rx_mono_ns - ssc_ns

      event_ts_ns = self._discipline_clock(ssc_ns, rx_mono_ns, observed_offset_ns)
      if event_ts_ns <= self.last_event_ts_ns[sensor]:
        event_ts_ns = self.last_event_ts_ns[sensor] + 1
      self.last_event_ts_ns[sensor] = event_ts_ns

      out.append((sensor, event_ts_ns, values[:3], status))

    return out

  def _discipline_clock(self, ssc_ns: int, rx_mono_ns: int, observed_offset_ns: int) -> int:
    """Stamp an SSC-timestamped event onto the AP monotonic clock.

    The SLPI sensor clock and the AP clock run at slightly different rates,
    so the offset (rx_mono - ssc) drifts ~linearly with time. The legacy code
    froze the running-minimum offset; that silently accumulated drift until
    locationd's 100 ms tolerance dropped every reading (first drive
    2026-12-16: "Sensor reading ignored" spam -> inputsOK False ->
    locationdTemporaryError NoEntryAlert blocked engagement). Instead keep a
    window of samples, fit offset(t) every CLOCK_FIT_EVERY samples, and add
    the window's minimum residual so stamps stay on the sampling-time
    estimate (legacy min-envelope behavior) rather than the window mean.
    """
    # Starvation guard: the SLPI gates the sensor stream when the phone is
    # idle; after a delivery gap the SLPI clock state is unknown, so a fit
    # extrapolated across the gap drifts silently — observed 2026-12-17: a
    # ~10 h gap extrapolated at -11 ppm ≈ 0.4 s, under CLOCK_JUMP_NS but over
    # locationd's 100 ms tolerance, so every reading was ignored ->
    # inputsOK False -> locationdTemporaryError blocked engagement. Re-warm
    # instead of extrapolating across the gap.
    if self.clock_last_rx is not None and rx_mono_ns - self.clock_last_rx > CLOCK_STARVE_NS:
      gap_s = (rx_mono_ns - self.clock_last_rx) / 1e9
      self.clock_t.clear()
      self.clock_o.clear()
      self.clock_fitted = False
      self.clock_off = None
      self.clock_warm_min = None
      self.clock_rate = 0.0
      self.clock_bias = 0.0
      self.clock_since_fit = 0
      cloudlog.warning(f"G8 SSC starvation gap {gap_s:.1f}s; re-warming offset fit")
    self.clock_last_rx = rx_mono_ns

    self.clock_t.append(rx_mono_ns)
    self.clock_o.append(observed_offset_ns)
    self.clock_since_fit += 1

    if self.clock_fitted:
      # SLPI clock discontinuity guard: a sample far outside the current
      # prediction invalidates the fit — drop the window and re-warm.
      pred = self.clock_off + self.clock_rate * (rx_mono_ns - self.clock_ref_t) + self.clock_bias
      if abs(observed_offset_ns - pred) > CLOCK_JUMP_NS:
        self.clock_t.clear()
        self.clock_o.clear()
        self.clock_fitted = False
        self.clock_off = None
        self.clock_warm_min = None
        self.clock_rate = 0.0
        self.clock_bias = 0.0
        self.clock_since_fit = 0
        cloudlog.warning("G8 SSC clock discontinuity detected; re-warming offset fit")
      elif self.clock_since_fit >= CLOCK_FIT_EVERY and len(self.clock_t) >= CLOCK_FIT_MIN:
        # Periodic refit (design intent: window ~20 s, refit every ~2.5 s):
        # the trigger used to live only in the warmup branch, freezing the
        # first fit until a discontinuity/starvation reset — rate errors
        # then accumulated untracked between resets.
        self._fit_clock(rx_mono_ns)

    if not self.clock_fitted:
      # Warmup: drift is negligible over the first few hundred samples; keep
      # the legacy running-minimum behavior until the first fit lands.
      if self.clock_warm_min is None or observed_offset_ns < self.clock_warm_min:
        self.clock_warm_min = observed_offset_ns
      if len(self.clock_t) >= CLOCK_FIT_MIN and self.clock_since_fit >= CLOCK_FIT_EVERY:
        self._fit_clock(rx_mono_ns)
      if not self.clock_fitted:
        return ssc_ns + self.clock_warm_min

    pred = self.clock_off + self.clock_rate * (rx_mono_ns - self.clock_ref_t) + self.clock_bias
    return ssc_ns + int(pred)

  def _fit_clock(self, rx_mono_ns: int) -> None:
    ts, obs = self.clock_t, self.clock_o
    n = len(ts)
    sum_t = sum(ts)
    sum_o = sum(obs)
    sum_tt = sum(t * t for t in ts)
    sum_to = sum(t * o for t, o in zip(ts, obs))
    denom = n * sum_tt - sum_t * sum_t
    if denom <= 0:
      return
    rate = (n * sum_to - sum_t * sum_o) / denom
    ref_t = sum_t / n
    off_at_ref = (sum_o - rate * sum_t) / n
    bias = min(o - (off_at_ref + rate * (t - ref_t)) for t, o in zip(ts, obs))
    self.clock_off = off_at_ref
    self.clock_rate = rate
    self.clock_bias = bias
    self.clock_ref_t = ref_t
    self.clock_since_fit = 0
    self.clock_refits += 1
    self.clock_fitted = True
    self.clock_warm_min = None
    if self.clock_refits == 1 or self.clock_refits % 10 == 0:
      cloudlog.info(
        f"G8 SSC clock discipline: rate={rate * 1e6:+.2f} ppm "
        f"offset={off_at_ref / 1e6:+.2f} ms bias={bias / 1e6:+.2f} ms n={n}")
    # Single-line status file, rewritten each refit: verification + ops signal
    # (the bridge's cloudlog output has no visible sink on this port).
    try:
      with open(CLOCK_STATUS_PATH, "w") as f:
        f.write(f"rate_ppm={rate * 1e6:+.3f} off_ms={off_at_ref / 1e6:+.3f} "
                f"bias_ms={bias / 1e6:+.3f} n={n} refits={self.clock_refits} "
                f"rx_mono_ns={rx_mono_ns}\n")
    except OSError:
      pass


def run_g8_ssc_sensord():
  pm = messaging.PubMaster(["accelerometer", "gyroscope"])
  cloudlog.info(
    "G8 SSC sensord starting: direct Qualcomm SNS over AF_QIPCRTR, "
    f"rate={SAMPLE_RATE_HZ:.1f} Hz, RAW SSC frame (tree locationd applies the [-z,-y,-x] remap)"
  )

  while True:
    conn = G8SSCConnection()
    try:
      conn.connect()
      last_data = time.monotonic()

      while True:
        try:
          events = conn.recv_event()
        except socket.timeout:
          if time.monotonic() - last_data > 3.0:
            raise RuntimeError("no LG G8 SSC IMU samples for >3 seconds")
          continue

        if events:
          last_data = time.monotonic()

        for sensor, timestamp_ns, values, _status in events:
          # RAW SSC frame on purpose: this tree's locationd applies the
          # [-z,-y,-x] phone->openpilot remap itself (involution — see header).
          evt = log.SensorEventData.new_message()
          evt.timestamp = timestamp_ns
          evt.source = log.SensorEventData.SensorSource.android

          if sensor == "accel":
            vec = evt.init("acceleration")
            vec.v = values
            msg = messaging.new_message("accelerometer", valid=True)
            msg.accelerometer = evt
            pm.send("accelerometer", msg)
          elif sensor == "gyro":
            vec = evt.init("gyroUncalibrated")
            vec.v = values
            msg = messaging.new_message("gyroscope", valid=True)
            msg.gyroscope = evt
            pm.send("gyroscope", msg)

    except Exception:
      cloudlog.exception("G8 SSC sensord connection failed; retrying")
      time.sleep(1.0)
    finally:
      conn.close()


if __name__ == "__main__":
  run_g8_ssc_sensord()