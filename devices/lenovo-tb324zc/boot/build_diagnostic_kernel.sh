#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-2.0-only
# Build out of tree against the same patched sources used by Freedom.
set -euo pipefail

if [[ $# -lt 2 || $# -gt 3 ]]; then
    echo "Usage: $0 <prepared-linux-tree> <new-output-directory> [--usb|--stage]" >&2
    exit 2
fi
src=$(realpath "$1")
out=$(realpath -m "$2")
boot=$(cd -- "$(dirname -- "$0")" && pwd)
dts="$src/arch/arm64/boot/dts/qcom"
profile=display
case ${3:-} in
    '') ;;
    --usb) profile=usb ;;
    --stage) profile=stage ;;
    *) echo "Unknown diagnostic profile: $3" >&2; exit 2 ;;
esac
if [[ ! -f "$dts/kaanapali-lenovo-wuji.dts" || ! -f "$src/usr/gen_init_cpio.c" ]]; then
    echo "Use a Freedom kernel tree prepared with KERNEL_HOST_CHECKS_ONLY=1" >&2
    exit 2
fi
mkdir -- "$out"
mkdir "$out/obj"
export ARCH=arm64 CROSS_COMPILE=${CROSS_COMPILE:-aarch64-linux-gnu-}
build=(make -s -C "$src" O="$out/obj" -j "${JOBS:-8}")
cat "$boot/linux-diagnostic.config" > "$out/requested.config"
case $profile in
    usb) cat "$boot/linux-usb-diagnostic.config" >> "$out/requested.config" ;;
    stage) printf '%s\n' CONFIG_KEXEC_FILE=y CONFIG_HOTPLUG_CPU=y CONFIG_PRINTK_TIME=y >> "$out/requested.config" ;;
esac
"${build[@]}" KCONFIG_ALLCONFIG="$out/requested.config" allnoconfig
while IFS= read -r setting; do
    if [[ $setting == CONFIG_*=y ]] && ! grep -qxF "$setting" "$out/obj/.config"; then
        echo "Unsatisfied diagnostic option: $setting" >&2
        exit 1
    fi
done < "$out/requested.config"
if grep -Eq '^CONFIG_(SCSI|MMC|MTD|USB_STORAGE|REMOTEPROC|DRM_MSM|USB_DUMMY_HCD)=y' "$out/obj/.config"; then
    echo 'Unexpected storage, coprocessor, display takeover or virtual USB driver' >&2
    exit 1
fi
"${build[@]}" LOCALVERSION="-freedom-wuji-$profile" Image qcom/kaanapali-lenovo-wuji.dtb
cp "$out/obj/arch/arm64/boot/Image" "$out/Image"
cp "$out/obj/.config" "$out/kernel.config"
if [[ $profile == usb ]]; then
    # Apply the diagnostic additions without editing the kernel tree or its Makefile.
    printf '%s\n' '#include "kaanapali-lenovo-wuji.dts"' \
        '#include "wuji-usb-diagnostic.dtsi"' > "$out/usb.dts"
    inc="$src/scripts/dtc/include-prefixes"
    "${HOSTCC:-cc}" -E -nostdinc -I "$boot" -I "$dts" -I "$inc" -undef -D__DTS__ \
        -x assembler-with-cpp "$out/usb.dts" -o "$out/usb.pp.dts"
    "$out/obj/scripts/dtc/dtc" -b 0 -i "$dts" -i "$inc" \
        -Wno-unique_unit_address -Wno-unit_address_vs_reg -Wno-avoid_unnecessary_addr_size \
        -Wno-alias_paths -Wno-interrupt_map -Wno-simple_bus_reg \
        -o "$out/wuji.dtb" "$out/usb.pp.dts"
    test "$(fdtget -ts "$out/wuji.dtb" /soc@0/usb@a600000 dr_mode)" = peripheral
else
    cp "$out/obj/arch/arm64/boot/dts/qcom/kaanapali-lenovo-wuji.dtb" "$out/wuji.dtb"
fi
test "$(fdtget -ts "$out/wuji.dtb" / compatible)" = 'lenovo,wuji qcom,kaanapali'
for node in /soc@0/ufs@1d84000 /soc@0/remoteproc@d00000 /chosen/framebuffer; do
    test "$(fdtget -ts "$out/wuji.dtb" "$node" status)" = disabled
done
(cd "$out" && sha256sum Image wuji.dtb kernel.config > SHA256SUMS && sha256sum -c SHA256SUMS)
