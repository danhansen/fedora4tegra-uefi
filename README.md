# Tegra UEFI and boot firmware

For shared AGX/NX builds with the T194 Ethernet fix and private capsule
trust, use [the Xavier release workflow](XAVIER.md). The legacy NX Debian
and development capsule targets below retain the original NVIDIA UEFI.

Standalone firmware tooling for **P3668-0000 Xavier NX / P3509**, SD boot,
NVIDIA L4T **35.7.0 / JetPack 5.1.8**. The BCT patch sets
`McVideoProtectSizeMb` from 672 MiB to zero. Kernel sources, kernel packages
and a checkout of `jetson-xavier-kernel` are not needed.

## Build

On native x86-64 Linux, with Python 3 and rootful Docker or rootless Podman:

```sh
python3 container-build.py fetch
python3 container-build.py build
# Or: python3 container-build.py --engine podman build
```

The wrapper builds locked Ubuntu 20.04 userspace, verifies the BSP and stock
bootloader package, generates a bootloader-only BUP and signed T194 capsule,
and repacks the NVIDIA bootloader Debian package. No GUI, USB connection,
recovery-mode flash or Jetson device is needed for building. The host kernel
must support NVIDIA's 32-bit x86 tools. ARM/emulated builds are not covered.
Rootless Docker is not supported by the wrapper's writable UID mapping.

Primary outputs under `.container-workspace/artifacts/`:

| Artifact | Use |
|---|---|
| `nvidia-l4t-bootloader_35.7.0-20261015002009+vpr1_arm64.deb` | Native Ubuntu L4T package, retaining NVIDIA's dependency fields and maintainer scripts. |
| `TEGRA_BL-R35.7-VPR-disabled.Cap` | The generated UEFI capsule, also embedded at `/opt/ota_package/t19x/TEGRA_BL.Cap` in the Debian package. |
| `*.sha256` | Transfer-integrity checks for the native outputs. |
| `jetson-firmware-35.7.0-vpr1.cab` | Optional standard fwupd package; generate with `fwupd-package.py` after collecting target hardware IDs. |
| `jetson-firmware-35.7.0+vpr1.tar.gz` | Optional first-upgrade installer, capsule, package, checksums and build evidence. |

The `.deb` replaces the stock package at a higher local version; it is not a
second package racing NVIDIA's hook. Installation runs NVIDIA's original
pre/post-install scripts to stage the custom capsule. Repacking never runs
those scripts. Hashes and capsule headers/provenance are checked, and payload
verification confirms that the `.deb` embeds the exact exported capsule.

For a direct Ubuntu 20.04 build, the same entry point is
`python3 build-firmware.py fetch` then `python3 build-firmware.py build`.
The capsule generator requests sudo and installs NVIDIA prerequisites outside
the locked container. Prefer the container for repeatable dependencies.
`build-firmware.py export` packages existing build output without rebuilding;
`upgrade-firmware.py verify` verifies an extracted deployment payload.

## Install on Ubuntu L4T

For a board already running **R35.7.0**, transfer the `.deb` and its checksum
over a trusted channel, verify it and use the normal package installer:

```sh
sha256sum --check nvidia-l4t-bootloader_35.7.0-20261015002009+vpr1_arm64.deb.sha256
sudo apt install ./nvidia-l4t-bootloader_35.7.0-20261015002009+vpr1_arm64.deb
```

Use this only on the supported board and stock development-key UEFI. A
firmware package's SHA-256 detects damage, not replacement by an attacker.
The custom package's version preserves its preference over the locked stock
version; a future vendor version can supersede it and must be reviewed before
APT upgrades. Do not install the stock bootloader first to deploy this change.

For the reviewed **R35.6.5 to R35.7.0** release upgrade, use the optional bundle
to preview the matching L4T/JetPack dependency transaction:

```sh
tar -xzf jetson-firmware-35.7.0+vpr1.tar.gz
cd jetson-firmware
python3 upgrade-firmware.py verify
python3 upgrade-firmware.py plan
python3 upgrade-firmware.py apply
```

`apply` requests sudo and explicit confirmation, backs up `/boot`, current
modules and APT state, installs the custom bootloader together with NVIDIA's
L4T/JetPack packages and performs normal APT upgrade. Services may restart.
It does not install this project's custom kernel or select a custom boot
entry. Review `/boot/extlinux/extlinux.conf` and select an installed kernel
compatible with R35.7 before rebooting. Backups support manual recovery; they
do not provide an automatic firmware rollback. Never reboot during a failed
or interrupted package transaction. The scripts never reboot or write raw
flash. `plan` refreshes APT metadata and writes a local plan but does not
install packages or schedule firmware.

