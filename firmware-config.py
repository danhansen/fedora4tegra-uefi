#!/usr/bin/env python3
"""Validate the reviewed firmware target and workspace paths."""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def settings():
    m = json.loads((ROOT / 'firmware-manifest.json').read_text())
    expected = dict(l4t_release='35.7.0', l4t_series='35.7',
                    board='jetson-xavier-nx-devkit', vpr_size_mb=0,
                    compatible='nvidia,p3509-0000+p3668-0000',
                    bootloader_version='35.7.0-20261015002009+vpr1',
                    package_output_dir='packages/r35.7')
    if any(m.get(k) != v for k, v in expected.items()):
        raise ValueError('New firmware targets require reviewing BCT, signing and package hooks')
    if set(m['downloads']) != {'bsp', 'bootloader_deb'}:
        raise ValueError('Expected only firmware BSP and stock bootloader inputs')
    return m


if __name__ == '__main__':
    print(json.dumps(settings(), indent=2))
