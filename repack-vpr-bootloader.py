#!/usr/bin/env python3
"""Replace the stock R35.7 T194 capsule without executing maintainer scripts."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import shutil
import struct
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parent
BSP_SHA = "02c320ed19552d3de38d00d63fea22355665a2a562dd84cbf46b86e9d9c9be24"
VERSION = "35.7.0-20261015002009"
STOCK_SHA = "8652d81636c7073645ed3eabc48da6e12517f0d63cedc0d03334b556558a75b2"


def digest(path, algorithm="sha256"):
    h = hashlib.new(algorithm)
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def validate_capsule(cap, manifest):
    expected = {"release": "35.7.0", "board": "jetson-xavier-nx-devkit",
                "vpr_size_mb": 0, "bsp_sha256": BSP_SHA}
    if any(manifest.get(k) != v for k, v in expected.items()):
        raise ValueError("Wrong capsule provenance, board, release or VPR setting")
    if digest(cap) != manifest.get("capsule_sha256"):
        raise ValueError("Capsule does not match generation manifest")
    data = cap.read_bytes()
    if len(data) < 1024:
        raise ValueError("Capsule is too small")
    header, flags, total = struct.unpack_from("<III", data, 16)
    if header < 28 or header >= len(data) or total != len(data):
        raise ValueError("Invalid UEFI capsule size/header")
    # This is a provenance/integrity guard, not a signature verifier. UEFI
    # authenticates the capsule against its enrolled trust anchor on reboot.


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("capsule", type=Path)
    parser.add_argument("manifest", type=Path)
    opts = parser.parse_args()
    cap = opts.capsule.resolve()
    manifest = json.loads(opts.manifest.read_text())
    validate_capsule(cap, manifest)
    stock = ROOT / "work/apt-r35.7" / ("nvidia-l4t-bootloader_" + VERSION + "_arm64.deb")
    if digest(stock) != STOCK_SHA:
        raise ValueError("Stock package hash differs from the authenticated repository download")
    values = subprocess.check_output(["dpkg-deb", "-f", str(stock), "Package", "Version", "Architecture"], text=True)
    if values != "Package: nvidia-l4t-bootloader\nVersion: " + VERSION + "\nArchitecture: arm64\n":
        raise ValueError("Unexpected stock bootloader package")
    m = json.loads((ROOT / 'firmware-manifest.json').read_text())
    outdir = ROOT / m['package_output_dir']
    outdir.mkdir(parents=True, exist_ok=True)
    output = outdir / ("nvidia-l4t-bootloader_" + VERSION + "+vpr1_arm64.deb")
    with tempfile.TemporaryDirectory(prefix="repack-vpr-", dir=ROOT / "work") as tmp:
        stage = Path(tmp)
        subprocess.run(["dpkg-deb", "-R", str(stock), str(stage)], check=True)
        target = stage / "opt/ota_package/t19x/TEGRA_BL.Cap"
        if not target.is_file():
            raise ValueError("Stock package does not contain the expected T194 capsule")
        shutil.copyfile(cap, target)
        control = stage / "DEBIAN/control"
        text, count = re.subn(r"^Version: .*", "Version: " + VERSION + "+vpr1", control.read_text(), flags=re.M)
        if count != 1:
            raise ValueError("Ambiguous package Version field")
        control.write_text(text)
        doc = stage / "usr/share/doc/nvidia-l4t-bootloader/vpr-generation-manifest.json"
        doc.parent.mkdir(parents=True, exist_ok=True)
        doc.write_text(json.dumps(manifest, indent=2) + "\n")
        files = sorted(p for p in stage.rglob("*") if p.is_file() and not p.is_symlink()
                       and "DEBIAN" not in p.relative_to(stage).parts)
        (stage / "DEBIAN/md5sums").write_text("".join(
            digest(p, "md5") + "  " + str(p.relative_to(stage)) + "\n" for p in files))
        # Maintainer scripts are retained verbatim; no installation occurs.
        subprocess.run(["dpkg-deb", "--build", "--root-owner-group", str(stage), str(output)], check=True)
    print(output)
    print("SHA256 " + digest(output))
    print("Not installed. NVIDIA's normal hook will stage THIS custom capsule during installation.")


if __name__ == "__main__":
    main()
