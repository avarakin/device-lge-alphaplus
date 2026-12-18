#!/bin/sh
# g8-rtc-deploy.sh — OS-side poor-man's RTC deployment for G8/Ubuntu Touch.
# Ported from the AGNOS fork (commit 21b6e03a + f3094b0b8), paths kept identical
# (/data/g8-persistent) so the helper scripts run unmodified; sudoers user adapted
# to phablet. Usage: sudo sh g8-rtc-deploy.sh <host_epoch>
set -e
EPOCH="$1"
case "$EPOCH" in ""|*[!0-9]*) echo "usage: g8-rtc-deploy.sh <epoch>" >&2; exit 1 ;; esac

mkdir -p /data/g8-persistent

cat > /data/g8-persistent/g8-clock-restore.sh <<'EOF'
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
EOF
chmod 755 /data/g8-persistent/g8-clock-restore.sh

cat > /data/g8-persistent/g8-setclock.sh <<'EOF'
#!/bin/sh
# Set system clock from a validated epoch (GPS/NTP-derived when available).
# Usage: g8-setclock <epoch>
T="$1"
case "$T" in ""|*[!0-9]*) echo "usage: g8-setclock <epoch>" >&2; exit 1 ;; esac
# 2020-01-01 .. 2040-01-01
[ "$T" -ge 1577836800 ] && [ "$T" -le 2208988800 ] || { echo "epoch out of range: $T" >&2; exit 1; }
date -u -s "@$T" >/dev/null && echo "$T" > /data/g8-persistent/last-good-time && echo "clock set to $T"
EOF
chmod 755 /data/g8-persistent/g8-setclock.sh

cat > /data/g8-persistent/g8-clock-save.sh <<'EOF'
#!/bin/sh
# Save the current system time as last-good-time (UT adaptation of the AGNOS
# battlog clock-saver hook: no battlog here, so a timer drives it).
# Only saves when the clock looks sane (> 2025-01-01), never stores 1970 etc.
NOW=$(date +%s)
[ "$NOW" -gt 1735689600 ] && echo "$NOW" > /data/g8-persistent/last-good-time
EOF
chmod 755 /data/g8-persistent/g8-clock-save.sh

cat > /etc/systemd/system/g8-clock-restore.service <<'EOF'
[Unit]
Description=LG G8 restore system clock from last-good-time file
DefaultDependencies=no
After=local-fs.target
Before=systemd-timesyncd.service

[Service]
Type=oneshot
ExecStart=/data/g8-persistent/g8-clock-restore.sh
RemainAfterExit=yes

[Install]
WantedBy=sysinit.target
EOF

cat > /etc/systemd/system/g8-clock-save.service <<'EOF'
[Unit]
Description=LG G8 save system clock to last-good-time

[Service]
Type=oneshot
ExecStart=/data/g8-persistent/g8-clock-save.sh
EOF

cat > /etc/systemd/system/g8-clock-save.timer <<'EOF'
[Unit]
Description=LG G8 periodic clock save

[Timer]
OnBootSec=5min
OnUnitActiveSec=10min

[Install]
WantedBy=timers.target
EOF

# Convenience rule so phablet can set the clock without a password. /etc is
# read-only on this port (Halium), so this is best-effort: the systemd units
# run as root regardless and don't need it.
if echo 'phablet ALL=(root) NOPASSWD: /data/g8-persistent/g8-setclock.sh, /data/g8-persistent/g8-setclock' > /etc/sudoers.d/g8-setclock 2>/dev/null; then
  chmod 440 /etc/sudoers.d/g8-setclock
else
  echo "NOTE: /etc read-only — sudoers rule skipped (root services unaffected)"
fi

# one-time seed: set the clock from the host epoch and store it
/data/g8-persistent/g8-setclock.sh "$EPOCH"

systemctl daemon-reload
systemctl enable g8-clock-restore.service g8-clock-save.timer >/dev/null 2>&1
systemctl start g8-clock-save.timer
echo "=== RTC DEPLOY DONE"
date -u
cat /data/g8-persistent/last-good-time
systemctl is-enabled g8-clock-restore.service g8-clock-save.timer