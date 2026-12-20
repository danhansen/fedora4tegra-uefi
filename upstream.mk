# Experimental firmware and unsigned payloads. Run in a fresh, private directory.
src := $(dir $(abspath $(lastword $(MAKEFILE_LIST))))
SHELL := /bin/bash
.DEFAULT_GOAL := uefi
.DELETE_ON_ERROR:
ifndef ca
$(error Supply ca=/absolute/path/to/public-root.pem)
endif
builder ?= localhost/tegra-uefi:r357
jobs ?= 3
base := https://github.com
edk2 := 556dcfb466e9f05affeaff881d738807f8156d3c
edk2-platforms := 3c3b1168017073c2bb2d97336c5929ebae805be1
edk2-non-osi := 61662e8596dd9a64e3372f9a3ba6622d2628607c
edk2-nvidia := a367e4378727c3bdc152ea769bc824f535c306ad
edk2-nvidia-non-osi := d696a323829ad0bbdb2bb820fb601c3f6ea081aa
ext4 := 4db2845d14425599238be86b8a73d288f7c0b4a6
repos := edk2 edk2-platforms edk2-non-osi edk2-nvidia edk2-nvidia-non-osi ext4
platform_branch ?= r35
ifeq ($(platform_branch),r39)
edk2-nvidia := c21fc392524ab71b36227e9c57dddbb9dcfebdf5
queue := $(src)patches/202611-r39
core_tree := 786c5750c95c7052ecf50a2a32344071b08f1140
platform_tree := 321594ac28f1f6e1a7770ef624f9079461fb6a5f
platform := edk2-nvidia/Platform/NVIDIA/Tegra/PlatformBuild.py
# NVIDIA's source-dir resolver omits optional package roots absent from this checkout.
defconfig := --uefi-source-dir /work --init-defconfig $(dir $(platform))DefConfigs/t194_general.defconfig
cert_include := edk2-nvidia/Platform/NVIDIA/XavierCapsuleRoot.inc
verify_platform := --platform t194_general
else ifeq ($(platform_branch),r35)
queue := $(src)patches/202611
core_tree := c1a31528e1ac568d7325972cc9cad8bf40808da2
platform_tree := 63d732be8442ad07007187f96604fc9b04255c6b
platform := edk2-nvidia/Platform/NVIDIA/Jetson/PlatformBuild.py
cert_include = $(pkcs)/TestRoot.cer.$(pcd).inc
# BinToPcd intentionally replaces this tracked R35 input.
core_generated = ':(exclude)$(patsubst edk2/%,%,$(cert_include))'
else
$(error platform_branch must be r35 or r39)
endif
env := SCRIPT_DIR=/work/edk2-nvidia/Silicon/NVIDIA/scripts && source edk2-nvidia/Silicon/NVIDIA/scripts/setenv_stuart.sh $(platform) && source venv/bin/activate
run = podman run --rm --cpus=$(jobs) --memory=3g -v "$(CURDIR):/work:Z" -w /work \
  -v "$(CURDIR)/ext4/Features/Ext4Pkg:/work/edk2-platforms/Features/Ext4Pkg:ro,Z" \
  -e TOOL_CHAIN_TAG=GCC -e UEFI_RELEASE_ONLY=1 -e FIRMWARE_VERSION_BASE=Xavier-202611 \
  -e GIT_SYNC_REVISION=$$(git -C edk2-nvidia rev-parse --short HEAD^{tree})
pkcs := edk2/BaseTools/Source/Python/Pkcs7Sign
pcd := gFmpDevicePkgTokenSpaceGuid.PcdFmpDevicePkcs7CertBufferXdr
toolchain := GCC
include $(src)tegra-bup.mk
verify := python3 "$(src)tegra_uefi.py" . "$(ca)" --toolchain GCC $(verify_platform)

$(repos):
	git init "$@"
	git -C "$@" remote add origin $(base)/$(if $(filter edk2 ext4,$@),tianocore,NVIDIA)/$(if $(filter ext4,$@),edk2-platforms,$@).git
	git -C "$@" fetch --depth 1 origin $($@)
	git -C "$@" checkout --detach $($@)

