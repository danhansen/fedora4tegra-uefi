#!/usr/bin/env python3
"""Verify, plan or install a standalone firmware payload on the Jetson."""
import argparse
import importlib.util
from pathlib import Path
import platform
import subprocess

ROOT = Path(__file__).resolve().parent


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=['verify', 'plan', 'apply'], nargs='?', default='plan')
    args = parser.parse_args()
    spec = importlib.util.spec_from_file_location('payload', ROOT / 'firmware-payload.py')
    payload = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(payload)
    m = payload.verify_payload(ROOT)
    if args.action == 'verify':
        return
    compatible = Path('/proc/device-tree/compatible')
    if platform.machine() not in {'aarch64', 'arm64'} or not compatible.exists() or (
            m['compatible'].encode() not in compatible.read_bytes().split(b'\0')):
        raise SystemExit('Installation requires the P3668-0000 / P3509 ARM64 Xavier NX')
    subprocess.run(['sudo', 'bash', str(ROOT / 'upgrade-r35.7.sh'), args.action], cwd=ROOT, check=True)


if __name__ == '__main__':
    main()