After a deliberate reboot, check `sudo nvbootctrl dump-slots-info`, ESRT
`fw_version` and `last_attempt_status`, VPR absence in the device tree,
`/proc/meminfo`, storage/USB/networking and CUDA/media. The previously observed
VPR-disabled server baseline was 7,678,456 kB MemTotal; measure your board.
The reported firmware release stays 35.7.0; `+vpr1` is a Debian revision, not
an invented firmware version. VPR removal needs separate runtime verification.

Capsules update the non-current bootloader slot. Only after a successful
boot, inspect slot state and, if needed, repeat the capsule/reboot cycle to
synchronize the other slot. To rerun the NVIDIA hook for an already installed
identical package, use `sudo apt install --reinstall ./nvidia-l4t-bootloader_35.7.0-20261015002009+vpr1_arm64.deb`.
Keep physical recovery capability. A/B does not guarantee recovery from every
firmware failure, and kernel rollback does not undo a firmware update.

Once firmware is installed, booted and verified, custom kernel maintenance
can be performed separately using `jetson-xavier-kernel`.

## Fedora: install with standard fwupd

The Fedora installation path is a **fwupd cabinet (`.cab`)** installed with
`fwupdmgr`, using its normal hardware checks and UEFI capsule staging. The
cabinet contains the original signed `.Cap`, AppStream hardware/version
metadata and, for normal use, a signed Jcat catalog. The packager never writes
EFI variables, changes boot entries, installs firmware or modifies trust stores.

On the Fedora **Xavier**, first inspect the update interface and hardware IDs:

```sh
fwupdmgr get-devices --json
fwupdmgr hwids
cat /sys/firmware/efi/esrt/entries/entry*/fw_class
```

There must be an updatable system-firmware device using the UEFI capsule
plugin. Select its actual ESRT `fw_class` GUID and a model-specific computer
hardware ID (CHID) from `hwids`. The CHID must distinguish this NX board from
other Jetsons; avoid a vendor-only ID. An ESRT entry alone does not prove that
fwupd can stage updates. If the device is absent, hidden or reports update
problems, resolve those before installation. A cabinet cannot add a missing
firmware update interface. Board matching and an installation on real Fedora
Xavier hardware have not yet been verified.