# Synthetic commits in disposable build trees need no developer identity.
am := -c user.name=Xavier-Builder -c user.email=builder@xavier.invalid am --no-gpg-sign --committer-date-is-author-date --keep-cr --whitespace=nowarn
.PHONY: replay
ifeq ($(platform_branch),r39)
.PHONY: check-carrier
check-carrier:
	test -n "$(dtbs)"
	$(CC) -std=gnu11 -O2 -fshort-wchar -ffunction-sections -fdata-sections \
	    -Wl,--gc-sections -DMDEPKG_NDEBUG -Wno-incompatible-pointer-types \
	    -include Build/t194_general/RELEASE_GCC/AARCH64/Silicon/NVIDIA/Library/DxeDtPlatformDtbLoaderLib/DxeDtPlatformDtbKernelLoaderLib/DEBUG/AutoGen.h \
	    -Iedk2/MdePkg/Include -Iedk2/MdePkg/Include/X64 -Iedk2/MdeModulePkg/Include \
	    -Iedk2/CryptoPkg/Include -Iedk2/EmbeddedPkg/Include -Iedk2/NetworkPkg/Include \
	    -Iedk2-nvidia/Silicon/NVIDIA/Include -Iedk2-nvidia/Silicon/NVIDIA/Include/Tegra \
	    -Iedk2-nvidia/Silicon/NVIDIA/Library -idirafter edk2/MdePkg/Library/BaseFdtLib \
	    -idirafter edk2/MdePkg/Library/BaseFdtLib/libfdt/libfdt \
	    "$(src)test-xavier-carrier.c" edk2/MdePkg/Library/BaseFdtLib/FdtLib.c \
	    -l:libfdt.so.1 -o test-xavier-carrier
	@set -e; for rev in 100 199 200 399 400 700; do \
	    for ep in '' pcie-c5-endpoint-enable; do \
	        ./test-xavier-carrier "$(dtbs)/tegra194-p2972-0000-xavier.dtb" 2822-0000-$$rev $$ep; \
	    done; \
	done
	@set -e; for sku in 0000 0001; do \
	    for id in 3449-0000-000 3509-0000-100; do \
	        for ep in '' pcie-c5-endpoint-enable 'pcie-c5-endpoint-enable NVHS_PCIE'; do \
	            ./test-xavier-carrier "$(dtbs)/tegra194-p3509-0000+p3668-$$sku-xavier.dtb" $$id $$ep; \
	        done; \
	    done; \
	done

.PHONY: check-capsule
check-capsule:
	$(CC) -std=gnu11 -O2 -fshort-wchar -ffunction-sections -fdata-sections \
	    -Wl,--gc-sections -DMDEPKG_NDEBUG -Iedk2/MdePkg/Include -Iedk2/MdePkg/Include/X64 \
	    -Iedk2/MdeModulePkg/Include -Iedk2/CryptoPkg/Include -Iedk2/EmbeddedPkg/Include \
	    -Iedk2-nvidia/Silicon/NVIDIA/Include -Iedk2-nvidia/Silicon/NVIDIA/Include/Tegra \
	    -Iedk2-nvidia/Silicon/NVIDIA/Library/PlatformBootManagerLib \
	    "$(src)test-xavier-capsule.c" -o test-xavier-capsule
	./test-xavier-capsule
endif

replay: .patched
	test "$$(git -C edk2 rev-parse HEAD^{tree})" = "$(core_tree)"
	test "$$(git -C edk2-nvidia rev-parse HEAD^{tree})" = "$(platform_tree)"
	git -C edk2 diff --exit-code --stat --ignore-submodules=untracked HEAD -- . $(core_generated)
	git -C edk2-nvidia diff --exit-code --stat --ignore-submodules=untracked HEAD -- .

.patched: edk2 edk2-nvidia $(wildcard $(queue)/*/*.patch) $(src)upstream.mk
	$(foreach repo,edk2 edk2-nvidia,test "$$(git -C $(repo) rev-parse HEAD)" = "$($(repo))" && ) true
	git -C edk2 $(am) "$(queue)"/edk2/*.patch
	git -C edk2-nvidia $(am) "$(queue)"/edk2-nvidia/*.patch
	touch $@

support_repos := $(filter-out edk2 edk2-nvidia,$(repos))
.PHONY: check-support
check-support: $(support_repos)
	$(foreach repo,$(support_repos),test "$$(git -C $(repo) rev-parse HEAD)" = "$($(repo))" && ) true
	$(foreach repo,$(support_repos),git -C $(repo) diff --exit-code --stat --ignore-submodules=untracked HEAD -- . && ) true

.sources: .patched $(support_repos) | replay check-support
	git -C edk2 submodule update --init --depth 1 --jobs $(jobs)
	touch $@

.prepared: .sources
	$(run) $(builder) bash -ec 'virtualenv -p python3 venv && venv/bin/pip install -r edk2/pip-requirements.txt && $(env) && stuart_update -c $(platform) $(defconfig) && python edk2/BaseTools/Edk2ToolsBuild.py -t GCC'
	touch $@

.PHONY: prepare uefi
prepare: .prepared
uefi: $(uefi)
	test "$$(git -C edk2-nvidia rev-parse HEAD^{tree})" = "$(platform_tree)"
ifeq ($(platform_branch),r39)
	cmp images/uefi_t194_general_RELEASE.bin $(uefi)
endif
	$(verify)

$(uefi): .prepared $(ca)
	test "$$(git -C edk2-nvidia rev-parse HEAD^{tree})" = "$(platform_tree)"
	openssl x509 -in "$(ca)" -outform DER -out capsule-root.der
	$(run) --network none $(builder) python3 edk2/BaseTools/Scripts/BinToPcd.py -i capsule-root.der -p $(pcd) -x -o $(cert_include)
	$(run) --network none $(builder) bash -ec '$(env) && stuart_build -c $(platform) $(defconfig) -n $(jobs) --target RELEASE DISABLE_DEBUG_MACRO_CHECK=TRUE'
ifeq ($(platform_branch),r39)
	cp images/uefi_t194_general_RELEASE.bin $@
endif
	$(verify)
