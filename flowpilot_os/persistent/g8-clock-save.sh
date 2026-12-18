#!/bin/sh
# Save the current system time as last-good-time (UT adaptation of the AGNOS
# battlog clock-saver hook: no battlog here, so a timer drives it).
# Only saves when the clock looks sane (> 2025-01-01), never stores 1970 etc.
NOW=$(date +%s)
[ "$NOW" -gt 1735689600 ] && echo "$NOW" > /data/g8-persistent/last-good-time
