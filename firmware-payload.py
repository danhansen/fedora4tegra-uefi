#!/usr/bin/env python3
"""Portable firmware payloads and verification, independent of the kernel repo."""
import hashlib
import importlib.util
import json
from pathlib import Path
import shutil
import subprocess
import tarfile
import tempfile

ROOT = Path(__file__).resolve().parent
FILES = ('firmware-manifest.json', 'firmware-config.py', 'firmware-payload.py',
         'upgrade-firmware.py', 'upgrade-r35.7.sh', 'repack-vpr-bootloader.py', 'fwupd-package.py',
         'configs/nvidia-r35.7.list', 'README.md',
         'capsule-r35.7/TEGRA_BL-R35.7-VPR-disabled.Cap',
         'capsule-r35.7/capsule-manifest.json', 'capsule-r35.7/bup-contents.txt')


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def sha(path):
    h = hashlib.sha256()
    with path.open('rb') as f:
        for block in iter(lambda: f.read(1024 * 1024), b''):
            h.update(block)
    return h.hexdigest()


def package_path(m):
    return m['package_output_dir'] + '/nvidia-l4t-bootloader_' + m['bootloader_version'] + '_arm64.deb'


def verify_payload(root):
    m = load('firmware_config', root / 'firmware-config.py').settings()
    data = json.loads((root / 'payload-manifest.json').read_text())
    if data.get('kind') != 'firmware' or data.get('target') != m:
        raise ValueError('Firmware payload target mismatch')
    if not set(FILES + (package_path(m),)) <= data['sha256'].keys():
        raise ValueError('Firmware payload is missing required files')
    for name, digest in data['sha256'].items():
        rel = Path(name)
        if rel.is_absolute() or '..' in rel.parts or any(
                root.joinpath(*rel.parts[:i]).is_symlink() for i in range(1, len(rel.parts) + 1)):
            raise ValueError('Unsafe firmware payload path')
        if sha(root / rel) != digest:
            raise ValueError('Firmware payload checksum mismatch: ' + name)
    repack = load('firmware_repack', root / 'repack-vpr-bootloader.py')
    capsule = root / 'capsule-r35.7/TEGRA_BL-R35.7-VPR-disabled.Cap'
    repack.validate_capsule(capsule, json.loads((root / 'capsule-r35.7/capsule-manifest.json').read_text()))
    package = root / package_path(m)
    fields = subprocess.check_output(['dpkg-deb', '-f', str(package), 'Package', 'Version', 'Architecture'], text=True)
    expected = 'Package: nvidia-l4t-bootloader\nVersion: ' + m['bootloader_version'] + '\nArchitecture: arm64\n'
    if fields != expected:
        raise ValueError('Wrong firmware package name, version or architecture')
    with tempfile.TemporaryDirectory(prefix='firmware-verify-') as tmp:
        subprocess.run(['dpkg-deb', '-x', str(package), tmp], check=True)
        if sha(Path(tmp) / 'opt/ota_package/t19x/TEGRA_BL.Cap') != sha(capsule):
            raise ValueError('Bootloader package contains a different capsule')
    print('Verified firmware payload: ' + m['bootloader_version'])
    return m


def export_payload(root, m):
    files = list(FILES) + [package_path(m)]
    files += [str(p.relative_to(root)) for p in (
        root / 'build-artifacts/builder-packages.lock', root / 'build-artifacts/builder-snapshot.txt',
        root / 'build-artifacts/source-identity.json') if p.is_file()]
    artifact = root / 'artifacts/jetson-firmware-35.7.0+vpr1.tar.gz'
    artifact.parent.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='firmware-payload-', dir=root / 'work') as tmp:
        stage = Path(tmp) / 'jetson-firmware'
        stage.mkdir()
        for name in files:
            target = stage / name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(root / name, target)
        (stage / 'payload-manifest.json').write_text(json.dumps(dict(
            kind='firmware', target=m, sha256={n: sha(stage / n) for n in files}), indent=2) + '\n')
        verify_payload(stage)
        output = artifact.with_suffix('.partial')
        with tarfile.open(output, 'w:gz') as tar:
            tar.add(stage, arcname='jetson-firmware')
        output.replace(artifact)
    # Native artifacts are primary distribution formats; the tarball is an
    # optional installer/evidence bundle for a first L4T release upgrade.
    for source in (root / package_path(m), root / 'capsule-r35.7/TEGRA_BL-R35.7-VPR-disabled.Cap'):
        target = artifact.parent / source.name
        partial = target.with_suffix(target.suffix + '.partial')
        shutil.copyfile(source, partial)
        partial.replace(target)
        target.with_suffix(target.suffix + '.sha256').write_text(sha(target) + '  ' + target.name + '\n')
    print('Copy to Jetson: ' + str(artifact))
    return artifact
