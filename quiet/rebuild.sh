#!/bin/bash
# Run FROM THE PC (Git Bash). Builds lgofan on the HTPC (has gcc) for the
# Legion's running kernel, then stages this folder + the .ko on the Legion.
# Usage: ./rebuild.sh [legion-alias] [build-alias]
# Then on the Legion (or: ssh-sudo legion '<cmd>'):
#   ~/.cache/quiet-fan-src/install.sh ~/.cache/quiet-fan-src/lgofan.ko
set -euo pipefail
HOST=${1:-legion}; BUILD=${2:-htpc}
SRC=$(cd "$(dirname "$0")" && pwd)
KVER=$(ssh "$HOST" uname -r)
PKG=$(ssh "$HOST" "pacman -Qqo /usr/lib/modules/$KVER/vmlinuz")-headers
URL=$(ssh "$HOST" "pacman -Sp $PKG" | tail -1)
echo "Legion kernel $KVER, headers $URL"
ssh "$BUILD" "mkdir -p ~/.cache/lgofan-build/$KVER/hdr ~/.cache/lgofan-build/$KVER/src"
scp -q "$SRC"/lgofan/lgofan.c "$SRC"/lgofan/Makefile "$BUILD:.cache/lgofan-build/$KVER/src/"
ssh "$BUILD" bash -s <<EOF
set -euo pipefail
W=~/.cache/lgofan-build/$KVER
[ -f \$W/hdr.pkg.tar.zst ] || curl -sSfLo \$W/hdr.pkg.tar.zst "$URL"
[ -d \$W/hdr/usr ] || tar -I zstd -xf \$W/hdr.pkg.tar.zst -C \$W/hdr
KB=\$(ls -d \$W/hdr/usr/lib/modules/*/build)
make -s -C \$KB M=\$W/src CONFIG_DEBUG_INFO_BTF_MODULES= modules 2>&1 | grep -v -E 'differs|built with|You are using|The kernel was built by' || true
[ "\$(modinfo -F vermagic \$W/src/lgofan.ko | cut -d' ' -f1)" = "$KVER" ]
EOF
T=$(mktemp -d)
scp -q "$BUILD:.cache/lgofan-build/$KVER/src/lgofan.ko" "$T/"
ssh "$HOST" 'rm -rf ~/.cache/quiet-fan-src && mkdir -p ~/.cache/quiet-fan-src'
scp -rq "$SRC"/bin "$SRC"/systemd "$SRC"/install.sh "$SRC"/quiet-fan.conf.example "$T/lgofan.ko" "$HOST:.cache/quiet-fan-src/"
rm -rf "$T"
echo "Built and staged for $KVER. Install on the Legion as root:"
echo "  ~/.cache/quiet-fan-src/install.sh ~/.cache/quiet-fan-src/lgofan.ko"
