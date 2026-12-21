#!/bin/bash
# build-camerad.sh — out-of-tree camerad build for G8/Ubuntu Touch.
# Runs INSIDE the noble chroot (mounts per launch-g8-ut.sh pattern).
#
# Sources: /userdata/g8-work/camerad-port/system/camerad — jfrank's G8 camera code
#   (imx363/imx520/imx351 sensor drivers + G8 hooks), copied from
#   github.com/jefranc15/sunnypilot-G8 @ staging-tici (dc0a31ce6).
# Headers: camerad-port/include/media — Qualcomm camera SDK headers extracted
#   from the AGNOS system_a image (/usr/include/media), where jfrank's build found them.
# Everything else (common/, cereal/, msgq/, visionipc, libs) comes from the
# PRISTINE sunnypilot tree at /userdata/openpilot — the tree is never modified.
set -e

ROOT=/userdata/openpilot
PORT=/userdata/g8-work/camerad-port
OUT=$PORT/out
SRC=$PORT/system/camerad
VENV=/userdata/g8-work/venv/lib/python3.12/site-packages

mkdir -p "$OUT"

CXX=clang++
FLAGS="-std=c++1z -g -fPIC -pipe -O2 -Wunused -Werror -Wshadow=local \
  -Wno-unknown-warning-option -Wno-inconsistent-missing-override -Wno-c99-designator \
  -Wno-reorder-init-list -Wno-vla-cxx-extension"
# -I$PORT first: his system/camerad/** must win over the tree's copies.
INCS="-I$PORT -I$PORT/include -I$ROOT -I$ROOT/openpilot -I$ROOT/msgq_repo -I$ROOT/opendbc_repo \
  -I$ROOT/rednose_repo -I$ROOT/rednose_repo/rednose -I$ROOT/openpilot/cereal/gen/cpp \
  -I$VENV/capnproto/install/include -I$VENV/json11/install/include -I$VENV/zstd/install/include"

SRCS="cameras/camera_qcom2.cc cameras/camera_common.cc cameras/spectra.cc cameras/cdm.cc \
  sensors/ox03c10.cc sensors/os04c10.cc sensors/imx363_g8.cc sensors/imx520_g8.cc sensors/imx351_g8.cc"

cd "$SRC"
OBJS=""
for s in $SRCS main.cc; do
  o="$OUT/$(echo "$s" | tr / _).o"
  echo "[CC]  $s"
  $CXX $FLAGS $INCS -c "$s" -o "$o"
  OBJS="$OBJS $o"
done

echo "[LINK] camerad"
$CXX $FLAGS -o "$OUT/camerad" $OBJS -Wl,--start-group \
  "$ROOT/openpilot/common/libcommon.a" \
  "$ROOT/openpilot/cereal/libcereal.a" \
  "$ROOT/openpilot/cereal/libsocketmaster.a" \
  "$ROOT/msgq_repo/libmsgq.a" \
  "$ROOT/msgq_repo/libvisionipc.a" \
  "$VENV/json11/install/lib/libjson11.a" \
  "$VENV/capnproto/install/lib/libcapnp.a" \
  "$VENV/capnproto/install/lib/libkj.a" \
  -Wl,--end-group -lpthread -lrt -ldl

echo "[OK] $OUT/camerad"
ls -la "$OUT/camerad"