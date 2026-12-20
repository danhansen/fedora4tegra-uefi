#!/usr/bin/env python3
"""Validate FMP parsing, hardware matching and real cabinet packaging offline."""
import importlib.util
import json
from pathlib import Path
import shutil
import struct
import subprocess
import tempfile
import unittest
import uuid
import xml.etree.ElementTree as ET
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location('cab', ROOT / 'fwupd-package.py')
cab = importlib.util.module_from_spec(spec)
spec.loader.exec_module(cab)
GUID = '11111111-2222-4333-8444-555555555555'
CHID = 'aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee'


def fmp(guid=GUID):
    data = struct.pack('<I', 3) + uuid.UUID(guid).bytes_le + bytes([1, 0, 0, 0])
    data += struct.pack('<IIQQ', 2048, 0, 0, 1) + b'\0' * 2048
    body = struct.pack('<IHHQ', 1, 0, 1, 16) + data
    return uuid.UUID(cab.FMP_GUID).bytes_le + struct.pack('<III', 28, 0x10000, 28 + len(body)) + body


class CabinetTests(unittest.TestCase):
    def test_xavier_separate_hardware_shared_class(self):
        x = cab.load('tegra_uefi', 'tegra_uefi.py')
        ids = set()
        for target, (chid, board_name, _, _) in x.BOARDS.items():
            root = ET.fromstring(cab.metainfo(x.ESRT, chid, 'a'*64, 1793664000, target))
            ids.add(root.findtext('id'))
            self.assertEqual(root.findtext('name'), board_name)
            self.assertTrue(root.findtext('description/p').startswith(board_name + ':'))
            self.assertEqual(root.findtext('requires/hardware'), chid)
            self.assertEqual(root.findtext('provides/firmware'), x.ESRT)
            with self.assertRaises(ValueError):
                cab.metainfo(x.ESRT, CHID, 'a'*64, 1793664000, target)
        self.assertEqual(len(ids), 2)

    def test_board_payload_and_exact_uefi(self):
        x = cab.load('tegra_uefi', 'tegra_uefi.py')
        uefi = b'TEST-UEFI'
        for target, (_, _, specs, prefix) in x.BOARDS.items():
            image = bytes(2992) + b'CPBL' + bytes(1100 + prefix) + uefi
            bct = bytearray(31024)
            bct[2992:2996] = b'MBCT'
            for i, sector in enumerate([54525992, 58990592, 54526312, 58990912]):
                struct.pack_into('<4I', bct, 5512 + i*16, 2, 3, sector, 163840 if i < 2 else 4194304)
            struct.pack_into('<8I', bct, 5672, 2, 3, 54554088, 163840, 2, 3, 59018688, 163840)
            struct.pack_into('<8I', bct, 5768, 2, 3, 54564648, 131072, 2, 3, 59029248, 131072)
            count = len(specs) + 2
            pos = 48 + count * 184
            header = struct.pack('<16sIIII16x', b'NVIDIA__BLOB__V3', 0, pos + len(image) + len(bct), 48, count)
            rows = b''.join(struct.pack('<40sIIII128s', b'VER', pos, 1, 0, 0, spec.encode())
                            for spec in specs)
            rows += struct.pack('<40sIIII128s', b'cpu-bootloader', pos, len(image), 0, 0, b'')
            rows += struct.pack('<40sIIII128s', b'MB1_BCT', pos + len(image), len(bct), 0, 0, b'')
            blob = header + rows + image + bct
            x.check_bup(blob, target, uefi)
            if target == 'agx':
                for offset, name in [(5520, 'MTS'), (5680, 'XUSB'), (5776, 'SC7')]:
                    wrong = bct.copy()
                    wrong[offset + 2] ^= 0x40
                    with self.assertRaisesRegex(ValueError, name + ' layout'):
                        x.check_bup(header + rows + image + wrong, target, uefi)
            with self.assertRaises(ValueError):
                x.check_bup(blob, 'agx' if target == 'nx' else 'nx', uefi)
            with self.assertRaises(ValueError):
                x.check_bup(blob, target, b'wrong')

    def test_reads_image_guid_instead_of_generic_outer_guid(self):
        self.assertEqual(cab.capsule_guid(fmp()), GUID)
        self.assertNotEqual(GUID, cab.FMP_GUID)

    def test_malformed_fmp_rejected(self):
        valid = fmp()
        variants = [b'bad', valid[:-1], b'\0' * 16 + valid[16:]]
        for index, value in ((16, 1024 * 1024), (28, 99), (36, 0), (44, 99), (68, 0)):
            data = bytearray(valid)
            struct.pack_into('<I', data, index, value)
            variants.append(bytes(data))
        for data in variants:
            with self.subTest(data=data[:48]), self.assertRaises(ValueError):
                cab.capsule_guid(data)

    def test_metadata_matches_board_and_actual_esrt_version(self):
        data = cab.metainfo(GUID, CHID, 'a' * 64, 1793664000)
        root = ET.fromstring(data)
        self.assertEqual(root.findtext('provides/firmware'), GUID)
        self.assertEqual(root.findtext('requires/hardware'), CHID)
        release = root.find('releases/release')
        self.assertEqual(release.get('version'), '2295552')
        self.assertEqual(release.get('tag'), '35.7.0+vpr1')
        self.assertEqual(root.findtext("custom/value[@key='LVFS::VersionFormat']"), 'number')
        self.assertEqual(release.find('checksum').get('filename'), 'firmware.bin')
        self.assertEqual(root.find("requires/firmware[@compare='le']").get('version'), '2295552')

    def test_missing_or_generic_hardware_ids_rejected(self):
        for guid, chid in ((cab.FMP_GUID, CHID), (GUID, GUID), (GUID, 'bad'), ('0' * 32, CHID)):
            with self.assertRaises(ValueError):
                cab.metainfo(guid, chid, 'a' * 64, 1793664000)

    def fixture(self, root):
        cap = root / cab.CAPSULE_NAME
        cap.write_bytes(fmp())
        manifest = root / 'capsule-manifest.json'
        repack = cab.load('fixture_repack', 'repack-vpr-bootloader.py')
        manifest.write_text(json.dumps(dict(release='35.7.0', board='jetson-xavier-nx-devkit',
            vpr_size_mb=0, bsp_sha256=repack.BSP_SHA, capsule_sha256=repack.digest(cap))))
        return cap, manifest

    def test_signing_or_explicit_development_mode_required(self):
        with self.assertRaisesRegex(ValueError, 'Provide --certificate'):
            cab.build(Path('cap'), Path('manifest'), GUID, CHID, Path('output'))
        with self.assertRaises(ValueError):
            cab.build(Path('cap'), Path('manifest'), GUID, CHID, Path('output'), Path('cert'), unsigned=True)

    def test_esrt_guid_mismatch_stops_before_packaging(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cap, manifest = self.fixture(root)
            with patch.object(cab.shutil, 'which', return_value='/bin/fwupdtool'), patch.object(cab.subprocess, 'run') as run:
                with self.assertRaisesRegex(ValueError, 'does not match'):
                    cab.build(cap, manifest, CHID, GUID, root / 'out.cab', unsigned=True)
                run.assert_not_called()

    def test_signing_keeps_keys_outside_cabinet(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cap, manifest = self.fixture(root)
            commands = []
            (root / 'cert.pem').write_text('mock public certificate')
            def run(args, cwd, check, **kwargs):
                commands.append(args)
                if args[1] == 'build-cabinet':
                    Path(args[2]).write_bytes(b'MSCF mock')
            with patch.object(cab.shutil, 'which', return_value='/bin/fwupdtool'), patch.object(cab.subprocess, 'run', side_effect=run):
                cab.build(cap, manifest, GUID, CHID, root / 'signed.cab', root / 'cert.pem', root / 'secret.key')
            members = next(args[3:] for args in commands if args[1] == 'build-cabinet')
            self.assertEqual(members, ['firmware.bin', 'firmware.metainfo.xml', 'firmware.jcat'])
            self.assertEqual(sum(args[1] == 'jcat-sign' for args in commands), 2)
            self.assertFalse(any(args[1] in ('install', 'local-install', 'modify-config') for args in commands))

    @unittest.skipUnless(shutil.which('fwupdtool') and shutil.which('openssl'),
                         'Optional real fwupd signing tools are not installed')
    def test_real_signed_cabinet_builds_without_enrolling_any_keys(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cap, manifest = self.fixture(root)
            cert, key = root / 'test-cert.pem', root / 'test-key.pem'
            subprocess.run(['openssl', 'req', '-x509', '-newkey', 'rsa:2048', '-nodes',
                            '-keyout', str(key), '-out', str(cert), '-days', '1',
                            '-addext', 'keyUsage=critical,digitalSignature,keyCertSign,cRLSign',
                            '-addext', 'extendedKeyUsage=codeSigning',
                            '-subj', '/CN=Temporary Cabinet Packaging Test'],
                           check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            output = cab.build(cap, manifest, GUID, CHID, root / 'signed.cab', cert, key)
            self.assertEqual(output.read_bytes()[:4], b'MSCF')
            self.assertFalse(any(p.name.startswith('fwupd-package-') for p in root.iterdir()))

    @unittest.skipUnless(shutil.which('fwupdtool'), 'Optional real fwupd cabinet parser is not installed')
    def test_real_cabinet_build_and_parse_without_devices(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cap, manifest = self.fixture(root)
            output = cab.build(cap, manifest, GUID, CHID, root / 'fixture.cab', unsigned=True)
            self.assertEqual(output.read_bytes()[:4], b'MSCF')
            self.assertTrue(output.with_suffix('.cab.sha256').exists())


if __name__ == '__main__':
    unittest.main()
