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
rpm=armada-denial-wuji-0.7.10-2.aarch64.rpm
test ! -e "$output/$rpm"
test ! -L "$output/$rpm"
expected=319a78fda9a235787e096955566778dfd88f15bf238ee7ff8dfb66b3fa1db84b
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
