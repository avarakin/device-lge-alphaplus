#!/bin/bash
# g8gpsd-run.sh — standalone QMI-LOC GPS publisher for G8/Ubuntu Touch.
#
# The tree's qcomgpsd (Quectel AT/diag dialect) cannot drive the G8's Qualcomm
# modem and is disabled on this port (enabled=COMMA_HARDWARE is False). This
# out-of-tree runner publishes the modem's GNSS fix (via the g8-qmi-loc helper:
# QMI LOC over QRTR, node 0) as cereal `gpsLocation` — the socket sunnypilot's
# gps_fuser consumes when UbloxAvailable is false (fuses to gpsLocationSP for
# mapd). Tree stays pristine: everything lives in /userdata/g8-work/gps/.
# Started by launch-g8-ut.sh next to the IMU runner.
#
# Interpreter: the venv python3 — no AF_QIPCRTR sockets in Python here (the
# helper binary does the QRTR work), so unlike the IMU runner (system python3)
# this matches the tree daemons. Tree + PYTHONPATH for openpilot.cereal deps.
set -u
export PYTHONPATH="/userdata/openpilot${PYTHONPATH:+:$PYTHONPATH}"
exec /userdata/g8-work/venv/bin/python3 /userdata/g8-work/gps/g8gpsd.py
