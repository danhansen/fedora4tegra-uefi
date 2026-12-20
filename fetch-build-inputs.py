#!/usr/bin/env python3
"""Fetch selected-release inputs, atomically caching only matching hashes."""
import argparse
import hashlib
import importlib.util
from pathlib import Path
import os
import tempfile
import urllib.request

ROOT = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("cfg", ROOT / "firmware-config.py")
cfg = importlib.util.module_from_spec(spec)
spec.loader.exec_module(cfg)


def digest(path):
    h = hashlib.sha256()
    with path.open('rb') as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b''):
            h.update(chunk)
    return h.hexdigest()


def fetch(entry):
    rel = Path(entry['path'])
    if rel.is_absolute() or '..' in rel.parts or not entry['url'].startswith('https://'):
        raise ValueError('Invalid download path/URL')
    path = ROOT / rel
    if path.is_symlink():
        raise ValueError('Refusing a symlink download target')
    if path.exists():
        if digest(path) != entry['sha256']:
            raise ValueError('Cached input hash mismatch; inspect ' + str(path))
        print('Verified cached input: ' + str(rel))
        return path
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix='.download-', dir=path.parent)
    try:
        with os.fdopen(fd, 'wb') as out, urllib.request.urlopen(entry['url'], timeout=120) as response:
            while True:
                chunk = response.read(1024 * 1024)
                if not chunk:
                    break
                out.write(chunk)
        temp = Path(tmp)
        if digest(temp) != entry['sha256']:
            raise ValueError('Downloaded input hash mismatch: ' + entry['url'])
        temp.replace(path)
    finally:
        if Path(tmp).exists():
            Path(tmp).unlink()
    return path


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('inputs', nargs='+', choices=['bsp', 'bootloader_deb'])
    args = parser.parse_args()
    manifest = cfg.settings()
    for name in args.inputs:
        fetch(manifest['downloads'][name])
