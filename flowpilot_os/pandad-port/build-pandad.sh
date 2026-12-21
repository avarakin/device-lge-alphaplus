#!/bin/bash
# build-pandad.sh — out-of-tree USB-capable pandad build for G8/Ubuntu Touch.
# Runs INSIDE the noble chroot (mounts per launch-g8-ut.sh pattern).
#
# Bases on the PRISTINE sunnypilot tree's selfdrive/pandad sources with the
# AGNOS fork's USB panda handle merged in (commit bb5abe36b "G8: add USB and
# Black Panda support"):
#   - panda_comms.h/.cc : PandaCommsHandle base + PandaUsbHandle (libusb) — AGNOS.
#   - panda.h / panda.cc : Panda holds a PandaCommsHandle, connects via USB.
#   - main.cc / pandad.cc / pandad.h / panda_safety.cc : pristine tree, untouched.
#   - spi.cc / PandaSpiHandle : left in the header but NOT compiled (unused on
#     the G8 — there is no internal SPI panda).
# The tree at /userdata/openpilot is NEVER modified.
set -e

ROOT=/userdata/openpilot
PORT=/userdata/g8-work/pandad-port
SRC=$PORT/selfdrive/pandad
OUT=$PORT/out
VENV=/userdata/g8-work/venv/lib/python3.12/site-packages

mkdir -p "$OUT"

CXX=clang++
FLAGS="-std=c++1z -g -fPIC -pipe -O2 -Wunused -Wshadow=local \
  -Wno-unknown-warning-option -Wno-inconsistent-missing-override -Wno-c99-designator \
  -Wno-reorder-init-list -Wno-vla-cxx-extension"
# -I$PORT first: the port's selfdrive/pandad/** (modified panda.h/panda_comms.h)
# must win over the tree's SPI-only copies.
INCS="-I$PORT -I$ROOT -I$ROOT/openpilot -I$ROOT/openpilot/cereal/gen/cpp \
  -I$VENV/capnproto/install/include -I$VENV/json11/install/include -I$VENV/zstd/install/include"

# spi.cc intentionally omitted: PandaSpiHandle is declared but unused on the G8.
SRCS="main.cc panda.cc pandad.cc panda_safety.cc panda_comms.cc"

cd "$SRC"
OBJS=""
for s in $SRCS; do
  o="$OUT/$(echo "$s" | tr / _).o"
  echo "[CC]  $s"
  $CXX $FLAGS $INCS -c "$s" -o "$o"
  OBJS="$OBJS $o"
done

echo "[LINK] pandad"
$CXX $FLAGS -o "$OUT/pandad" $OBJS -Wl,--start-group \
  "$ROOT/openpilot/common/libcommon.a" \
  "$ROOT/openpilot/cereal/libcereal.a" \
  "$ROOT/openpilot/cereal/libsocketmaster.a" \
  "$ROOT/msgq_repo/libmsgq.a" \
  "$ROOT/msgq_repo/libvisionipc.a" \
  "$VENV/json11/install/lib/libjson11.a" \
  "$VENV/capnproto/install/lib/libcapnp.a" \
  "$VENV/capnproto/install/lib/libkj.a" \
  -Wl,--end-group -lusb-1.0 -lpthread -lrt -ldl

echo "[OK] $OUT/pandad"
ls -la "$OUT/pandad"
