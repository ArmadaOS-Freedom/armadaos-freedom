#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-2.0-only
# A small ARM64 kernel unpacks the unified Image and hands off via kexec_file_load.
set -euo pipefail
usage() {
    echo "Usage: $0 <prepared-linux-tree> <unified-Image> <diagnostic-initrd.gz> <new-output-directory> [--qemu] [--ufs-legacy]" >&2
    exit 2
}
[[ $# -ge 4 ]] || usage
src=$(realpath "$1")
kernel=$(realpath "$2")
initrd=$(realpath "$3")
out=$(realpath -m "$4")
boot=$(cd -- "$(dirname -- "$0")" && pwd)
shift 4
qemu=0
legacy_ufs=0
while (( $# )); do
    case $1 in
        --qemu) [[ $qemu == 0 ]] || usage; qemu=1 ;;
        --ufs-legacy) [[ $legacy_ufs == 0 ]] || usage; legacy_ufs=1 ;;
        *) usage ;;
    esac
    shift
done
test -f "$src/usr/gen_init_cpio.c"
test -f "$kernel"
test -f "$initrd"
gzip -t "$initrd"
if [[ -e $(dirname "$initrd")/module-inputs.sha256 ]]; then
    expected=$(awk '$2 == "vmlinuz" {print $1}' "$(dirname "$initrd")/module-inputs.sha256")
    actual=$(sha256sum < "$kernel")
    [[ ${actual%% *} == "$expected" ]] || {
        echo 'Selected Image differs from the kernel packaged with the USB modules' >&2
        exit 1
    }
fi
python3 -B - "$kernel" <<'PY'
from pathlib import Path
import struct, sys

image = Path(sys.argv[1])
with image.open("rb") as stream:
    header = stream.read(64)
if len(header) != 64 or header[56:60] != b"ARM\x64":
    raise SystemExit("Expected a raw ARM64 Image")
length, flags = struct.unpack_from("<QQ", header, 16)
if not (0 < image.stat().st_size <= length <= 128 * 1024 * 1024) or flags & 1:
    raise SystemExit("Invalid ARM64 Image span or byte order")
PY
tag=$(
    {
        cat "$kernel" "$initrd"
        if (( legacy_ufs )); then
            printf '\0ufs-legacy'
        fi
    } | sha256sum | cut -c1-12
)
board='lenovo,wuji\0qcom,kaanapali'
args="console=tty0 fbcon=nodefer fbcon=rotate:3 clk_ignore_unused pd_ignore_unused regulator_ignore_unused"
if (( qemu )); then
    board=linux,dummy-virt
    args=console=ttyAMA0
fi
args+=" armada.wuji_run=$tag rdinit=/init panic=10 oops=panic"
if (( legacy_ufs )); then
    args+=" ufshcd_core.use_mcq_mode=0 panic_on_warn=1"
fi
mkdir -- "$out"
cd "$out"
"${HOSTCC:-cc}" -O2 "$src/usr/gen_init_cpio.c" -o gen_init_cpio
"${CROSS_COMPILE:-aarch64-linux-gnu-}gcc" -Os -static -s -Wall -Wextra -Werror \
    "-DKERNEL_BYTES=$(stat -c %s "$kernel")" "-DINITRD_BYTES=$(stat -c %s "$initrd")" \
    "-DEXPECTED_BOARD=\"$board\"" "-DNEXT_BOOTARGS=\"$args\"" \
    "$boot/unified_stage.c" -o stage-init
# Keep spaces in caller paths out of gen_init_cpio's whitespace-delimited list.
ln -s "$kernel" target-image
ln -s "$initrd" target-initrd
cat > stage.list <<EOF
dir /dev 0755 0 0
nod /dev/console 0600 0 0 c 5 1
nod /dev/null 0666 0 0 c 1 3
dir /sys 0755 0 0
file /init stage-init 0755 0 0
file /kernel target-image 0444 0 0
file /initrd target-initrd 0444 0 0
EOF
./gen_init_cpio -t 0 stage.list | gzip -n -6 > wuji-stage.cpio.gz
gzip -t wuji-stage.cpio.gz
printf '%s\n' "$tag" > run.tag
printf '%s\n' "$args" > target.cmdline
sha256sum target-image target-initrd wuji-stage.cpio.gz > SHA256SUMS
sha256sum -c SHA256SUMS
