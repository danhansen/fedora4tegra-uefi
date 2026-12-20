#!/usr/bin/env python3
"""Package a verified Xavier capsule for installation with standard fwupdmgr."""
import argparse
from datetime import datetime, timezone
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import shutil
import struct
import subprocess
import tempfile
import uuid
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parent
FMP_GUID = '6dcbd5ed-e82d-4c44-bda1-7194199ad92a'
RAW_VERSION = (35 << 16) | (7 << 8)
RAW_MINIMUM = (35 << 16) | (6 << 8) | 5
CAPSULE_NAME = 'TEGRA_BL-R35.7-VPR-disabled.Cap'


def load(name, filename):
    spec = importlib.util.spec_from_file_location(name, ROOT / filename)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def guid(value):
    parsed = uuid.UUID(value)
    if parsed.int == 0:
        raise ValueError('An actual target GUID is required')
    return str(parsed)


def capsule_guid(data):
    """Read the FMP image type, rather than the generic outer capsule GUID."""
    if len(data) < 28 or str(uuid.UUID(bytes_le=data[:16])) != FMP_GUID:
        raise ValueError('Expected a standard FMP capsule; inspect this firmware format before packaging')
    header, _, total = struct.unpack_from('<III', data, 16)
    if total != len(data) or header < 28 or header + 16 > total:
        raise ValueError('Invalid capsule header or size')
    version, drivers, payloads = struct.unpack_from('<IHH', data, header)
    if version != 1 or drivers != 0 or payloads != 1:
        raise ValueError('Expected one FMP payload and no embedded drivers')
    offset = struct.unpack_from('<Q', data, header + 8)[0]
    start = header + offset
    if offset < 16 or start + 32 > total:
        raise ValueError('Invalid FMP image offset')
    image_version = struct.unpack_from('<I', data, start)[0]
    image_header_size = {1: 32, 2: 40, 3: 48}.get(image_version)
    if image_header_size is None or start + image_header_size > total:
        raise ValueError('Unsupported FMP image header')
    image_size, vendor_size = struct.unpack_from('<II', data, start + 24)
    if image_size == 0 or start + image_header_size + image_size + vendor_size != total:
        raise ValueError('FMP payload size mismatch')
    return guid(str(uuid.UUID(bytes_le=data[start + 4:start + 20])))


def metainfo(esrt_guid, hardware_id, digest, epoch, target=None, development=False):
    esrt_guid, hardware_id = guid(esrt_guid), guid(hardware_id)
    if esrt_guid == FMP_GUID or esrt_guid == hardware_id:
        raise ValueError('Use the actual ESRT image GUID and a distinct board-specific CHID')
    board_name = 'Jetson Xavier NX'
    if target:
        tegra_uefi = load('tegra_uefi', 'tegra_uefi.py')
        chid, board_name, _, _ = tegra_uefi.BOARDS[target]
        if (esrt_guid, hardware_id) != (tegra_uefi.ESRT, chid):
            raise ValueError('T194 class or board CHID mismatch')
    root = ET.Element('component', type='firmware')
    for name, value in (
        ('id', f'org.local.Xavier.{target}.Eqos.firmware' if target else 'org.local.JetsonXavierNX.VprDisabled.firmware'),
        ('name', board_name), ('name_variant_suffix', 'VPR disabled'),
        ('summary', 'Locally built NVIDIA R35.7 boot firmware with VPR disabled'),
        ('metadata_license', 'CC0-1.0'), ('project_license', 'LicenseRef-proprietary')):
        ET.SubElement(root, name).text = value
    ET.SubElement(ET.SubElement(root, 'developer', id='org.local'), 'name').text = 'Local Jetson firmware build'
    ET.SubElement(root, 'url', type='homepage').text = (
        'https://docs.nvidia.com/jetson/archives/r35.7.0/DeveloperGuide/SD/Bootloader/UpdateAndRedundancy.html')
    ET.SubElement(ET.SubElement(root, 'description'), 'p').text = (
        (f'{board_name}: enable enhanced EQOS addressing before DMA. '
         + ('Development test key only.' if development else 'Requires the corresponding enrolled capsule root.'))
        if target else 'Community build for the P3668-0000 / P3509 SD-card Xavier NX. '
        'Disables the 672 MiB protected-video reservation. '
        'Requires NVIDIA development-key UEFI; firmware installation remains subject to its signature checks.')
    ET.SubElement(ET.SubElement(root, 'provides'), 'firmware', type='flashed').text = esrt_guid
    requires = ET.SubElement(root, 'requires')
    ET.SubElement(requires, 'id', compare='ge', version='1.9.0').text = 'org.freedesktop.fwupd'
    ET.SubElement(requires, 'hardware').text = hardware_id
    ET.SubElement(requires, 'firmware', compare='ge', version=str(RAW_MINIMUM))
    ET.SubElement(requires, 'firmware', compare='le', version=str(RAW_VERSION))
    custom = ET.SubElement(root, 'custom')
    ET.SubElement(custom, 'value', key='LVFS::VersionFormat').text = 'number'
    ET.SubElement(custom, 'value', key='LVFS::UpdateProtocol').text = 'org.uefi.capsule'
    release = ET.SubElement(ET.SubElement(root, 'releases'), 'release',
                            version=str(RAW_VERSION), tag='35.7.0+eqos1' if target else '35.7.0+vpr1',
                            date=datetime.fromtimestamp(epoch, timezone.utc).date().isoformat())
    ET.SubElement(release, 'checksum', type='sha256', target='content', filename='firmware.bin').text = digest
    ET.SubElement(ET.SubElement(release, 'description'), 'p').text = (
        'NVIDIA R35.7.0 boot firmware with McVideoProtectSizeMb set to zero. '
        'The firmware version remains 35.7.0. Reboot to update one bootloader slot; '
        'verify a successful boot and VPR removal before synchronizing the other slot.')
    ET.indent(root)
    return ET.tostring(root, encoding='utf-8', xml_declaration=True) + b'\n'


