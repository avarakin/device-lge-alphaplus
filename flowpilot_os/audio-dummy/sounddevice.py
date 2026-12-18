"""G8/UT dummy audio backend for the sunnypilot stack (OS-side; tree untouched).

Drop-in fake of the `sounddevice` (PortAudio) module covering exactly the API
surface used by openpilot's `system.micd` and `selfdrive.ui.soundd`:

  _terminate(), _initialize()
  InputStream(channels, samplerate, callback, blocksize)
  OutputStream(channels, samplerate, callback, blocksize)
  stream attrs: active, samplerate, channels, dtype, device, blocksize
  context manager: __enter__ starts the (silent) ticker, __exit__ stops it

Both daemons keep their real logic — A-weighted SPL measurement + soundPressure
/rawAudioData publishing (micd), alert-wav mixing + volume adaptation (soundd) —
and run against silent no-op streams: a ticker thread feeds zero buffers at the
configured block rate, so the daemons' callbacks execute exactly as real
PortAudio would drive them.

Placement: launch-g8-ut.sh prepends /userdata/g8-work/audio-dummy to
PYTHONPATH, ahead of the venv site-packages. If a real sounddevice ever becomes
available (libportaudio + a sound card, e.g. FlowPilot-style ADSP bring-up),
removing the directory from PYTHONPATH switches back with zero code changes.

Not a general PortAudio replacement: only what micd/soundd touch.
"""

import threading
import time

import numpy as np


class _BookTime:
  """Minimal stand-in for sounddevice's callback time argument (sec/nsec)."""

  __slots__ = ("sec", "nsec", "lo", "hi")

  def __init__(self, sec, nsec=0):
    self.sec = sec
    self.nsec = nsec
    self.lo = 0
    self.hi = 0


class _DummyStream:
  direction = "input"

  def __init__(self, channels=1, samplerate=48000, callback=None, blocksize=0,
               dtype="float32", device=None, **kwargs):
    self.channels = int(channels)
    self.samplerate = int(samplerate)
    self.callback = callback
    self.blocksize = int(blocksize) if blocksize else max(1, self.samplerate // 10)
    self.dtype = dtype
    self.device = device
    self.active = False
    self._stop = threading.Event()
    self._thread = None
    self._buf = np.zeros((self.blocksize, self.channels), dtype=np.float32)

  # -- lifecycle (sounddevice API) --
  def start(self):
    if not self.active:
      self.active = True
      self._stop.clear()
      self._thread = threading.Thread(target=self._run,
                                      name="dummy-audio-" + self.direction,
                                      daemon=True)
      self._thread.start()
    return self

  def stop(self):
    self._stop.set()
    if self._thread is not None:
      self._thread.join(timeout=2)
      self._thread = None
    self.active = False

  def abort(self):
    self.stop()

  def close(self):
    self.stop()

  def __enter__(self):
    return self.start()

  def __exit__(self, *exc):
    self.stop()
    return False

  # -- silent ticker: drives the daemon callback at the block rate --
  def _run(self):
    period = self.blocksize / float(self.samplerate)
    next_t = time.monotonic()
    while not self._stop.is_set():
      next_t += period
      if self.callback is not None:
        try:
          # status=0 (falsy): daemons treat non-zero as over/underflow
          self.callback(self._buf, self.blocksize, _BookTime(int(next_t)), 0)
        except Exception:
          pass  # never kill the ticker because of a daemon callback error
      delay = next_t - time.monotonic()
      self._stop.wait(delay if delay > 0 else 0)


class InputStream(_DummyStream):
  direction = "input"


class OutputStream(_DummyStream):
  direction = "output"


def _terminate():
  # soundd/micd call this before _initialize() on every (re)try; no-op here.
  pass


def _initialize():
  pass