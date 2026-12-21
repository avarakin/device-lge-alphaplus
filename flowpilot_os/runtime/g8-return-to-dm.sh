#!/bin/bash
# g8-return-to-dm — triggered by g8-return-to-dm.path when the sunnypilot UI's
# Power Off button (HardwareG8.shutdown(), stack runs as comma) writes
# /userdata/g8-work/return-to-dm.flag: wait for g8-sunny to fully stop (DRM
# released), then show the DM boot menu (g8-chooser). Real power-off is a menu
# button away. COMMA_PORT.md §58. Runs as root (path-activated oneshot).
set -u
rm -f /userdata/g8-work/return-to-dm.flag
for _ in $(seq 1 60); do
  state=$(systemctl is-active g8-sunny.service 2>/dev/null)
  case "$state" in
    inactive|failed|unknown) break ;;
  esac
  sleep 1
done
# let the unit's cgroup teardown finish (DRM master release)
sleep 2
exec systemctl start g8-chooser.service