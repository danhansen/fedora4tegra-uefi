R35.7 VPR-disabled capsule GENERATION -- no recovery-mode flash
=============================================================
This bundle contains the ORIGINAL NVIDIA R35.7 BSP, its offline BUP/capsule
generation tools, the one-line VPR patch, and build-capsule.py.

On an x86_64 Ubuntu 20.04 machine (no GUI or Jetson USB connection required):
  tar -xzf jetson-r35.7-vpr-capsule-host.tar.gz
  cd jetson-r35.7-vpr-capsule-host
  python3 ./build-capsule.py

Run as an ordinary user with sudo access and an internet connection for APT.
Allow several GB disk space. Use a fresh extraction for each attempt; the
script rejects an existing Linux_for_Tegra to avoid reusing stale payloads.
The NVIDIA dependency script installs general host tools including NFS.

This builds a multi-spec bootloader-only BUP restricted to the SD-card
Xavier NX developer kit and wraps it as a T194 UEFI capsule. It changes only
McVideoProtectSizeMb from 672 MiB to zero before generating the memory BCT.
It does NOT execute a flash command, access USB, or install/schedule firmware.

For the standalone firmware repo, copy these outputs into capsule-r35.7/,
then fetch bootloader_deb and run repack-vpr-bootloader.py before exporting:
  TEGRA_BL-R35.7-VPR-disabled.Cap
  capsule-manifest.json
  bup-contents.txt

The script uses NVIDIA's supplied public development test certificate,
matching stock development UEFI. It is NOT suitable for a custom secure-boot
or fused signing-key configuration. Capsule signing is not the same as SoC
fuse signing. No private deployment keys are included in this bundle.

Installation must replace the stock R35.7 capsule in the bootloader package,
not install stock firmware first and hope it preserves the existing BCT.
A capsule update runs on reboot and updates the non-current firmware slot;
both slots may need a second successful update/reboot to synchronize.
Do not reboot during a partial package transaction. Keep recovery access
and original firmware available even though USB recovery is not required
for the normal capsule update procedure. A/B fallback is not a guarantee
against every firmware failure.

Generation and deployment are not hardware-tested for this custom capsule.
https://docs.nvidia.com/jetson/archives/r35.7.0/DeveloperGuide/SD/Bootloader/UpdateAndRedundancy.html
