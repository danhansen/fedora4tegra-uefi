"""R35.7 T194 capsule checks not performed by fwupd's generic cabinet parser."""
import hashlib
from pathlib import Path
import struct
import subprocess
import tempfile
import uuid

ESRT = 'be3f5d68-7654-4ed2-838c-2a2faf901a78'
TEST_ROOT = '2e97891bdbe708aa8cb28fad20a983c7847d4fee4825e94d39fa349ab8b1c426'
BOARDS = {
    'agx': ('72b58622-d4cd-5a62-8ab3-fc78c1a60638', 'Jetson AGX Xavier',
            {'2888-400-0004--1-2-jetson-agx-xavier-devkit-'}, 0),
    'nx': ('9f2f66ba-31cb-559f-a4a7-77cae28503e4', 'Jetson Xavier NX',
           {f'3668-{fab}-0000--1-2-jetson-xavier-nx-devkit-' for fab in ('100', '301')}, 393216),
}


def check_agx_layout(bct):
    # T194 R35.7 signed MB1_BCT: MTS, XUSB and SC7 descriptors contain
    # user-area LBAs, not GPT names. Chain A follows APP, chain B is fixed.
    if len(bct) != 31024 or bct[2992:2996] != b'MBCT':
        raise ValueError('Unrecognized AGX MB1_BCT')
    for name, offset, size, a, b in (
        ('MTS', 5512, 163840, 54525992, 58990592),
        ('MTS', 5544, 4194304, 54526312, 58990912),
        ('XUSB', 5672, 163840, 54554088, 59018688),
        ('SC7', 5768, 131072, 54564648, 59029248),
    ):
        for i, sector in enumerate((a, b)):
            if struct.unpack_from('<4I', bct, offset + 16*i) != (2, 3, sector, size):
                raise ValueError(f'AGX MB1_BCT {name} layout does not match 26 GiB APP')


def check_bup(blob, board, uefi):
    # NVIDIA BUP_generator.py bootloader blob v3, not a kernel payload.
    _, _, specs, prefix = BOARDS[board]
    if len(blob) < 48 or blob[:16] != b'NVIDIA__BLOB__V3':
        raise ValueError('Invalid BUP')
    size, offset, count = struct.unpack_from('<III', blob, 20)
    entry = struct.Struct('<40sIIII128s')
    end = offset + count * entry.size
    if size != len(blob) or offset != 48 or end > size or not uefi:
        raise ValueError('Invalid BUP header or empty UEFI')
    found = set()
    images = []
    bcts = []
    for row in entry.iter_unpack(blob[offset:end]):
        name, pos, length, _, _, spec = row
        spec = spec.rstrip(b'\0').decode('ascii')
        if pos < end or pos + length > size:
            raise ValueError('Invalid BUP image bounds')
        if spec:
            found.add(spec)
        if name.rstrip(b'\0') == b'cpu-bootloader':
            images.append(blob[pos:pos + length])
        if name.rstrip(b'\0') == b'MB1_BCT':
            bcts.append(blob[pos:pos + length])
    if found != specs or len(images) != 1:
        raise ValueError(f'Wrong board specifications or CPU bootloader count: {found}')
    image = images[0]
    if image[2992:2996] != b'CPBL' or image[4096 + prefix:] != uefi:
        raise ValueError('CPU bootloader does not contain the expected UEFI')
    if board == 'agx':
        if len(bcts) != 1:
            raise ValueError('Expected one AGX MB1_BCT')
        check_agx_layout(bcts[0])


