#!/usr/bin/env python3
"""Fetch, generate and export the standalone Xavier NX firmware payload."""
import argparse
import fcntl
import importlib.util
import os
from pathlib import Path
import platform
import shutil
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parent


def load(name, filename):
    spec = importlib.util.spec_from_file_location(name, ROOT / filename)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def build_capsule(fetch, m):
    output = ROOT / 'capsule-r35.7'
    names = ('TEGRA_BL-R35.7-VPR-disabled.Cap', 'capsule-manifest.json', 'bup-contents.txt')
    if not output.exists():
        stage = Path(tempfile.mkdtemp(prefix='capsule-build-', dir=ROOT / 'work'))
        for name in ('build-capsule.py', 'README.txt'):
            shutil.copyfile(ROOT / 'capsule-host' / name, stage / name)
        shutil.copyfile(ROOT / 'patches/bsp/0001-tegra194-disable-vpr.patch', stage / 'disable-vpr.patch')
        os.link(ROOT / m['downloads']['bsp']['path'], stage / 'jetson_linux_r35.7.0_aarch64.tbz2')
        (stage / 'bundle-files.sha256').write_text(''.join(
            fetch.digest(stage / n) + '  ' + n + '\n'
            for n in ('build-capsule.py', 'README.txt', 'disable-vpr.patch')))
        subprocess.run(['python3', './build-capsule.py'], cwd=stage, check=True)
        # Publish a complete set together; failed generation stays in work/.
        ready = Path(tempfile.mkdtemp(prefix='capsule-ready-', dir=ROOT / 'work'))
        for name in names:
            shutil.copyfile(stage / name, ready / name)
        ready.rename(output)
    subprocess.run(['python3', str(ROOT / 'repack-vpr-bootloader.py'),
                    str(output / names[0]), str(output / names[1])], cwd=ROOT, check=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=['fetch', 'build', 'export', 'verify'])
    args = parser.parse_args()
    if os.geteuid() == 0:
        parser.error('Run as an ordinary user; firmware generation requests sudo inside the builder')
    m = load('config', 'firmware-config.py').settings()
    (ROOT / 'work').mkdir(exist_ok=True)
    with (ROOT / 'work/firmware.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        fetch = load('fetch', 'fetch-build-inputs.py')
        if args.action in {'fetch', 'build'}:
            for entry in m['downloads'].values():
                fetch.fetch(entry)
            if args.action == 'fetch':
                return
            if platform.machine() != 'x86_64':
                raise ValueError('Capsule generation requires native x86_64 Linux')
            build_capsule(fetch, m)
        payload = load('payload', 'firmware-payload.py')
        if args.action == 'verify':
            payload.verify_payload(ROOT)
        else:
            payload.export_payload(ROOT, m)


if __name__ == '__main__':
    main()
