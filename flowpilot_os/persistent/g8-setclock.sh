#!/bin/sh
# Set system clock from a validated epoch (GPS/NTP-derived when available).
# Usage: g8-setclock <epoch>
T="$1"
case "$T" in ""|*[!0-9]*) echo "usage: g8-setclock <epoch>" >&2; exit 1 ;; esac
# 2020-01-01 .. 2040-01-01
[ "$T" -ge 1577836800 ] && [ "$T" -le 2208988800 ] || { echo "epoch out of range: $T" >&2; exit 1; }
date -u -s "@$T" >/dev/null && echo "$T" > /data/g8-persistent/last-good-time && echo "clock set to $T"