def verify(data, board, uefi, ca, development=False):
    """Accept only NVIDIA's single-image R35.7 FMP format, not arbitrary capsules."""
    if len(data) < 128 or data[:16] != uuid.UUID('6dcbd5ed-e82d-4c44-bda1-7194199ad92a').bytes_le:
        raise ValueError('Not an FMP capsule')
    if (struct.unpack_from('<IIII', data, 16) != (32, 0, len(data), 0) or
            struct.unpack_from('<IHHQI', data, 32) != (1, 0, 1, 16, 3) or
            data[52:68] != uuid.UUID(ESRT).bytes_le or
            struct.unpack_from('<IIIQQ', data, 68) != (1, len(data) - 96, 0, 0, 1)):
        raise ValueError('Unexpected FMP header, class or image size')
    length, revision, kind = struct.unpack_from('<IHH', data, 104)
    payload = data[104 + length:]
    if (length <= 24 or (revision, kind) != (0x200, 0xef1) or
            data[112:128] != uuid.UUID('4aafd29d-68df-49ee-8aa9-347d375665a7').bytes_le or
            payload[:16] != struct.pack('<4sIII', b'MSS1', 16, 0x230700, 0x230700)):
        raise ValueError('Unexpected authentication header or firmware version')
    der = subprocess.check_output(['openssl', 'x509', '-in', ca, '-outform', 'DER'])
    if (hashlib.sha256(der).hexdigest() == TEST_ROOT) != development:
        raise ValueError('Wrong signing profile: the NVIDIA test root is development only')
    with tempfile.TemporaryDirectory() as tmp:
        content = Path(tmp) / 'content'
        content.write_bytes(payload + data[96:104])
        # Only the explicitly selected root, never the host trust store or extra PEMs.
        root = Path(tmp) / 'root.pem'
        subprocess.run(['openssl', 'x509', '-inform', 'DER', '-out', root], input=der, check=True)
        subprocess.run(['openssl', 'cms', '-verify', '-binary', '-inform', 'DER',
                        '-content', content, '-CAfile', root, '-no-CApath', '-no-CAstore',
                        '-purpose', 'any', *(['-no_check_time'] if development else [])],
                       input=data[128:104 + length], stdout=subprocess.DEVNULL, check=True)
    check_bup(payload[16:], board, uefi.read_bytes())


def check_build(workspace, ca, development, toolchain='GCC5', platform='Jetson'):
    """Check the compiled FMP trust input, not just the DSC configuration."""
    der = subprocess.check_output(['openssl', 'x509', '-in', ca, '-outform', 'DER'])
    test = workspace / 'edk2/BaseTools/Source/Python/Pkcs7Sign/TestRoot.cer'
    build = workspace / 'Build' / platform / f'RELEASE_{toolchain}'
    fmp = (build / 'AARCH64/FmpDxe.efi').read_bytes()
    if hashlib.sha256(test.read_bytes()).hexdigest() != TEST_ROOT:
        raise ValueError('Unexpected EDK II baseline')
    if platform == 't194_general':
        # R39 FmpDxe consumes a dynamic PCD. Check its XDR value in the
        # generated DXE database and the actual PcdDxe section in FVMAIN.
        fv = build / 'FV'
        pcd = fv / 'Ffs/80CF7257-87AB-47f9-A3FE-D50B76D89541PcdDxe'
        database = (pcd / 'DXEPcdDataBaseSec.raw').read_bytes()
        volume = (fv / 'FVMAIN.Fv').read_bytes()
        xdr = struct.pack('>I', len(der)) + der + bytes(-len(der) % 4)
        if development or xdr not in database or database not in volume:
            raise ValueError('R39 production FMP database or public root mismatch')
        if test.read_bytes() in volume:
            raise ValueError('Development root still present in R39 firmware')
        fmp = database
    if (der == test.read_bytes()) != development or der not in fmp:
        raise ValueError('FmpDxe does not match the requested signing profile')
    if not development and test.read_bytes() in fmp:
        raise ValueError('Development root still present')


if __name__ == '__main__':
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument('workspace', type=Path)
    parser.add_argument('ca', type=Path)
    parser.add_argument('--development', action='store_true')
    parser.add_argument('--toolchain', choices=('GCC5', 'GCC'), default='GCC5')
    parser.add_argument('--platform', choices=('Jetson', 't194_general'), default='Jetson')
    parser.add_argument('--board', choices=BOARDS)
    parser.add_argument('--bup', type=Path)
    options = parser.parse_args()
    if bool(options.board) != bool(options.bup):
        parser.error('--board and --bup must be used together')
    check_build(options.workspace, options.ca, options.development, options.toolchain,
                options.platform)
    if options.bup:
        image = options.workspace / 'images/uefi_Jetson_RELEASE.bin'
        check_bup(options.bup.read_bytes(), options.board, image.read_bytes())
