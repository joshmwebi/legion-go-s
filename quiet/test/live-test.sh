#!/bin/bash
# Unattended test against a game that is already running and left on screen.
# Run on the Legion as root:  systemd-run --unit=lq-livetest bash live-test.sh
# Sends no input to the game. Always restores the user's config on exit.
set -u
CONF=/home/deck/.config/quiet-fan.conf; ST=/run/quiet-fan/state
OUT=/home/deck/.cache/lq-livetest; mkdir -p "$OUT"; LOG=$OUT/log; : > "$LOG"
cp -p "$CONF" "$OUT/conf.orig"
unit() { systemctl show -p "$1" --value quiet-fan; }
restore() { rm -f /run/quiet-fan/fps.test; kill -CONT "$(unit MainPID)" 2>/dev/null; cat "$OUT/conf.orig" > "$CONF"; chown -R deck:deck "$OUT"; }
trap restore EXIT; trap 'exit 1' TERM INT
say() { echo "$(date +%T) $*" >> "$LOG"; }
conf() { { cat "$OUT/conf.orig"; printf '%s\n' "$@"; } > "$CONF"; }
rpm() { cat /sys/class/hwmon/hwmon*/fan1_input 2>/dev/null | head -1; }
prof() { local p; for p in /sys/class/platform-profile/*; do [ "$(cat "$p/name")" = lenovo-wmi-gamezone ] && cat "$p/profile"; done; }
field() { sed -n "s/.*\b$1=\([^ ]*\).*/\1/p" "$ST"; }
hstat() { cat /sys/bus/wmi/drivers/lgofan/*-*/status; }
sample() { # $1 label, $2 seconds: mean/min fps, gpu, Tctl, rpm
  local n=0 i
  for i in $(seq 1 $(($2 / 2))); do sleep 2; echo "$(field fps) $(field gpu) $(field tctl) $(rpm) $(field held) $(field mode)"; done |
  awk -v l="$1" 'NF==6{n++;f+=$1;if(m==""||$1<m)m=$1;g+=$2;t+=$3;r+=$4;h[$5]=1;o[$6]=1} NF!=6{x++}
    END{s="";for(k in h)s=s k",";q="";for(k in o)q=q k","; if(n)printf "%s: fps %.1f (min %d) gpu %d%% tctl %d rpm %d held %s mode %s n=%d nofps=%d\n",l,f/n,m,g/n,t/n,r/n,s,q,n,x; else print l": NO FPS SAMPLES"}' |
  while read -r l; do say "$l"; done
}
[ "$(field game)" = yes ] || { say "ABORT no game running"; exit 1; }

say "1 fixed-watt sweep (AUTO=0, charge cap lifted)"
for w in 20 18 16 15 14 13 12 10 20; do
  conf AUTO=0 WATTS=$w CHARGE_CAP=22; sleep 15; sample "  $w W" 40
done

say "2 auto, 8 min (climbs from the sweep low), user's own config"
c0=$(unit CPUUsageNSec); conf; sleep 1; sample "  auto first 4 min" 240; sample "  auto last 4 min" 240
c1=$(unit CPUUsageNSec); say "  daemon CPU $(( (c1 - c0) / 4810000 ))/1000 of a core"

say "3 stalled daemon 40 s (dead-man must release)"
kill -STOP "$(unit MainPID)"; sleep 38; say "  while frozen: $(hstat) | $(prof) rpm=$(rpm)"
kill -CONT "$(unit MainPID)"; sleep 8; say "  after resume: $(hstat) | $(prof)"

say "4 kill -9 (stock restore, then takeover)"
kill -9 "$(unit MainPID)"; sleep 2; say "  +2s: $(prof) $(hstat)"; sleep 20; say "  +22s: $(prof) $(hstat) active=$(systemctl is-active quiet-fan)"

say "5 ENABLE=0 then 1"
conf ENABLE=0; sleep 8; say "  off: $(prof) $(hstat)"; conf; sleep 15; say "  on: $(prof) $(hstat)"
say "game still running: $(field game)"
say DONE