After the ordinary container firmware build, package on a host with `fwupdtool`
(provided by Fedora's `fwupd` package). Supply the measured target IDs and your
own distribution-signing certificate/key, stored outside this repository:

```sh
python3 fwupd-package.py \
  --esrt-guid YOUR_SYSTEM_FIRMWARE_GUID \
  --hardware-id YOUR_MODEL_SPECIFIC_CHID \
  --certificate /private/fwupd-signer.pem \
  --private-key /private/fwupd-signer.key \
  --ca-certificate /private/fwupd-issuing-ca.pem
```

The packager finds the container's capsule outputs automatically, or accepts
`--capsule` and `--manifest` paths. It validates capsule provenance and FMP
structure, requires its image GUID to match the supplied ESRT GUID, and adds a
mandatory CHID requirement. It builds and parses the cabinet with actual
`fwupdtool` before publishing `artifacts/jetson-firmware-35.7.0-vpr1.cab` and
its SHA-256 sidecar. Packaging does not require the target board or sudo.
The signing certificate must permit digital signatures/code signing. Both
payload and metadata signatures are verified against `--ca-certificate` before
publication; omit that option only for an intentionally self-signed signer.

For a locally signed cabinet, an administrator must establish distribution
trust once on the target, using the reviewed **public issuing CA certificate**:

```sh
sudo install -m 0644 /path/to/fwupd-issuing-ca.pem /etc/pki/fwupd/jetson-local-ca.pem
```

Use a self-signed signer certificate here only if it is intentionally your
trust anchor. Signing keys stay on the packaging host. This trust store applies
to fwupd distribution signatures; UEFI independently checks NVIDIA's capsule
signature. The package builder does not enroll certificates or disable
`OnlyTrusted`. An LVFS-signed release can use the existing LVFS trust instead;
LVFS publication is outside this local workflow.

Transfer the cabinet and checksum to the Fedora Xavier, then use standard tools:

```sh
sha256sum --check jetson-firmware-35.7.0-vpr1.cab.sha256
fwupdmgr get-details ./jetson-firmware-35.7.0-vpr1.cab
sudo fwupdmgr install ./jetson-firmware-35.7.0-vpr1.cab --allow-reinstall
```

Recent fwupd also names the local-file action `local-install`; `install` retains
local-file compatibility. Follow fwupd's reboot prompt. After a successful boot,
verify ESRT `last_attempt_status`, the actual firmware version, VPR absence and
CUDA. Only then repeat the capsule/reboot cycle if the other slot needs updating.
The tool's normal ESP selection and capsule support remain responsible for
staging; this repository does not replace them with a custom Fedora installer.

NVIDIA encodes 35.7.0 as `(35 << 16) | (7 << 8)` = **2295552** in ESRT, while
fwupd's usual `triplet` convention uses different bit widths. Cabinet metadata
uses the `number` format and actual raw value, labels the modification
`35.7.0+vpr1`, and restricts installed firmware to the reviewed R35.6.5–R35.7.0
range. `--allow-reinstall` is needed for a VPR modification at the same firmware
version or another slot synchronization; the package never invents a higher
firmware version. This local cabinet is not advertised by `fwupdmgr update`
unless it is published through a configured firmware remote.

For packaging experiments only, `--unsigned-for-development` creates an unsigned
cabinet without signing credentials. Normal fwupd trust policy may reject it.
It is not a replacement for establishing distribution trust.

References:

- [NVIDIA R35.7 update and redundancy](https://docs.nvidia.com/jetson/archives/r35.7.0/DeveloperGuide/SD/Bootloader/UpdateAndRedundancy.html)
- [fwupd UEFI capsule plugin](https://github.com/fwupd/fwupd/blob/main/plugins/uefi-capsule/README.md)
- [LVFS metadata and hardware matching](https://lvfs.readthedocs.io/en/latest/metainfo.html)
- [fwupd distribution signing and local CA trust](https://github.com/fwupd/fwupd/blob/main/docs/only-trusted.md)
- [Standard fwupdmgr installation commands](https://github.com/fwupd/fwupd/blob/main/src/fwupdmgr.md)

## Build locks and scope

`firmware-manifest.json` locks the official NVIDIA BSP and stock bootloader
URLs/hashes, target and package revision. `containers/builder.lock.json` locks
the Ubuntu image digest, `20261101T000000Z` signed snapshot and public ISRG
bootstrap CA hashes. The builder records installed package versions, source
hashes, source Git commit when available and image identity in build evidence.
It mounts only sanitized `.container-workspace`, never the checkout, home,
credentials, Docker socket or devices, and does not use `--privileged`.

Locks support repeatability, not proven byte-identical capsules: vendor BUP
and PKCS#7 tooling can embed time-dependent metadata. Preserve verified outputs
and the locked builder image for exact redeployment. A full locked container
build and hardware installation have not been validated for this extraction.

NVIDIA's public development test certificate is used for stock development
UEFI. Custom fused/secure-boot trust configurations require separately reviewed
signing and private-key management. Disabling VPR removes protected-video
memory and is intended for headless use without secure video playback.
Other carriers, eMMC variants and AGX/Orin targets are outside this workflow.

`prepare-vpr-bsp.sh` preserves the older **R35.6.5 preparation-only** helper and
its backup/idempotence checks. It does not flash and is not the R35.7 build
entry point. `build-capsule-host-bundle.sh` can export the original R35.7 host
generation bundle after fetching the BSP. The old R35.6.5 recovery automation
was absent from the source repository; its broken bundler/test were retired.

## Tests and source export

```sh
python3 test-r35.7-capsule.py
python3 -m unittest test-prepare-vpr-bsp.py test-firmware-workflow.py test-fwupd-package.py
python3 repository.py audit
python3 repository.py export
python3 container-build.py --dry-run --engine podman build
```

Tests use temporary BSP/package/capsule fixtures; no firmware is installed.
The optional downloaded-vendor hook integration test skips without its fixture.
Cabinet tests cover malformed FMP headers, ESRT/CHID matching, raw firmware
version metadata and signed/unsigned cabinet builds parsed by actual fwupd
when it is installed. These tests use synthetic firmware and never install it.
The synthetic package test verifies that the original maintainer hook survives
repacking byte-for-byte and that the new package embeds the custom capsule.
Source export excludes generated state, downloaded vendor archives, keys and
machine-specific files. Third-party firmware/tools/patches/CA roots retain
their original licenses; no umbrella license or binary redistribution grant
is assigned by this repository.

Extracted from `jetson-xavier-kernel` at commit
`c83cb5e11fc5a110518c77f2215f7523e1b7df65` (see source Git history for provenance).
