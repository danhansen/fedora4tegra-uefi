#!/usr/bin/env python3
"""Export only standalone firmware source; exclude downloaded/generated state."""
import argparse
import gzip
from pathlib import Path
import re
import subprocess
import tarfile

ROOT = Path(__file__).resolve().parent
SOURCE_FILES = (
    'upstream.mk', 'test-xavier-capsule.c', 'test-xavier-carrier.c', 'cr50/openssl',
    'tegra.mk', 'tegra-bup.mk', 'tegra_uefi.py', 'XAVIER.md', 'containers/uefi.Containerfile',
    'configs/tegra-bup.conf', 'patches/bsp/0002-agx-headless.patch',
    'patches/uefi/0001-EqosDeviceDxe-enable-T194-enhanced-addressing-before.patch',
    '.gitignore', '.githooks/pre-commit', 'README.md', 'firmware-manifest.json',
    'firmware-config.py', 'firmware-payload.py', 'build-firmware.py',
    'upgrade-firmware.py', 'upgrade-r35.7.sh', 'container-build.py', 'fwupd-package.py',
    'fetch-build-inputs.py', 'repack-vpr-bootloader.py', 'repository.py',
    'prepare-vpr-bsp.sh', 'build-capsule-host-bundle.sh',
    'test-r35.7-capsule.py', 'test-prepare-vpr-bsp.py', 'test-firmware-workflow.py', 'test-fwupd-package.py',
    'capsule-host/build-capsule.py', 'capsule-host/README.txt',
    'patches/bsp/0001-tegra194-disable-vpr.patch', 'configs/nvidia-r35.7.list',
    'containers/.dockerignore', 'containers/Dockerfile', 'containers/builder.lock.json',
    'containers/isrgrootx1.pem', 'containers/isrgrootx2.pem', 'containers/run.py',
)


def public_files(root=ROOT):
    names = set(SOURCE_FILES)
    # Only export indexed patches from a checkout. A standalone export
    # has no index, so retain the same two narrowly scoped queue layouts.
    for queue in ('202611', '202611-r39'):
        for project in ('edk2', 'edk2-nvidia'):
            folder = f'patches/{queue}/{project}'
            if (root / '.git').exists():
                output = subprocess.check_output(
                    ['git', '-C', root, 'ls-files', '-z', '--', folder])
                entries = [Path(p.decode()) for p in output.split(b'\0') if p]
            else:
                entries = [p.relative_to(root) for p in (root / folder).glob('*.patch')]
            patches = sorted(p for p in entries if p.parent == Path(folder)
                             and re.fullmatch(r'[0-9]{4}-[\w.-]+\.patch', p.name))
            if not patches or any(not p.name.startswith(f'{i:04d}-')
                                  for i, p in enumerate(patches, 1)):
                raise ValueError('Missing or discontinuous patch queue: ' + folder)
            names.update(map(str, patches))
    paths = [root / name for name in sorted(names)]
    for path in paths:
        if path.resolve() != root.resolve() / path.relative_to(root):
            raise ValueError('Public source symlink rejected: ' + str(path))
    return paths


def audit(files):
    for path in files:
        if path.is_symlink():
            raise ValueError('Public source symlink rejected: ' + str(path))
        data = path.read_bytes()
        if re.search(rb'-----BEGIN (?:RSA |EC |OPENSSH |ENCRYPTED )?PRIVATE KEY-----', data):
            raise ValueError('Private key in public file: ' + str(path))
        if re.search(rb'\b(?:AKIA|ASIA)[A-Z0-9]{16}\b|\bgh[pousr]_[A-Za-z0-9]{30,}\b', data):
            raise ValueError('Possible access token in public file: ' + str(path))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=['audit', 'export', 'list'])
    args = parser.parse_args()
    files = public_files()
    audit(files)
    if args.action == 'export':
        dest = ROOT / 'artifacts/jetson-firmware-repository.tar.gz'
        dest.parent.mkdir(exist_ok=True)
        with dest.open('wb') as output, gzip.GzipFile(filename='', fileobj=output, mode='wb', mtime=0) as compressed:
            with tarfile.open(fileobj=compressed, mode='w') as tar:
                for path in files:
                    info = tar.gettarinfo(path, arcname=str(Path('jetson-firmware') / path.relative_to(ROOT)))
                    info.uid = info.gid = 0
                    info.uname = info.gname = ''
                    info.mtime = 1793664000
                    with path.open('rb') as stream:
                        tar.addfile(info, stream)
        print(dest)
    elif args.action == 'list':
        print('\n'.join(str(p.relative_to(ROOT)) for p in files))
    else:
        print('Public-file audit passed (%d files).' % len(files))
