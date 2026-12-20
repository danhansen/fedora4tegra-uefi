#!/usr/bin/env python3
"""Exercise native firmware packaging and relocation without devices or sudo."""
import importlib.util
import json
from pathlib import Path
import shutil
import struct
import subprocess
import tarfile
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent


def load(name, file):
    spec = importlib.util.spec_from_file_location(name, ROOT / file)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


repo = load('repo', 'repository.py')
repack = load('repack', 'repack-vpr-bootloader.py')
payload = load('payload', 'firmware-payload.py')
config = load('config', 'firmware-config.py')


class FirmwareWorkflowTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name) / 'source'
        self.root.mkdir()
        for path in repo.public_files():
            target = self.root / path.relative_to(ROOT)
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(path, target)
        self.m = config.settings()
        (self.root / 'work').mkdir()

    def package_fixture(self):
        capsule = self.root / 'capsule-r35.7/TEGRA_BL-R35.7-VPR-disabled.Cap'
        capsule.parent.mkdir()
        capsule.write_bytes(b'\0' * 16 + struct.pack('<III', 28, 0, 2048) + b'\0' * (2048 - 28))
        manifest = capsule.parent / 'capsule-manifest.json'
        manifest.write_text(json.dumps(dict(release='35.7.0', board=self.m['board'], vpr_size_mb=0,
                            bsp_sha256=repack.BSP_SHA, capsule_sha256=repack.digest(capsule))))
        (capsule.parent / 'bup-contents.txt').write_text('Synthetic fixture, never install\n')
        stage = self.root / 'work/stock-fixture'
        (stage / 'DEBIAN').mkdir(parents=True)
        (stage / 'DEBIAN/control').write_text('Package: nvidia-l4t-bootloader\nVersion: ' + repack.VERSION +
            '\nArchitecture: arm64\nDepends: nvidia-l4t-core (>= 35.7.0)\nMaintainer: Test <test@example.invalid>\nDescription: Test only\n')
        hook = b'#!/bin/sh\n# vendor fixture hook retained verbatim; not executed\nexit 0\n'
        (stage / 'DEBIAN/postinst').write_bytes(hook)
        (stage / 'DEBIAN/postinst').chmod(0o755)
        stockcap = stage / 'opt/ota_package/t19x/TEGRA_BL.Cap'
        stockcap.parent.mkdir(parents=True)
        stockcap.write_bytes(b'STOCK capsule fixture')
        stock = self.root / 'work/apt-r35.7' / ('nvidia-l4t-bootloader_' + repack.VERSION + '_arm64.deb')
        stock.parent.mkdir()
        subprocess.run(['dpkg-deb', '--build', '--root-owner-group', str(stage), str(stock)],
                       check=True, stdout=subprocess.DEVNULL)
        with patch.object(repack, 'ROOT', self.root), patch.object(repack, 'STOCK_SHA', repack.digest(stock)), patch(
                'sys.argv', ['repack-vpr-bootloader.py', str(capsule), str(manifest)]):
            repack.main()
        return capsule, hook

    def test_native_deb_retains_hook_dependencies_and_embeds_capsule(self):
        capsule, hook = self.package_fixture()
        package = self.root / payload.package_path(self.m)
        control = self.root / 'work/repacked-control'
        subprocess.run(['dpkg-deb', '-e', str(package), str(control)], check=True)
        self.assertEqual((control / 'postinst').read_bytes(), hook)
        depends = subprocess.check_output(['dpkg-deb', '-f', str(package), 'Depends'], text=True).strip()
        self.assertEqual(depends, 'nvidia-l4t-core (>= 35.7.0)')
        installed = self.root / 'work/repacked-data'
        subprocess.run(['dpkg-deb', '-x', str(package), str(installed)], check=True)
        self.assertEqual((installed / 'opt/ota_package/t19x/TEGRA_BL.Cap').read_bytes(), capsule.read_bytes())

    def export_fixture(self):
        self.package_fixture()
        archive = payload.export_payload(self.root, self.m)
        relocated = Path(self.tmp.name) / 'relocated'
        relocated.mkdir()
        with tarfile.open(archive) as tar:
            tar.extractall(relocated)  # trusted fixture created above
        return relocated / 'jetson-firmware'

    def test_native_outputs_and_relocatable_bundle(self):
        deployed = self.export_fixture()
        payload.verify_payload(deployed)
        subprocess.run(['python3', str(deployed / 'upgrade-firmware.py'), 'verify'],
                       cwd=Path(self.tmp.name), check=True, stdout=subprocess.DEVNULL)
        self.assertFalse((deployed / 'work').exists())
        self.assertFalse((deployed / 'update-manifest.json').exists())
        for name in ('TEGRA_BL-R35.7-VPR-disabled.Cap', Path(payload.package_path(self.m)).name):
            output = self.root / 'artifacts' / name
            self.assertTrue(output.exists())
            self.assertEqual(output.with_suffix(output.suffix + '.sha256').read_text(),
                             payload.sha(output) + '  ' + name + '\n')

    def test_tampered_bundle_rejected(self):
        deployed = self.export_fixture()
        (deployed / 'capsule-r35.7/TEGRA_BL-R35.7-VPR-disabled.Cap').write_bytes(b'tampered')
        with self.assertRaisesRegex(ValueError, 'checksum mismatch'):
            payload.verify_payload(deployed)

    def test_missing_bootloader_rejected(self):
        deployed = self.export_fixture()
        manifest = deployed / 'payload-manifest.json'
        data = json.loads(manifest.read_text())
        del data['sha256'][payload.package_path(self.m)]
        manifest.write_text(json.dumps(data))
        with self.assertRaisesRegex(ValueError, 'missing required'):
            payload.verify_payload(deployed)

    def test_different_capsule_in_deb_rejected_even_if_inventory_is_updated(self):
        deployed = self.export_fixture()
        package = deployed / payload.package_path(self.m)
        stage = self.root / 'work/tampered-package'
        subprocess.run(['dpkg-deb', '-R', str(package), str(stage)], check=True)
        (stage / 'opt/ota_package/t19x/TEGRA_BL.Cap').write_bytes(b'wrong capsule')
        subprocess.run(['dpkg-deb', '--build', '--root-owner-group', str(stage), str(package)],
                       check=True, stdout=subprocess.DEVNULL)
        manifest = deployed / 'payload-manifest.json'
        data = json.loads(manifest.read_text())
        data['sha256'][payload.package_path(self.m)] = payload.sha(package)
        manifest.write_text(json.dumps(data))
        with self.assertRaisesRegex(ValueError, 'different capsule'):
            payload.verify_payload(deployed)

    def test_unsafe_payload_path_rejected(self):
        deployed = self.export_fixture()
        manifest = deployed / 'payload-manifest.json'
        data = json.loads(manifest.read_text())
        data['sha256']['../outside'] = '0' * 64
        manifest.write_text(json.dumps(data))
        with self.assertRaisesRegex(ValueError, 'Unsafe'):
            payload.verify_payload(deployed)

    def test_independent_container_export_and_inputs(self):
        paths = {str(p.relative_to(ROOT)) for p in repo.public_files()}
        self.assertNotIn('build-payloads.py', paths)
        self.assertTrue({'upstream.mk', 'cr50/openssl', 'test-xavier-capsule.c',
                         'test-xavier-carrier.c'} <= paths)
        self.assertEqual(paths, {str(p.relative_to(self.root))
                                 for p in repo.public_files(self.root)})
        for queue in ('202611', '202611-r39'):
            for project in ('edk2', 'edk2-nvidia'):
                prefix = f'patches/{queue}/{project}/0001-'
                self.assertTrue(any(p.startswith(prefix) for p in paths))
        self.assertEqual(set(self.m['downloads']), {'bsp', 'bootloader_deb'})
        repo.audit(repo.public_files())
        # Exercise a source export with no kernel checkout alongside it.
        data = json.loads(subprocess.check_output(['python3', str(self.root / 'container-build.py'),
                         '--dry-run', '--engine', 'podman', 'build'], text=True))
        self.assertIn('--userns=keep-id', data['run'])
        self.assertEqual(data['run'].count('--volume'), 1)
        self.assertNotIn('--privileged', data['run'])
        image = data['build'][data['build'].index('-t') + 1]
        self.assertTrue(image.startswith('localhost/jetson-firmware-builder:'))
        self.assertIn('--pull=never', data['run'])

    def test_new_targets_require_review(self):
        m = dict(self.m, board='jetson-agx-xavier-devkit')
        (self.root / 'firmware-manifest.json').write_text(json.dumps(m))
        with patch.object(config, 'ROOT', self.root), self.assertRaises(ValueError):
            config.settings()


if __name__ == '__main__':
    unittest.main()
