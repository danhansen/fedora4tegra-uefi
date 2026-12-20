# T194 EQOS release: one UEFI and two board-specific payloads

Scope: R35.7.0 unfused development kits, P3668-0000/P3509 and
P2888-0004/P2822 only. Preserve NX's NVIDIA display prefix and the tested
headless AGX layout. Both keep the zero-VPR BCT change. No command here
flashes hardware, changes fuses, or enrolls trust. These are full NVIDIA
bootloader payloads, including BCT and backup GPT entries. Qualify the
partition layout, power, serial and USB recovery before installation.

AGX scope is the Fedora eMMC layout with **26 GiB APP**. Use the same
`-S 26GiB` for initial flashing and BUP generation. R35.7 MB1_BCT embeds
absolute MTS locations. The 28 GiB default moves only the A addresses,
so B can boot and ESRT can report success while the next A boot fails
with MB1 invalid HeaderMagic (binary 6). The packager checks all four
descriptors. Never install this cabinet on a different layout even when
the CHID matches. Check the client layout with tegra-fwupd-platform.

## Trust

Keep three identities separate: HTTPS (Let's Encrypt is fine), the fwupd
Jcat distribution key, and the FMP capsule signer. A private FMP root is
shared by both products. Only its **public** certificate goes to the builder.
Keep encrypted private keys and recovery copies offline. This is capsule
authentication, not SoC secure boot or UEFI Secure Boot provisioning.

Example, in a new empty directory on an offline signer with OpenSSL 3.
Use strong passphrases at the prompts. This creates a dedicated CA and
separate signing leaf; no web certificate or public CA is required.

    umask 077
    openssl req -new -x509 -newkey rsa:3072 -sha256 -days 3650 \
      -subj '/CN=Xavier FMP root/' -keyout root.key -out capsule-root.pem \
      -addext basicConstraints=critical,CA:TRUE,pathlen:0 \
      -addext keyUsage=critical,keyCertSign,cRLSign
    openssl req -new -newkey rsa:3072 -subj '/CN=Xavier FMP releases/' \
      -keyout release.key -out release.csr
    openssl x509 -req -in release.csr -CA capsule-root.pem -CAkey root.key \
      -days 365 -sha256 -out release.crt -extfile <(printf '%s\n' \
      'basicConstraints=critical,CA:FALSE' 'keyUsage=critical,digitalSignature')
    openssl verify -CAfile capsule-root.pem release.crt
    openssl pkcs12 -export -in release.crt -inkey release.key -out release.p12
    openssl pkcs12 -in release.p12 -out signer.pem
    openssl x509 -in capsule-root.pem -noout -fingerprint -sha256

NVIDIA takes the signer certificate and key in a single PEM. The direct
issuer here is the public root. For a hierarchy use the actual intermediate
bundle instead. Never put private material in a build tree. Verify the public
root fingerprint independently before every build. Rehearse signing with
your encrypted key interactively; never put passwords in Make variables.

## Build on a Linux host

From this repository (bash, GNU make, rootless Podman, OpenSSL 3, Git,
Python 3, patch, bzip2). Set the public root and obtain the pristine R35.7
archive per firmware-manifest.json. The recipe checks the archive SHA-256.
Initialize a new private workspace per release. Use the same directory for
both targets; a failed BSP build needs fresh board scratch.

    src=$PWD
    release=$(mktemp -d /var/tmp/tegra-release.XXXXXXXX)
    cp /path/to/public/capsule-root.pem "$release/"
    podman build -t localhost/tegra-uefi:r357 -f containers/uefi.Containerfile containers
    podman build -t localhost/tegra-bup:r357 -f containers/Dockerfile \
      --build-arg BASE_IMAGE="$(jq -r .image containers/builder.lock.json)" \
      --build-arg SNAPSHOT="$(jq -r .ubuntu_snapshot containers/builder.lock.json)" containers
    make -C "$release" -f "$src/tegra.mk" ca="$release/capsule-root.pem" \
      archive=/absolute/path/jetson_linux_r35.7.0_aarch64.tbz2 TEGRA_BOARD=xavier-nx payload
    make -C "$release" -f "$src/tegra.mk" ca="$release/capsule-root.pem" \
      archive=/absolute/path/jetson_linux_r35.7.0_aarch64.tbz2 TEGRA_BOARD=agx-xavier payload

The EDK II preparation step downloads dependencies; compilation and BUP
generation have no network or USB access. The public root is converted with
EDK II BinToPcd and checked in FmpDxe.efi. The original TestRoot.cer file
is retained for comparison; its generated XDR include is replaced.
Use a separate workspace with profile=development for non-deployable tests.

## Sign offline

Transfer the reviewed nx/bl_only_payload and agx/bl_only_payload preserving
their directories. Check hashes against the trusted release record. Use
the reviewed `tegra.mk` and its adjacent `tegra-bup.mk` from the same
revision, plus a clean verified NVIDIA BSP on the signing host
with python (Python 3) and openssl on PATH. Run from the transfer directory:

    make -f /trusted/tegra.mk TEGRA_BOARD=xavier-nx sign bsp=/trusted/Linux_for_Tegra \
      ca=/offline/capsule-root.pem chain=/offline/capsule-root.pem signer=/offline/signer.pem
    make -f /trusted/tegra.mk TEGRA_BOARD=agx-xavier sign bsp=/trusted/Linux_for_Tegra \
      ca=/offline/capsule-root.pem chain=/offline/capsule-root.pem signer=/offline/signer.pem

### Alternative: TPM-backed signing on Fedora

Use the same sign target above, replacing signer=/offline/signer.pem with
**both** signer=/private/leaf.pem (public certificate only) and
tpm_key=/private/leaf.tss (wrapped RSA signing key). Run from a private
transfer directory with access to the correct TPM and tpm2-openssl installed.
Set TPM2OPENSSL_TCTI=device:/dev/tpmrm0 on the physical signing host.
Do not mount the signing directory in the builder or grant the web server
access. Use simple absolute paths without spaces or shell metacharacters
because the vendor generator constructs a shell command.

The opt-in cr50/openssl adapter requests a detached signature without
optional signed attributes. This lets OpenSSL hash content on the CPU;
the TPM performs the RSA signature without requiring HashSequenceStart.
It is not for PKCS#11 or general system use. The default sign target
without tpm_key retains NVIDIA's original behavior.

### Release handoff

Return only nx.Cap and agx.Cap to the release directory. See the integration
repository's FIRMWARE.md for publication. The cabinet gate checks CMS against
the public root, the signed firmware version, exact board spec set and exact
UEFI bytes. Never assume the stock firmware trusts the new root: initial
provisioning on each board requires a separately supervised recovery/flash
or an authorized transition signed with a currently trusted key. Verify
both boot chains separately before retiring any previous signing identity.
