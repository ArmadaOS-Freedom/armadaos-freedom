#!/usr/bin/bash
# SPDX-License-Identifier: GPL-2.0-or-later
set -euo pipefail
cd -- "$(dirname -- "${BASH_SOURCE[0]}")"

if [[ $(uname -m) != aarch64 || $(rpm --eval '%{?fedora}') != 44 ]]; then
    echo 'Use a disposable Fedora 44 ARM64 builder.' >&2
    exit 1
fi
out=$(realpath -m -- "${1:?usage: build-rpms.sh OUTPUT_DIRECTORY}")
mkdir -p -- "$out"
if [[ -n $(find "$out" -mindepth 1 -maxdepth 1 -print -quit) ]]; then
    echo "Output directory is not empty: $out" >&2
    exit 1
fi

version=8.1.4
srpm="ffmpeg-${version}-1.fc44.src.rpm"
release=1.fc44.armada.iris
work=$(mktemp -d)
trap 'rm -rf -- "$work"' EXIT
mkdir -p "$work"/{BUILD,BUILDROOT,RPMS,SOURCES,SPECS,SRPMS}

fetch() {
    curl -fSsL --proto '=https' --proto-redir '=https' \
        --connect-timeout 20 --max-time 120 --retry 2 -o "$2" "$1"
}
fetch "https://negativo17.org/repos/multimedia/fedora-44/SRPMS/$srpm" "$work/$srpm"
fetch https://negativo17.org/repos/RPM-GPG-KEY-slaanesh "$work/negativo17.asc"
(
    cd "$work"
    sha256sum -c <<EOF
15de9cc2aea7beb148ffe5b2e3b77c757f175ed563c130466e3f813646408b77  $srpm
cd037a2d00bd3126e808d53921e28ca7bafabc1834abd675d4ad4b5b4d850f49  negativo17.asc
EOF
)
rpmkeys --import "$work/negativo17.asc"
rpmkeys --checksig --verbose "$work/$srpm"

# Scope the multimedia repository to these DNF operations, not the installed image.
dnf=(dnf5 -y --setopt=install_weak_deps=False)
"${dnf[@]}" install rpm-build dnf5-plugins gcc gcc-c++ clang make pkgconf-pkg-config patch
multimedia=(--repofrompath=armada-iris-build,https://negativo17.org/repos/multimedia/fedora-44/aarch64/
    --setopt=armada-iris-build.gpgcheck=1 --setopt="armada-iris-build.gpgkey=file://$work/negativo17.asc")

rpm -i --define "_topdir $work" "$work/$srpm"
spec="$work/SPECS/ffmpeg.spec"
cp patches/*.patch "$work/SOURCES/"
# This exact spec uses %autosetup -p1. Append to the distributor's patch order.
grep -Fxq '%autosetup -p1' "$spec"
awk '
    /^Patch7:/ {
        print
        print "Patch9001:      0001-v4l2-linear-p010.patch"
        print "Patch9002:      0002-iris-capture-order.patch"
        n++
        next
    }
    { print }
    END { if (n != 1) exit 1 }
' "$spec" > "$work/ffmpeg.spec"
mv "$work/ffmpeg.spec" "$spec"

"${dnf[@]}" "${multimedia[@]}" builddep "$spec"
rpmbuild -bb --define "_topdir $work" --define 'dist .fc44.armada.iris' "$spec"

# ffmpeg-libs requires all seven libraries at its exact EVR. Export them together.
rpms=()
for name in ffmpeg ffmpeg-libs libavcodec libavdevice libavfilter libavformat libavutil libswresample libswscale; do
    pkg="$work/RPMS/aarch64/$name-$version-$release.aarch64.rpm"
    [[ $(rpm -qp --qf '%{NAME} %{EPOCHNUM}:%{VERSION}-%{RELEASE}.%{ARCH}' "$pkg") == "$name 1:$version-$release.aarch64" ]]
    rpms+=("$pkg")
done
cp -- "${rpms[@]}" "$out/"
