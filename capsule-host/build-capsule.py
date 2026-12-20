#!/usr/bin/env python3
"""Generate (never install) a VPR-disabled R35.7 Xavier NX capsule offline."""
import hashlib
import json
import os
from pathlib import Path
import platform
import shlex
import subprocess
import sys

ROOT = Path(__file__).resolve().parent
BSP_SHA = "02c320ed19552d3de38d00d63fea22355665a2a562dd84cbf46b86e9d9c9be24"
ARCHIVE = "jetson_linux_r35.7.0_aarch64.tbz2"
CAPSULE = "TEGRA_BL-R35.7-VPR-disabled.Cap"


def sha(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def run(args, cwd=ROOT):
    print("+ " + shlex.join([str(a) for a in args]), flush=True)
    subprocess.run(args, cwd=cwd, check=True)


def main():
    if platform.machine() != "x86_64" or os.geteuid() == 0:
        raise ValueError("Run as an ordinary user on x86_64 Ubuntu 20.04; sudo is requested as needed")
    release = dict(line.split("=", 1) for line in Path("/etc/os-release").read_text().splitlines() if "=" in line)
    if release.get("ID", "").strip('"') != "ubuntu" or release.get("VERSION_ID", "").strip('"') != "20.04":
        raise ValueError("Host must be Ubuntu 20.04 for this workflow")
    run(["sha256sum", "--check", "bundle-files.sha256"])
    if sha(ROOT / ARCHIVE) != BSP_SHA:
        raise ValueError("Original NVIDIA BSP hash mismatch")
    bsp = ROOT / "Linux_for_Tegra"
    if bsp.exists():
        raise ValueError("Linux_for_Tegra already exists; extract the bundle into a fresh directory to avoid stale BUP images")
    run(["tar", "-xjf", ARCHIVE])
    metadata = (bsp / "nv_tegra/bsp_version").read_text().splitlines()
    if not {"BSP_BRANCH=35", "BSP_MAJOR=7", "BSP_MINOR=0"} <= set(metadata):
        raise ValueError("Wrong BSP release")
    cfg = bsp / "bootloader/t186ref/BCT/tegra194-memcfg-sw-override.cfg"
    if 'EMMC_BCT1="tegra194-memcfg-sw-override.cfg";' not in (bsp / "p3668.conf.common").read_text():
        raise ValueError("Board no longer uses the expected override")
    locked = os.environ.get('JETSON_LOCKED_BUILDER') == '1' and Path('/opt/jetson-builder/packages.lock').is_file()
    if not locked:
        run(["sudo", "apt-get", "update"])
        run(["sudo", "apt-get", "install", "-y", "patch", "python3", "python-is-python3", "python3-pip", "openssl"])
    clean = ["sudo", "env", "-i", "PATH=/usr/sbin:/usr/bin:/sbin:/bin", "LANG=C.UTF-8"]
    if not locked:
        run(clean + ["bash", "./tools/l4t_flash_prerequisites.sh"], bsp)
    before = cfg.read_bytes()
    if before.count(b"McVideoProtectSizeMb = 0x000002a0;") != 1:
        raise ValueError("Unexpected stock VPR size")
    run(["patch", "--batch", "--forward", "--fuzz=0", "--dry-run", "-p1", "-i", str(ROOT / "disable-vpr.patch")], bsp)
    run(["patch", "--batch", "--forward", "--fuzz=0", "-p1", "-i", str(ROOT / "disable-vpr.patch")], bsp)
    expected = before.replace(b"McVideoProtectSizeMb = 0x000002a0;", b"McVideoProtectSizeMb = 0x00000000;")
    if cfg.read_bytes() != expected:
        raise ValueError("Changes other than VPR size detected")
    # NVIDIA's board-spec table supplies compatible module variants offline.
    # -b limits the payload to the SD-card Xavier NX developer kit, not eMMC/AGX.
    # build_l4t_bup.sh invokes flash.sh --no-flash --bup; no USB/recovery needed.
    run(clean + ["bash", "./l4t_generate_soc_bup.sh", "-b", "jetson-xavier-nx-devkit",
                 "-p", "--bup-type bl --no-systemimg", "t19x"], bsp)
    if cfg.read_bytes() != expected:
        raise ValueError("VPR configuration changed during generation")
    bup = bsp / "bootloader/payloads_t19x/bl_only_payload"
    table = subprocess.check_output(["python3", str(bsp / "bootloader/BUP_generator.py"), "-c", str(bup)], text=True)
    for required in ("MEM_BCT", "MB1_BCT", "3668", "jetson-xavier-nx-devkit"):
        if required not in table:
            raise ValueError("Generated BUP lacks " + required)
    (ROOT / "bup-contents.txt").write_text(table)
    run(["bash", "./generate_capsule/l4t_generate_soc_capsule.sh", "-i", str(bup),
         "-o", str(ROOT / CAPSULE), "t194"], bsp)
    # Stock development UEFI uses NVIDIA's supplied public test certificate.
    # Custom fused/trusted-key installations require their own signing workflow.
    manifest = {"release": "35.7.0", "board": "jetson-xavier-nx-devkit", "vpr_size_mb": 0,
                "bsp_sha256": BSP_SHA, "bct_sha256": sha(cfg), "bup_sha256": sha(bup),
                "capsule_sha256": sha(ROOT / CAPSULE), "capsule_file": CAPSULE}
    (ROOT / "capsule-manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    print("DONE: copy " + CAPSULE + ", capsule-manifest.json and bup-contents.txt back to the Jetson.")
    print("No firmware was installed or scheduled. Only stock-development-key UEFI is supported.")


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError, subprocess.CalledProcessError) as exc:
        print("ERROR: " + str(exc), file=sys.stderr)
        sys.exit(1)
