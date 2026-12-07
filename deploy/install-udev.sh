#!/usr/bin/env bash
# Install the udev rules for a LeBox rig, so the box and the arms always appear as
#   /dev/lebox-box, /dev/lebox-follower and /dev/lebox-leader
# whatever order they are plugged in.
#
#   deploy/install-udev.sh BOX_SERIAL [FOLLOWER_SERIAL LEADER_SERIAL]
#
# Find the serials with 'ls /dev/serial/by-id/': the part after "Serial_" and before "-if00".
# Give 'none' for an adapter the rig does not have. Needs sudo; shows the rules and asks first.
set -euo pipefail

if [[ $# -ne 1 && $# -ne 3 ]]; then
    sed -n '2,9p' "$0" | sed 's/^# \{0,1\}//'
    exit 2
fi

box="$1"
follower="${2:-none}"
leader="${3:-none}"
for serial in "$box" "$follower" "$leader"; do
    [[ "$serial" =~ ^[A-Za-z0-9]+$ ]] || { echo "Not a serial number: '$serial'" >&2; exit 2; }
done
here="$(cd "$(dirname "$0")" && pwd)"
target=/etc/udev/rules.d/99-lebox.rules

rules="$(sed -e "s/@BOX@/$box/" -e "s/@FOLLOWER@/$follower/" -e "s/@LEADER@/$leader/" "$here/99-lebox.rules.in" | grep -v '"none"')"

echo "Will write $target:"
echo
echo "$rules" | grep -v '^#' | grep -v '^$'
echo
read -r -p "Go ahead? [y/N] " answer
[[ "$answer" == [yY] ]] || { echo "Nothing written."; exit 1; }

echo "$rules" | sudo tee "$target" > /dev/null
sudo udevadm control --reload-rules
sudo udevadm trigger --subsystem-match=tty

if ! id -nG "$USER" | tr ' ' '\n' | grep -qx dialout; then
    echo "Adding $USER to the dialout group; log out and in for it to take effect."
    sudo usermod -aG dialout "$USER"
fi

echo "Done. Plugged-in adapters:"
ls -l /dev/lebox-* 2>/dev/null || echo "  (none yet: plug the adapters in)"
