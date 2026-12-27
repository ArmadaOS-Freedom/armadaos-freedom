#!/usr/bin/env bash
set -euo pipefail

if [[ $# != 2 ]]; then
    echo 'Usage: build-rpm.sh <verified-deniald> <output-directory>' >&2
    exit 2
fi

here=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
binary=$(realpath -e -- "$1")
output=$(realpath -e -- "$2")
test -d "$output"
rpm=armada-denial-wuji-0.7.10-1.aarch64.rpm
test ! -e "$output/$rpm"
test ! -L "$output/$rpm"
expected=ee041ddd69e5115f80b81c291d64b8ac973e79f32f39455b05303c6305e9e212
digest=$(sha256sum <"$binary")
test "${digest%% *}" = "$expected"

work=$(mktemp -d)
trap 'rm -rf -- "$work"' EXIT
install -D -m 0755 "$binary" "$work/SOURCES/deniald"
install -m 0644 "$here/LICENSE" "$here/GPL-3.0-only.txt" "$work/SOURCES/"
export SOURCE_DATE_EPOCH=1798329600
touch -d "@$SOURCE_DATE_EPOCH" "$work/SOURCES/"*
rpmbuild -bb --target aarch64 --define "_topdir $work" "$here/armada-denial-wuji.spec"
install -m 0644 "$work/RPMS/aarch64/$rpm" "$output/$rpm"
(cd "$output" && sha256sum -- "$rpm")
