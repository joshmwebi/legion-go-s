#!/bin/bash
# 24 min at 20 W while charging: does the board sensor level off below BOARD_HOT?
# Run as root on the Legion with a game on screen; restores the config on exit.
set -u
D=$(dirname "$0"); eval "$(sed -n '/^CONF=/,/^}$/p' "$D/live-test.sh" | sed 's#lq-livetest#lq-board#g')"
[ "$(field game)" = yes ] || { say "ABORT no game running"; exit 1; }
conf AUTO=0 WATTS=20 CHARGE_CAP=22; sleep 5
for m in $(seq 2 2 24); do
  sample "  min $m ($(field source) $(field batt)%, board $(($(cat /sys/class/thermal/thermal_zone0/temp) / 1000)) C)" 120
done
say DONE