def build(capsule, manifest, esrt_guid, hardware_id, output, certificate=None,
          private_key=None, unsigned=False, ca_certificate=None, *,
          target=None, uefi=None, capsule_ca=None, development=False):
    if unsigned and (certificate or private_key or ca_certificate):
        raise ValueError('Choose signing credentials or explicit unsigned development output')
    if not unsigned and not (certificate and private_key):
        raise ValueError('Provide --certificate and --private-key, or --unsigned-for-development')
    if bool(certificate) != bool(private_key):
        raise ValueError('Both signing certificate and private key are required')
    if shutil.which('fwupdtool') is None:
        raise ValueError('Install fwupd on the packaging host to provide fwupdtool')
    m = load('config', 'firmware-config.py').settings()
    data = capsule.read_bytes()
    if target:
        if not (uefi and capsule_ca) or (unsigned and not development):
            raise ValueError('Require UEFI, capsule root and production cabinet signing credentials')
        if development and not unsigned:
            raise ValueError('Never distribute a development capsule through a signed release cabinet')
        load('tegra_uefi', 'tegra_uefi.py').verify(data, target, uefi, capsule_ca, development)
    else:
        if uefi or capsule_ca or development:
            raise ValueError('Select a Xavier target for the EQOS pipeline')
        repack = load('repack', 'repack-vpr-bootloader.py')
        repack.validate_capsule(capsule, json.loads(manifest.read_text()))
    esrt_guid = guid(esrt_guid)
    if capsule_guid(data) != esrt_guid:
        raise ValueError('Capsule FMP image GUID does not match the target ESRT GUID')
    metadata = metainfo(esrt_guid, hardware_id, hashlib.sha256(data).hexdigest(),
                        m['source_date_epoch'], target, development)
    output = output.resolve()
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='fwupd-package-', dir=output.parent) as tmp:
        stage = Path(tmp)
        # Cabinet parsing needs no target devices or live LVFS metadata. Keep
        # fwupd's caches, configuration and generated state inside this build.
        env = dict(os.environ, GSETTINGS_BACKEND='memory',
                   XDG_CACHE_HOME=str(stage / 'cache'), XDG_DATA_HOME=str(stage / 'data'),
                   XDG_CONFIG_HOME=str(stage / 'config'), CACHE_DIRECTORY=str(stage / 'cache/fwupd'),
                   STATE_DIRECTORY=str(stage / 'state'), CONFIGURATION_DIRECTORY=str(stage / 'etc/fwupd'),
                   LOCALCONF_DIRECTORY=str(stage / 'etc/fwupd'), FWUPD_LOCALSTATEDIR=str(stage / 'var'),
                   FWUPD_SYSCONFDIR=str(stage / 'etc'), FWUPD_DATADIR=str(stage / 'share'),
                   FWUPD_LOCKDIR=str(stage / 'lock'))
        (stage / 'firmware.bin').write_bytes(data)
        (stage / 'firmware.metainfo.xml').write_bytes(metadata)
        members = ['firmware.bin', 'firmware.metainfo.xml']
        if not unsigned:
            # Signing keys stay outside the package; no trust-store changes occur.
            for member in members:
                subprocess.run(['fwupdtool', 'jcat-sign', 'firmware.jcat', member,
                                str(certificate.resolve()), str(private_key.resolve())], cwd=stage, check=True, env=env)
                subprocess.run(['fwupdtool', 'jcat-self-sign', 'firmware.jcat', member, 'sha256'],
                               cwd=stage, check=True, env=env)
            members.append('firmware.jcat')
            trusted = stage / 'verification-keys'
            trusted.mkdir()
            shutil.copyfile(ca_certificate or certificate, trusted / 'signing-ca.pem')
            subprocess.run(['fwupdtool', '--public-keys', str(trusted), 'jcat-verify', 'firmware.jcat'],
                           cwd=stage, check=True, env=env)
        candidate = stage / 'firmware.cab'
        subprocess.run(['fwupdtool', 'build-cabinet', str(candidate), *members], cwd=stage, check=True, env=env)
        # Parse with the same standard firmware tooling before publishing.
        subprocess.run(['fwupdtool', '--plugins=uefi_capsule', 'get-details', str(candidate)],
                       cwd=stage, check=True, env=env)
        candidate.replace(output)
    output.with_suffix('.cab.sha256').write_text(hashlib.sha256(output.read_bytes()).hexdigest() + '  ' + output.name + '\n')
    print(output)
    if unsigned:
        print('Unsigned development cabinet: default fwupd trust policy may reject installation.')
    else:
        print('Signed cabinet: the target must trust the signing CA in its fwupd trust store.')
    print('Inspect on target: fwupdmgr get-details ' + output.name)
    if not unsigned and not target:
        print('Install on target: sudo fwupdmgr install ./' + output.name + ' --allow-reinstall')
    return output


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    base = ROOT / '.container-workspace/capsule-r35.7'
    if not base.exists():
        base = ROOT / 'capsule-r35.7'
    parser.add_argument('--capsule', type=Path, default=base / CAPSULE_NAME)
    parser.add_argument('--manifest', type=Path, default=base / 'capsule-manifest.json')
    parser.add_argument('--esrt-guid', help='Actual target fw_class, also listed by fwupdmgr get-devices')
    parser.add_argument('--hardware-id', help='Board-specific CHID from fwupdmgr hwids, including the model')
    parser.add_argument('--certificate', type=Path, help='Public signing certificate for fwupd distribution trust')
    parser.add_argument('--private-key', type=Path, help='Matching private key, kept outside this repository')
    parser.add_argument('--ca-certificate', type=Path,
                        help='Public issuing CA for verification; defaults to the signer for self-signed use')
    parser.add_argument('--unsigned-for-development', action='store_true')
    parser.add_argument('--target', choices=['nx', 'agx'])
    parser.add_argument('--uefi', type=Path)
    parser.add_argument('--capsule-ca', type=Path, help='Public FMP root, distinct from the fwupd distribution CA')
    parser.add_argument('--development-capsule', action='store_true')
    parser.add_argument('--output', type=Path, default=ROOT / 'artifacts/jetson-firmware-35.7.0-vpr1.cab')
    args = parser.parse_args()
    if args.target:
        tegra_uefi = load('tegra_uefi', 'tegra_uefi.py')
        args.esrt_guid = args.esrt_guid or tegra_uefi.ESRT
        args.hardware_id = args.hardware_id or tegra_uefi.BOARDS[args.target][0]
        if args.output.name == 'jetson-firmware-35.7.0-vpr1.cab':
            parser.error('Use a distinct --output for each target')
    elif not args.esrt_guid or not args.hardware_id:
        parser.error('Specify --target or both --esrt-guid and --hardware-id')
    try:
        build(args.capsule, args.manifest, args.esrt_guid, args.hardware_id, args.output,
              args.certificate, args.private_key, args.unsigned_for_development, args.ca_certificate,
              target=args.target, uefi=args.uefi, capsule_ca=args.capsule_ca, development=args.development_capsule)
    except (ValueError, OSError, subprocess.CalledProcessError) as exc:
        parser.exit(1, 'STOPPED: ' + str(exc) + '\n')


if __name__ == '__main__':
    main()
