#!/usr/bin/env bash
# Prepare local flashing inputs only. Never execute flashing tools here.
set -euo pipefail
root=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
bsp=${1:-"$root/work/bsp-r35.6.5/Linux_for_Tegra"}
[[ $# -le 1 ]] || { echo "Usage: $0 [Linux_for_Tegra]" >&2; exit 1; }
[[ -d "$bsp/bootloader/t186ref/BCT" && -f "$bsp/flash.sh" ]] || {
    echo "Expected the extracted r35.6.5 Linux_for_Tegra BSP at $bsp" >&2
    exit 1
}
cfg="$bsp/bootloader/t186ref/BCT/tegra194-memcfg-sw-override.cfg"
backport="$root/patches/bsp/0001-tegra194-disable-vpr.patch"
# Check metadata as text: never source an arbitrary BSP's shell files.
for setting in BSP_BRANCH=35 BSP_MAJOR=6 BSP_MINOR=5; do
    grep -qx "$setting" "$bsp/nv_tegra/bsp_version" || {
        echo "Refusing a BSP other than r35.6.5." >&2; exit 1;
    }
done
grep -qx 'EMMC_BCT1="tegra194-memcfg-sw-override.cfg";' "$bsp/p3668.conf.common" || {
    echo "Board configuration does not select the expected memory override." >&2; exit 1;
}
[[ $(grep -c '^McVideoProtectSizeMb[[:space:]]*=' "$cfg") == 1 ]] || {
    echo "Expected exactly one VPR size setting." >&2; exit 1;
}
if patch --batch --forward --fuzz=0 --dry-run -d "$bsp" -p1 < "$backport" >/dev/null 2>&1; then
    # Preserve the original config for comparison/rollback; never overwrite it.
    backup="$cfg.before-disable-vpr"
    if [[ -e "$backup" ]]; then
        cmp -s "$cfg" "$backup" || {
            echo "Existing VPR backup differs; inspect it before proceeding." >&2; exit 1;
        }
    else
        cp -p -- "$cfg" "$backup"
    fi
    patch --batch --forward --fuzz=0 -d "$bsp" -p1 < "$backport"
elif patch --batch --force --reverse --fuzz=0 --dry-run -d "$bsp" -p1 < "$backport" >/dev/null 2>&1; then
    echo "VPR BCT change already applied."
else
    echo "The BCT file differs from this patch; inspect it before proceeding." >&2
    exit 1
fi
grep -qx 'McVideoProtectSizeMb = 0x00000000;' "$cfg"
echo "Prepared $cfg"
sha256sum "$cfg"
echo "No firmware has been flashed. The running 672 MiB reservation is unchanged."
