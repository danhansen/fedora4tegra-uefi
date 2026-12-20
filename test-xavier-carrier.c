// SPDX-License-Identifier: BSD-2-Clause-Patent
// Use the built platform's AutoGen.h and NVIDIA overlay implementation.
// Only boot services, board discovery and the platform resource HOB are simulated.
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "TegraDeviceTreeOverlayLib/TegraDeviceTreeOverlayLibCommon.c"
#include "DxeDtPlatformDtbLoaderLib/DxeDtPlatformDtbKernelLoaderLib.c"

VOID *EFIAPI AllocatePages(UINTN n) { return aligned_alloc(4096, 4096 * n); }
VOID EFIAPI FreePages(VOID *p, UINTN n) { free(p); }
VOID *EFIAPI ZeroMem(VOID *p, UINTN n) { return memset(p, 0, n); }
VOID *EFIAPI CopyMem(VOID *p, CONST VOID *v, UINTN n) { return memmove(p, v, n); }
VOID *EFIAPI AllocateCopyPool(UINTN n, CONST VOID *p) { return memcpy(malloc(n), p, n); }
VOID EFIAPI FreePool(VOID *p) { free(p); }
INTN EFIAPI CompareMem(CONST VOID *p, CONST VOID *v, UINTN n) { return memcmp(p, v, n); }
UINTN EFIAPI AsciiStrLen(CONST CHAR8 *p) { return strlen(p); }
INTN EFIAPI AsciiStrCmp(CONST CHAR8 *p, CONST CHAR8 *q) { return strcmp(p, q); }
INTN EFIAPI AsciiStriCmp(CONST CHAR8 *p, CONST CHAR8 *q) { return strcasecmp(p, q); }
UINT32 EFIAPI MmioRead32(UINTN v) { abort(); }
VOID *EFIAPI AllocateZeroPool(UINTN n) { return calloc(1, n); }

static EEPROM_PART_NUMBER part;
static TEGRA_RESOURCE_INFO resource;
static struct {
    EFI_HOB_GUID_TYPE hob;
    TEGRA_PLATFORM_RESOURCE_INFO platform;
} fake;

GUID gNVIDIAPlatformResourceDataGuid;
VOID *EFIAPI GetFirstGuidHob(CONST EFI_GUID *guid) {
    fake.hob.Header.HobLength = sizeof(fake.hob) + sizeof(fake.platform);
    fake.platform.ResourceInfo = &resource;
    return &fake;
}

TEGRA_PLATFORM_TYPE TegraGetPlatform(VOID) { return 0; }

static unsigned calls;
static BOOLEAN fail;

EFI_STATUS EFIAPI ApplyTegraDeviceTreeOverlay(VOID *dt, VOID *o, CHAR8 *m) {
    OVERLAY_BOARD_INFO info = {.IdCount = 1, .ProductIds = &part};
    calls++;
    if (fail) {
        ZeroMem(dt, sizeof(FDT_HEADER));
        return EFI_DEVICE_ERROR;
    }
    return ApplyTegraDeviceTreeOverlayCommon(dt, o, m, &info);
}

#define C1 "/bus@0/pcie@14100000"
#define C5 "/bus@0/pcie@141a0000"
#define PROP(n, p) FdtGetProp(dt, FdtPathOffset(dt, n), p, NULL)
#define HAS(n, p) (PROP(n, p) != NULL)
#define U32(n, p) Fdt32ToCpu(*(CONST UINT32 *)PROP(n, p))
#define OK(n) (!strcmp(PROP(n, "status"), "okay"))

int main(int argc, char **argv) {
    assert(argc >= 3);
    FILE *f = fopen(argv[1], "rb");
    assert(f);
    static UINT64 dt[65536], original[65536];
    size_t length = fread(dt, 1, sizeof(dt), f);
    fclose(f);
    assert(length && length == FdtTotalSize(dt) && length <= sizeof(dt) / 2);
    assert(!FdtOpenInto(dt, dt, 2 * length));
    snprintf((char *)&part, sizeof(part), "699-8%s L.0", argv[2]);
    resource.DtbLoadAddress = (UINTN)dt;
    int odm = FdtAddSubnode(dt, FdtPathOffset(dt, "/chosen"), "odm-data");
    assert(odm > 0);
    for (int i = 3; i < argc; i++)
        assert(!FdtSetProp(dt, odm, argv[i], NULL, 0));

    int off = FdtPathOffset(dt, "/firmware/uefi");
    assert(off > 0);
    memcpy(original, dt, sizeof(dt));
    fail = TRUE;
    assert(ApplyCarrierOverlay(dt, off, "kernel") == EFI_DEVICE_ERROR);
    assert(!memcmp(original, dt, sizeof(dt)));
    fail = FALSE;
    assert(!ApplyCarrierOverlay(dt, off, "kernel"));
    assert(!HAS("/firmware/uefi", "nvidia,carrier-overlay"));
    assert(!ApplyCarrierOverlay(dt, FdtPathOffset(dt, "/firmware/uefi"), "kernel"));
    assert(calls == 2);

    int agx = FdtPathOffset(dt, "/regulator-vdd-5v0-sata") > 0;
    int ep = argc > 3 && (agx || argc > 4);
    assert(OK(C5) == !ep);
    assert(OK("/bus@0/pcie-ep@141a0000") == ep);
    if (agx) {
        int rev = atoi(argv[2] + 10);
        assert((HAS(C1, "max-link-speed") && U32(C1, "max-link-speed") == 1) == (rev < 200));
        assert(HAS(C1 "/pcie@0,0", "aspm-no-l0s") == (rev < 400));
        assert(HAS(C1 "/pcie@0,0", "aspm-no-l1") == (rev < 400));
        assert(HAS(C1 "/pcie@0,0", "aspm-no-l1ss"));
        assert(HAS("/regulator-vdd-5v0-sata", "enable-active-high") == (rev >= 400));
        assert(HAS("/regulator-vdd-3v3-pcie", "gpio") == (rev >= 400));
        assert(HAS("/regulator-vdd-12v-pcie", "gpio") == (rev >= 400));
    } else {
        int narrow = !strncmp(argv[2], "3449-", 5);
        assert(OK("/bus@0/pcie@14160000") == !narrow);
        assert(U32(C5, "num-lanes") == (narrow ? 1 : 8));
        assert(FdtStringListCount(dt, FdtPathOffset(dt, C5), "phy-names") == (narrow ? 1 : 8));
        assert(U32(C5, "phys") == U32("/bus@0/phy@3eb0000", "phandle"));
    }
    puts("PASS");
}
