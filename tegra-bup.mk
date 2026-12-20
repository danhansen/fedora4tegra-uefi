# The signed BUP and capsule interfaces use the original short directory names.
ifneq ($(origin TEGRA_BOARD),undefined)
payload.xavier-nx := nx
payload.agx-xavier := agx
board ?= $(payload.$(TEGRA_BOARD))
ifeq ($(payload.$(TEGRA_BOARD)),)
$(error TEGRA_BOARD must be xavier-nx or agx-xavier)
endif
ifneq ($(board),$(payload.$(TEGRA_BOARD)))
$(error Conflicting board and TEGRA_BOARD selections)
endif
else
board ?= agx
endif
engine ?= podman
bsp_builder ?= localhost/tegra-bup:r357
archive ?= $(src).container-workspace/downloads/jetson_linux_r35.7.0_aarch64.tbz2
target.agx := jetson-agx-xavier-devkit
# R35.7 encodes absolute MTS LBAs in MB1_BCT. Match the Fedora eMMC flash.
bup_options.agx := -S 26GiB
target.nx := jetson-xavier-nx-devkit
target := $(target.$(board))
ifeq ($(target),)
$(error board must be agx or nx)
endif
uefi := images/uefi_Jetson_RELEASE.bin
bup := $(board)/Linux_for_Tegra/bootloader/payloads_t19x/bl_only_payload
.PHONY: payload
# NVIDIA's BUP scripts mutate the BSP. Never reuse a prior board workspace.
payload: uefi
	test "$$(sha256sum "$(archive)" | cut -d' ' -f1)" = 02c320ed19552d3de38d00d63fea22355665a2a562dd84cbf46b86e9d9c9be24
	mkdir $(board)
	tar -xjf "$(archive)" -C $(board)
	patch -d $(board)/Linux_for_Tegra -p1 --fuzz=0 --forward -i "$(src)patches/bsp/0001-tegra194-disable-vpr.patch"
ifeq ($(board),agx)
	patch -d $(board)/Linux_for_Tegra -p1 --fuzz=0 --forward -i "$(src)patches/bsp/0002-agx-headless.patch"
endif
	cp "$(src)configs/tegra-bup.conf" $(board)/
	cp $(uefi) $(board)/Linux_for_Tegra/bootloader/uefi_jetson.bin
	$(engine) run --rm --network none --user 0 --entrypoint /bin/bash -v "$(CURDIR)/$(board):/stage:Z" -w /stage/Linux_for_Tegra $(bsp_builder) \
	    ./l4t_generate_soc_bup.sh -b $(target) -f /stage/tegra-bup.conf -e t19x_spec -p '--bup-type bl --no-systemimg $(bup_options.$(board))' t19x
	python3 "$(src)tegra_uefi.py" . "$(ca)" $(dev) --toolchain $(toolchain) $(verify_platform) --bup "$(bup)" --board $(board)
	cp "$(bup)" $(board)/bl_only_payload
