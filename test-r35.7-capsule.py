#!/usr/bin/env python3
import importlib.util
import json
from pathlib import Path
import struct
import tempfile
import unittest

ROOT = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("repack", ROOT / "repack-vpr-bootloader.py")
repack = importlib.util.module_from_spec(spec)
spec.loader.exec_module(repack)


class CapsuleTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.cap = Path(self.tmp.name) / "test.Cap"
        self.cap.write_bytes(b"\0" * 16 + struct.pack("<III", 28, 0, 2048) + b"\0" * (2048 - 28))
        self.manifest = dict(release="35.7.0", board="jetson-xavier-nx-devkit", vpr_size_mb=0,
                             bsp_sha256=repack.BSP_SHA, capsule_sha256=repack.digest(self.cap))

    def test_matching_integrity_metadata(self):
        repack.validate_capsule(self.cap, self.manifest)

    def test_wrong_target_or_vpr_rejected(self):
        for key, wrong in [("release", "35.6.5"), ("board", "jetson-agx-xavier-devkit"),
                           ("vpr_size_mb", 672), ("bsp_sha256", "bad")]:
            with self.assertRaises(ValueError):
                repack.validate_capsule(self.cap, dict(self.manifest, **{key: wrong}))

    def test_tampering_rejected(self):
        self.cap.write_bytes(self.cap.read_bytes() + b"changed")
        with self.assertRaises(ValueError):
            repack.validate_capsule(self.cap, self.manifest)

    def test_header_rejected_even_with_matching_hash(self):
        self.cap.write_bytes(b"x" * 2048)
        self.manifest["capsule_sha256"] = repack.digest(self.cap)
        with self.assertRaises(ValueError):
            repack.validate_capsule(self.cap, self.manifest)

    def test_nvidia_hook_is_not_bypassed(self):
        path = ROOT / "work/r35.7-bootloader-control/postinst"
        if not path.exists():
            self.skipTest("Optional vendor package integration fixture is not downloaded")
        hook = path.read_text()
        self.assertIn('copy_capsule_and_l4tlauncher ${capsule_payload}', hook)
        self.assertIn('set_capsule_uefi_variable', hook)


if __name__ == "__main__":
    unittest.main()
