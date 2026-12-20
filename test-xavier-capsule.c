// SPDX-License-Identifier: BSD-2-Clause-Patent
// Compile the actual platform policy with EDK headers and simulated storage.
// No device, signing key or privileged access is needed.
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#undef NULL
#include <PiDxe.h>
#include <Library/PcdLib.h>
#define _PCD_GET_MODE_BOOL_PcdCapsuleOnDiskSupport TRUE
#define _PCD_GET_MODE_PTR_PcdSystemFmpCapsuleImageTypeIdGuid (&target)
#define _PCD_GET_MODE_32_PcdMaxSizeNonPopulateCapsule SIZE_64MB
static EFI_GUID target = {0xbe3f5d68,0x7654,0x4ed2,{0x83,0x8c,0x2a,0x2f,0xaf,0x90,0x1a,0x78}};
extern EFI_GUID gNVIDIAPlatformResourceDataGuid, gNVIDIAPublicVariableGuid, gEfiPartTypeSystemPartGuid;
#include "XavierEmmcCapsule.c"

EFI_GUID gEfiFmpCapsuleGuid = EFI_FIRMWARE_MANAGEMENT_CAPSULE_ID_GUID;
static EFI_STATUS deletion, flush, lookup, result;
static int deletes, flushes, probes;
static EFI_FILE_PROTOCOL file;

static EFI_STATUS EFIAPI remove_file(EFI_FILE_PROTOCOL *f) {
    assert(f == &file);
    deletes++;
    return deletion;
}

static EFI_STATUS EFIAPI flush_media(EFI_BLOCK_IO_PROTOCOL *b) {
    assert(deletes == 1);
    flushes++;
    return flush;
}

static EFI_STATUS EFIAPI close_file(EFI_FILE_PROTOCOL *f) {
    assert(f == &file && lookup == EFI_SUCCESS);
    return EFI_SUCCESS;
}

static EFI_STATUS EFIAPI probe(EFI_FILE_PROTOCOL *root, EFI_FILE_PROTOCOL **out,
                               CHAR16 *name, UINT64 mode, UINT64 attrs) {
    assert(flushes == 1 && mode == EFI_FILE_MODE_READ);
    probes++;
    *out = &file;
    return lookup;
}

BOOLEAN EFIAPI CompareGuid(const GUID *a, const GUID *b) {
    return memcmp(a, b, sizeof(*a)) == 0;
}

UINT64 EFIAPI ReadUnaligned64(const void *p) {
    UINT64 n;
    memcpy(&n, p, sizeof(n));
    return n;
}

// Only the policy is under test, not EDK's parser or signature verification.
EFI_STATUS EFIAPI SupportCapsuleImage(EFI_CAPSULE_HEADER *h) {
    return result;
}

int main(void) {
    EFI_BLOCK_IO_PROTOCOL block = {.FlushBlocks = flush_media};
    EFI_FILE_PROTOCOL root = {.Open = probe};
    EFI_STATUS outcomes[] = {EFI_SUCCESS, EFI_WARN_DELETE_FAILURE, EFI_DEVICE_ERROR,
                             EFI_NOT_FOUND, EFI_WRITE_PROTECTED};
    file.Delete = remove_file;
    file.Close = close_file;
    for (unsigned i = 0; i < ARRAY_SIZE(outcomes); i++)
        for (unsigned j = 0; j < ARRAY_SIZE(outcomes); j++)
            for (unsigned k = 0; k < ARRAY_SIZE(outcomes); k++) {
                deletion = outcomes[i];
                flush = outcomes[j];
                lookup = outcomes[k];
                deletes = flushes = probes = 0;
                assert(ConsumeFile(&root, &file, &block, L"test.cap") ==
                       (i == 0 && j == 0 && lookup == EFI_NOT_FOUND));
                assert(deletes == 1 && flushes == (i == 0) && probes == (!i && !j));
            }

    struct {
        EFI_CAPSULE_HEADER outer;
        UINT32 pad;
        EFI_FIRMWARE_MANAGEMENT_CAPSULE_HEADER fmp;
        UINT64 offset;
        EFI_FIRMWARE_MANAGEMENT_CAPSULE_IMAGE_HEADER image;
        UINT64 payload;
    } sample = {0};
    EFI_CAPSULE_HEADER *h = &sample.outer;
    h->CapsuleGuid = gEfiFmpCapsuleGuid;
    h->HeaderSize = OFFSET_OF(typeof(sample), fmp);
    h->CapsuleImageSize = sizeof(sample);
    sample.fmp.Version = 1;
    sample.fmp.PayloadItemCount = 1;
    sample.offset = OFFSET_OF(typeof(sample), image) - h->HeaderSize;
    sample.image.UpdateImageTypeId = target;
    assert(IsSystemCapsule(h, sizeof(sample), &target));
    assert(!IsSystemCapsule(h, sizeof(sample)-1, &target));
    assert(!IsSystemCapsule(h, sizeof(sample), &gEfiFmpCapsuleGuid));
    result = EFI_INVALID_PARAMETER;
    assert(!IsSystemCapsule(h, sizeof(sample), &target));
    result = EFI_SUCCESS;
    sample.fmp.EmbeddedDriverCount = 1;
    assert(!IsSystemCapsule(h, sizeof(sample), &target));
    sample.fmp.EmbeddedDriverCount = 0;
    h->Flags = CAPSULE_FLAGS_PERSIST_ACROSS_RESET;
    assert(!IsSystemCapsule(h, sizeof(sample), &target));
    puts("125 consumption cases and 6 system capsule policy cases passed");
}
