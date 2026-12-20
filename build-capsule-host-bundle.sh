#!/usr/bin/env bash
set -euo pipefail
root=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
archive="$root/downloads/jetson_linux_r35.7.0_aarch64.tbz2"
[[ $(sha256sum "$archive" | cut -d ' ' -f1) == 02c320ed19552d3de38d00d63fea22355665a2a562dd84cbf46b86e9d9c9be24 ]]
mkdir -p "$root/work"
stage=$(mktemp -d "$root/work/capsule-host.XXXXXXXX")
bundle="$stage/jetson-r35.7-vpr-capsule-host"
mkdir -p "$bundle" "$root/artifacts"
cp "$archive" "$bundle/"
cp "$root/capsule-host/build-capsule.py" "$root/capsule-host/README.txt" "$bundle/"
cp "$root/patches/bsp/0001-tegra194-disable-vpr.patch" "$bundle/disable-vpr.patch"
(cd "$bundle"; sha256sum build-capsule.py README.txt disable-vpr.patch > bundle-files.sha256)
compressor=(gzip -n -1)
if command -v pigz >/dev/null; then compressor=(pigz -n -1 -p 2); fi
tar --sort=name --mtime='2026-11-03 00:00:00 UTC' --owner=0 --group=0 --numeric-owner \
    -C "$stage" -cf - jetson-r35.7-vpr-capsule-host | "${compressor[@]}" > "$stage/bundle.tar.gz"
gzip -t "$stage/bundle.tar.gz"
mv "$stage/bundle.tar.gz" "$root/artifacts/jetson-r35.7-vpr-capsule-host.tar.gz"
sha256sum "$root/artifacts/jetson-r35.7-vpr-capsule-host.tar.gz"
