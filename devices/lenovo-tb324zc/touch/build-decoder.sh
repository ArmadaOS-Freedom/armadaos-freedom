#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-2.0-only
set -euo pipefail

if [[ $# != 3 ]]; then
    echo "Usage: $0 STOCK_RUNTIME_TARBALL NDK_TOOLCHAIN_BIN OUTPUT" >&2
    exit 2
fi
src="$(cd -- "$(dirname -- "$0")" && pwd)"
bundle="$(realpath -e -- "$1")"
cc="$(realpath -e -- "$2")/aarch64-linux-android35-clang"
out="$(realpath -m -- "$3")"
if [[ -e "$out" || -L "$out" ]]; then
    echo "Output already exists: $out" >&2
    exit 1
fi

work="$(mktemp -d "$(dirname -- "$out")/.wuji-decoder.XXXXXXXX")"
trap 'rm -rf -- "$work"' EXIT
cd "$work"
install -m 0644 "$src/decoder.c" lab.c
cp -- "$src/"*.h .
python3 -B - "$src" "$bundle" <<'PY'
from pathlib import Path
import sys

sys.path.insert(0, sys.argv[1])
from config_layout import header

Path("config-abi.inc").write_bytes(header(Path(sys.argv[2]).read_bytes()))
PY
"$cc" -DBOUNDED_CONFIG -O2 -Wall -Wextra -Werror \
    -Wl,--export-dynamic-symbol=ioctrl_spi_sync -Wl,--export-dynamic-symbol=GdixLogPrint \
    -Wl,--export-dynamic-symbol=ConfigInit -Wl,--export-dynamic-symbol=EdgeResFun \
    -o helper lab.c -ldl
printf '%s  %s\n' 42327d09cc8d65c019abddce1fa348a21b6fcfde415cba1dac5df6fc19169fcc helper | sha256sum -c -
ln -- helper "$out"
