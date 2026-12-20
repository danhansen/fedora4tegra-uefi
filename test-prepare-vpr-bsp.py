#!/usr/bin/env python3
"""Exercise BSP preparation on temporary fixtures, never on boot storage."""
import pathlib
import subprocess
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parent
SOURCE = ROOT / "work/bsp-r35.6.5/Linux_for_Tegra"
REL = pathlib.Path("bootloader/t186ref/BCT/tegra194-memcfg-sw-override.cfg")


class PreparationTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.bsp = pathlib.Path(self.tmp.name)
        self.cfg = self.bsp / REL
        self.cfg.parent.mkdir(parents=True)
        # Reconstruct the original hunk from the committed patch, without a BSP.
        patch = (ROOT / "patches/bsp/0001-tegra194-disable-vpr.patch").read_text()
        hunk = patch.split("@@", 2)[2].splitlines()[1:]
        self.original = ("\n".join(line[1:] for line in hunk
                                      if line.startswith((" ", "-"))) + "\n").encode()
        self.cfg.write_bytes(self.original)
        (self.bsp / "flash.sh").touch()
        (self.bsp / "nv_tegra").mkdir()
        (self.bsp / "nv_tegra/bsp_version").write_text(
            "BSP_BRANCH=35\nBSP_MAJOR=6\nBSP_MINOR=5\n"
        )
        (self.bsp / "p3668.conf.common").write_text(
            'EMMC_BCT1="tegra194-memcfg-sw-override.cfg";\n'
        )

    def run_prepare(self):
        return subprocess.run(
            ["bash", str(ROOT / "prepare-vpr-bsp.sh"), str(self.bsp)],
            capture_output=True, text=True,
        )

    def test_only_size_changes_and_repeat_is_idempotent(self):
        self.assertEqual(self.run_prepare().returncode, 0)
        expected = self.original.replace(b"0x000002a0", b"0x00000000")
        self.assertEqual(self.cfg.read_bytes(), expected)
        backup = pathlib.Path(str(self.cfg) + ".before-disable-vpr")
        self.assertEqual(backup.read_bytes(), self.original)
        self.assertEqual(self.run_prepare().returncode, 0)
        self.assertEqual(backup.read_bytes(), self.original)

    def test_wrong_release_rejected_without_mutation(self):
        (self.bsp / "nv_tegra/bsp_version").write_text(
            "BSP_BRANCH=35\nBSP_MAJOR=6\nBSP_MINOR=4\n"
        )
        self.assertNotEqual(self.run_prepare().returncode, 0)
        self.assertEqual(self.cfg.read_bytes(), self.original)

    def test_unused_override_rejected(self):
        (self.bsp / "p3668.conf.common").write_text(
            'EMMC_BCT1="tegra194-memcfg-sw-override-l4t.cfg";\n'
        )
        self.assertNotEqual(self.run_prepare().returncode, 0)
        self.assertEqual(self.cfg.read_bytes(), self.original)

    def test_unexpected_size_rejected(self):
        changed = self.original.replace(b"0x000002a0", b"0x00000100")
        self.cfg.write_bytes(changed)
        self.assertNotEqual(self.run_prepare().returncode, 0)
        self.assertEqual(self.cfg.read_bytes(), changed)

    def test_duplicate_size_rejected(self):
        changed = self.original + b"\nMcVideoProtectSizeMb = 0x000002a0;\n"
        self.cfg.write_bytes(changed)
        self.assertNotEqual(self.run_prepare().returncode, 0)
        self.assertEqual(self.cfg.read_bytes(), changed)


if __name__ == "__main__":
    unittest.main()
