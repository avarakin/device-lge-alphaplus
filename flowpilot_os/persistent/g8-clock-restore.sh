#!/bin/sh
# Restore system clock from /data/g8-persistent/last-good-time if the
# system clock has fallen behind it (e.g. RTC-less boot to 1970).
# Never moves the clock backwards.
F=/data/g8-persistent/last-good-time
[ -f "$F" ] || exit 0
SAVED=$(cat "$F" 2>/dev/null) || exit 0
case "$SAVED" in ""|*[!0-9]*) exit 0 ;; esac
NOW=$(date +%s)
if [ "$SAVED" -gt $((NOW + 60)) ] && [ "$SAVED" -gt 1735689600 ]; then
  date -u -s "@$SAVED" && echo "g8-clock-restore: system clock $NOW -> $SAVED"
fi
