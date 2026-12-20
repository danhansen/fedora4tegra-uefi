#!/usr/bin/env bash
# Install the reviewed VPR capsule through NVIDIA's ordinary package hooks.
set -euo pipefail
umask 077
root=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
[[ ${1:-} == plan || ${1:-} == apply ]] || { echo "Usage: sudo bash $0 plan|apply" >&2; exit 2; }
action=$1
[[ $EUID == 0 ]] || { echo 'Run via upgrade-firmware.py on the Jetson.' >&2; exit 1; }
python3 "$root/upgrade-firmware.py" verify
[[ $(uname -m) == aarch64 ]]
grep -qx 'TEGRA_CHIPID 0x19' /etc/nv_boot_control.conf
grep -qx 'TEGRA_LEGACY_UPDATE false' /etc/nv_boot_control.conf
tr '\0' '\n' < /proc/device-tree/compatible | grep -qx 'nvidia,p3509-0000+p3668-0000'
[[ -d /sys/firmware/efi/efivars ]]
[[ ! -e /opt/nvidia/l4t-packages/.nv-l4t-disable-boot-fw-update-in-preinstall ]]
current=$(dpkg-query -W -f='${Version}' nvidia-l4t-core)
[[ $current == 35.6.5-* || $current == 35.7.0-* ]] || {
    echo 'Only the reviewed R35.6.5 to R35.7.0 upgrade or R35.7.0 firmware replacement is supported.' >&2; exit 1;
}
bootdeb="$root/packages/r35.7/nvidia-l4t-bootloader_35.7.0-20261015002009+vpr1_arm64.deb"
mkdir -p "$root/work"
state=$(mktemp -d "$root/work/upgrade-r357.XXXXXXXX")
python3 - "$root/configs/nvidia-r35.7.list" "$state/sources.list" <<'PY'
from pathlib import Path
import sys
original = Path('/etc/apt/sources.list')
text = original.read_text() if original.exists() else ''
Path(sys.argv[2]).write_text(text + '\n' + Path(sys.argv[1]).read_text())
PY
apt_options=(-o "Dir::Etc::sourcelist=$state/sources.list")
apt-get "${apt_options[@]}" update
candidate=$(apt-cache "${apt_options[@]}" policy nvidia-l4t-bootloader | awk '/Candidate:/ {print $2}')
if [[ $candidate != '(none)' ]] && dpkg --compare-versions "$candidate" gt 35.7.0-20261015002009+vpr1; then
    echo 'A newer vendor bootloader requires a reviewed firmware release; refusing replacement.' >&2; exit 1
fi
mapfile -t targets < <(dpkg-query -W -f='${binary:Package} ${db:Status-Status}\n' 'nvidia-l4t-*' |
    awk '$2 == "installed" && $1 != "nvidia-l4t-bootloader" {print $1}')
apt-get "${apt_options[@]}" -s install nvidia-jetpack "${targets[@]}" "$bootdeb" > "$state/apt-plan.txt"
apt-get "${apt_options[@]}" -s upgrade > "$state/apt-upgrade-preview.txt"
cat "$state/apt-plan.txt"
cat "$state/apt-upgrade-preview.txt"
# The old custom display package depends on L4T <35.7. Preserve it in backups.
while read -r removed; do
    [[ "$removed" == linux-modules-nvidia-display-5.10.216-tegra-cgv2 ]] || {
        echo "Unexpected removal: $removed. Inspect $state/apt-plan.txt" >&2; exit 1;
    }
done < <(awk '$1 == "Remv" {print $2}' "$state/apt-plan.txt")
echo "Plan saved to $state/apt-plan.txt"
if [[ $action == plan ]]; then
    echo 'No installed packages, system repositories or firmware scheduling changed.'
    exit 0
fi
echo 'This installs L4T R35.7 / JetPack 5.1.8 and the CUSTOM VPR-disabled bootloader.'
echo 'NVIDIA kernel packages are upgraded; install your custom kernel separately afterward.'
echo 'Normal APT upgrades may restart Docker and other services. Keep physical recovery access.'
read -r -p 'Type UPGRADE-R357 to proceed (no automatic reboot): ' answer
[[ $answer == UPGRADE-R357 ]]
oldrelease=$(uname -r)
[[ -d "/lib/modules/$oldrelease" ]]
tar -C / -cpf "$state/boot-and-current-modules.tar" boot "lib/modules/$oldrelease" etc/nv_boot_control.conf etc/apt
dpkg-query -W > "$state/packages-before.txt"
trap 'echo "Upgrade interrupted/failed. DO NOT REBOOT until dpkg and capsule state are reviewed. Backups: $state" >&2' ERR
install -m 0644 "$root/configs/nvidia-r35.7.list" /etc/apt/sources.list.d/nvidia-l4t-apt-source.list
apt-get "${apt_options[@]}" install nvidia-jetpack "${targets[@]}" "$bootdeb"
apt-get update
apt-get -s upgrade | tee "$state/apt-upgrade-final-preview.txt"
apt-get upgrade
[[ $(dpkg-query -W -f='${Version}' nvidia-l4t-bootloader) == 35.7.0-20261015002009+vpr1 ]]
[[ $(dpkg-query -W -f='${Version}' nvidia-jetpack) == 5.1.8-b11 ]]
audit=$(dpkg --audit)
[[ -z "$audit" ]] || { echo "$audit" >&2; exit 1; }
echo "Upgrade installed. Backups: $state"
echo 'No reboot performed. Confirm the intended kernel in /boot/extlinux/extlinux.conf before rebooting.'
echo 'After a successful boot, verify nvbootctrl slots, VPR absence, MemTotal and storage/USB/network/CUDA.'
echo 'If the same custom bootloader version was already installed, reinstall its deb to schedule another capsule cycle.'
echo 'Synchronize the second firmware slot only after the first boots successfully. Kernel rollback does not undo firmware.'
