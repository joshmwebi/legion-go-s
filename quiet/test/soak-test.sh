#!/bin/bash
# 20 W while charging: 10 min soak, then 8 min of auto with the same cap.
# Run as root on the Legion with a game on screen; restores the config on exit.
set -u
D=$(dirname "$0"); eval "$(sed -n '/^CONF=/,/^}$/p' "$D/live-test.sh" | sed 's#lq-livetest#lq-soak#g')"
[ "$(field game)" = yes ] || { say "ABORT no game running"; exit 1; }
bmax=0; ( while sleep 5; do cat /sys/class/thermal/thermal_zone0/temp; done > "$OUT/board" ) & B=$!
trap 'kill $B 2>/dev/null; restore' EXIT
conf AUTO=0 WATTS=20 CHARGE_CAP=22; sleep 10
for m in 2 4 6 8 10; do sample "  soak 20 W, to min $m ($(field source))" 120; done
c0=$(unit CPUUsageNSec); conf CHARGE_CAP=20
sample "  auto cap 20, first 4 min" 240; sample "  auto cap 20, last 4 min" 240
c1=$(unit CPUUsageNSec); say "  daemon CPU $(( (c1 - c0) / 4800000 / 1000 )).$(( (c1 - c0) / 4800000 % 1000 / 100 ))% of a core"
say "  board max $(sort -n "$OUT/board" | tail -1) mC"
say DONE
