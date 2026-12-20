# Run in a private scratch directory, one per signing identity. No device access.
src := $(dir $(abspath $(lastword $(MAKEFILE_LIST))))
SHELL := /bin/bash
.DELETE_ON_ERROR:
profile ?= production
builder ?= localhost/tegra-uefi:r357
.DEFAULT_GOAL := uefi
toolchain := GCC5
include $(src)tegra-bup.mk
ifeq ($(profile),development)
override ca := $(CURDIR)/edk2/BaseTools/Source/Python/Pkcs7Sign/TestRoot.pub.pem
$(ca): edk2
	test -f "$@"
dev := --development
else ifeq ($(profile),production)
ifndef ca
$(error Specify ca=/absolute/path/to/public-root.pem or profile=development)
endif
else
$(error Unsupported profile)
endif

repos := edk2 edk2-platforms edk2-non-osi edk2-nvidia edk2-nvidia-non-osi
edk2 := 7ce806d3196223a4f829afd25b288058a9aced7f
edk2-platforms := 3c3b1168017073c2bb2d97336c5929ebae805be1
edk2-non-osi := 61662e8596dd9a64e3372f9a3ba6622d2628607c
edk2-nvidia := a367e4378727c3bdc152ea769bc824f535c306ad
edk2-nvidia-non-osi := d696a323829ad0bbdb2bb820fb601c3f6ea081aa
patch := $(src)patches/uefi/0001-EqosDeviceDxe-enable-T194-enhanced-addressing-before.patch
run = $(engine) run --rm --cpus=5 --memory=4g --memory-swap=4g -v "$(CURDIR):/work:Z" -w /work -e UEFI_RELEASE_ONLY=1
platform := edk2-nvidia/Platform/NVIDIA/Jetson/PlatformBuild.py
scripts := edk2-nvidia/Silicon/NVIDIA/scripts
pkcs := edk2/BaseTools/Source/Python/Pkcs7Sign
pcd := gFmpDevicePkgTokenSpaceGuid.PcdFmpDevicePkcs7CertBufferXdr

.PHONY: prepare uefi
prepare: .prepared
$(repos):
	git clone --depth 1 --branch r35.7 https://github.com/NVIDIA/$@.git $@

.prepared: $(repos) $(patch)
	$(foreach repo,$(repos),test "$$(git -C $(repo) rev-parse HEAD)" = "$($(repo))" && ) true
	git -C edk2 submodule update --init --depth 1 --jobs 5
	git -C edk2-nvidia am --keep-cr --whitespace=nowarn "$(patch)"
	$(run) -e STUART_BUILD_OPTIONS=-n5 $(builder) $(scripts)/prepare_stuart.sh $(platform)
	touch $@

uefi: $(uefi)
	python3 "$(src)tegra_uefi.py" . "$(ca)" $(dev)

$(uefi): .prepared $(ca) $(src)tegra.mk
	openssl x509 -in "$(ca)" -outform DER -out capsule-root.der
	$(run) --network none $(builder) python3 edk2/BaseTools/Scripts/BinToPcd.py -i capsule-root.der -p $(pcd) -x -o $(pkcs)/TestRoot.cer.$(pcd).inc
	$(run) --network none -e STUART_BUILD_OPTIONS=-n5 $(builder) $(scripts)/build_stuart.sh $(platform)
	python3 "$(src)tegra_uefi.py" . "$(ca)" $(dev)

# Run on the signing host using a trusted, clean BSP, not executable input
# supplied by the builder. Only the reviewed board BUP crosses this boundary.
.PHONY: sign
ifneq ($(strip $(tpm_key)),)
sign: export TEGRA_TPM_KEY := $(abspath $(tpm_key))
sign: export PATH := $(src)cr50:$(PATH)
endif
sign:
	test "$(profile)" = production
	test -f "$(signer)" -a -f "$(chain)" -a -f "$(ca)"
ifneq ($(strip $(tpm_key)),)
	test -x "$(src)cr50/openssl"
	grep -qx -- '-----BEGIN TSS2 PRIVATE KEY-----' "$$TEGRA_TPM_KEY"
	openssl verify -purpose any -CAfile "$(ca)" -no-CApath -no-CAstore -untrusted "$(chain)" "$(signer)"
endif
	test -f "$(bsp)/generate_capsule/l4t_generate_soc_capsule.sh"
	test ! -e "$(board).Cap"
	bash "$(bsp)/generate_capsule/l4t_generate_soc_capsule.sh" \
	    -i "$(CURDIR)/$(board)/bl_only_payload" -o "$(CURDIR)/$(board).Cap" \
	    --signer-private-cert "$(signer)" --other-public-cert "$(chain)" --trusted-public-cert "$(ca)" t194
