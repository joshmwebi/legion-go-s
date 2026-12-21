#!/bin/bash
# Idempotent installer, run ON THE LEGION as root from a staged copy:
#   ~/.cache/quiet-fan-src/install.sh [~/.cache/quiet-fan-src/lgofan.ko]
# Re-run after a SteamOS update (rebuild.sh stages it) to restore /etc pieces.
set -euo pipefail
cd "$(dirname "$0")"
L=/var/lib/quiet-fan
K=$(uname -r)

install -d -m 0755 "$L/bin" "$L/modules/$K"

# Remove the earlier Longshot-only version if present.
if [ -f /etc/systemd/system/longshot-quiet.service ]; then
  systemctl disable --now longshot-quiet.service 2>/dev/null || true
  rm -f /etc/systemd/system/longshot-quiet.service /home/deck/.local/bin/longshot-quiet-run /home/deck/.config/longshot-quiet.conf
  [ -d /var/lib/longshot-quiet/modules ] && cp -rn /var/lib/longshot-quiet/modules "$L/" 2>/dev/null || true
  rm -rf /var/lib/longshot-quiet
fi

install -m 0755 bin/lq-common.sh bin/quiet-fand bin/quiet-fan-restore bin/lgofan-load "$L/bin/"
if [ -n "${1:-}" ]; then install -m 0644 "$1" "$L/modules/$K/lgofan.ko"; fi
install -m 0644 systemd/lgofan-load.service systemd/quiet-fan.service /etc/systemd/system/
echo 'options lenovo_wmi_other expose_all_fans=1' > /etc/modprobe.d/lgofan.conf
[ -f /home/deck/.config/quiet-fan.conf ] || install -m 0644 -o deck -g deck quiet-fan.conf.example /home/deck/.config/quiet-fan.conf
systemctl daemon-reload
systemctl enable lgofan-load.service quiet-fan.service
systemctl restart lgofan-load.service
systemctl restart quiet-fan.service
echo "installed for $K: $(systemctl is-active lgofan-load) / $(systemctl is-active quiet-fan)"
