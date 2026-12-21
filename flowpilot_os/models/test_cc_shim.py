#!/usr/bin/env python3
"""Prove the CC shim on the real dcache_flush path: a CPU->QCOM upload goes
through KGSLIface.map() -> dcache_flush() -> $CC (chroot clang) compile --
exactly what modeld hits on the first camera-buffer upload.
Device.DEFAULT is QCOM on this phone, so the source tensor must be built
explicitly on CPU. Run as root (chroot), same as modeld."""
import os
os.environ.setdefault("GMMU", "0")
os.environ["CC"] = "/userdata/g8-work/runtime/cc-clang"
import sys
sys.path.insert(0, "/userdata/openpilot/tinygrad_repo")
import numpy as np
from tinygrad import Tensor

buf = np.random.randint(0, 256, (4096,), dtype=np.uint8)
t = Tensor(buf, device="CPU").to("QCOM").realize()
back = t.numpy()
assert (back == buf).all(), "roundtrip mismatch"
print("CPU->QCOM->CPU roundtrip OK (KGSLIface.map -> dcache_flush -> CC shim exercised)")