#!/bin/bash
# g8-ssc-sensord-run.sh — standalone SSC IMU publisher for G8/Ubuntu Touch.
#
# The tree's sensord is disabled on this port (process_config gates it
# `enabled=not PC`; we run HardwarePc) and its LSM6DS3/I2C-bus-1/GPIO-84 path
# doesn't exist on the G8 anyway. This runner publishes the same
# accelerometer/gyroscope messages from the phone's ICM-426xx, streamed by the
# SLPI-side sensor framework over QRTR (QMI SNS service 400 — registered
# directly by SLPI on the UT kernel; no vendor sscrpcd bridge needed, unlike
# AGNOS). Tree stays pristine: everything lives in /userdata/g8-work/imu/.
#
# Interpreter: the SYSTEM python3 — its CPython build marshals AF_QIPCRTR
# sockaddrs (getsockname/sendto on family 42); the uv venv's python does not.
# Tree + venv site-packages go on PYTHONPATH for openpilot.cereal/common deps.
set -u
export PYTHONPATH="/userdata/openpilot:/userdata/g8-work/venv/lib/python3.12/site-packages${PYTHONPATH:+:$PYTHONPATH}"
exec /usr/bin/python3 /userdata/g8-work/imu/g8_ssc.py