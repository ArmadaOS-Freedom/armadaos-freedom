#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-2.0-only
# Build the RAM diagnostic with the toolchain used for the unified kernel.
set -euo pipefail

usage() {
    echo "Usage: $0 <linux-tree> <new-output-directory> [--display-probe] [--unified-usb <lib/modules/release>] [--storage-probe]" >&2
    exit 2
}
[[ $# -ge 2 ]] || usage
linux=$(realpath "$1")
out=$(realpath -m "$2")
source_dir=$(cd -- "$(dirname -- "$0")" && pwd)
shift 2
sources=("$source_dir/diagnostic_init.c")
modules=
display=0
storage=0
while (( $# )); do
    case $1 in
        --display-probe)
            [[ $display == 0 ]] || usage
            display=1
            sources+=(-DWUJI_DIAGNOSTIC_DISPLAY "$source_dir/diagnostic_display.c")
            shift ;;
        --unified-usb)
            [[ $# -ge 2 && ! $modules ]] || usage
            modules=$(realpath "$2")
            sources+=(-DWUJI_UNIFIED_USB "$source_dir/diagnostic_usb.c")
            shift 2 ;;
        --storage-probe)
            [[ $storage == 0 ]] || usage
            storage=1
            sources+=(-DWUJI_DIAGNOSTIC_STORAGE "$source_dir/diagnostic_storage.c")
            shift ;;
        *) usage ;;
    esac
done
if (( storage )) && [[ ! $modules ]]; then
    usage
fi
test -f "$linux/usr/gen_init_cpio.c"
if [[ $modules ]]; then
    release=$(basename "$modules")
    test -s "$modules/vmlinuz"
    test -f "$modules/dtb/qcom/kaanapali-lenovo-wuji.dtb"
    drivers=(kernel/drivers/phy/phy-nxp-ptn3222.ko kernel/drivers/usb/dwc3/dwc3-qcom.ko)
    for file in "${drivers[@]}"; do
        name=$(basename "$file" .ko)
        test "$(modinfo -F name "$modules/$file")" = "${name//-/_}"
        magic=$(modinfo -F vermagic "$modules/$file")
        [[ ${magic%% *} == "$release" && $magic == *aarch64* ]] || {
            echo "Incompatible module: $file" >&2
            exit 1
        }
        test -z "$(modinfo -F depends "$modules/$file")"
    done
fi
mkdir -- "$out"
cd "$out"
"${HOSTCC:-cc}" -O2 "$linux/usr/gen_init_cpio.c" -o gen_init_cpio
"${CROSS_COMPILE:-aarch64-linux-gnu-}gcc" -O2 -static -Wall -Wextra -Werror "${sources[@]}" -o init
cat > initramfs.list <<EOF
dir /dev 0755 0 0
nod /dev/console 0600 0 0 c 5 1
nod /dev/null 0666 0 0 c 1 3
dir /proc 0755 0 0
dir /sys 0755 0 0
file /init init 0755 0 0
EOF
if [[ $modules ]]; then
    for file in "${drivers[@]}"; do
        name=$(basename "$file")
        cp -- "$modules/$file" "$name"
        printf 'file /%s %s 0444 0 0\n' "$name" "$name" >> initramfs.list
    done
    (cd "$modules" && sha256sum vmlinuz "${drivers[@]}") > module-inputs.sha256
fi
./gen_init_cpio -t 0 initramfs.list | gzip -n -9 > wuji-diagnostic.cpio.gz
gzip -t wuji-diagnostic.cpio.gz
sha256sum wuji-diagnostic.cpio.gz
