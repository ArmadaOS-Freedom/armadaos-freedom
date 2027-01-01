#!/bin/bash
set -euo pipefail

# Run in the Fedora 44 aarch64 package builder with rpmbuild, gpg and gpgv.
if [[ $# -lt 2 || $# -gt 3 || ( $# == 3 && ${3:-} != --runtime-only ) ]]; then
    echo 'usage: build-rpms.sh SOURCES OUTPUT [--runtime-only]' >&2
    exit 2
fi
sources=$(realpath -- "$1")
mkdir -p -- "$2"
output=$(realpath -- "$2")
mode=${3:-}
[[ $(rpm -E '%{_arch} %{fedora}') == 'aarch64 44' ]]
cd -- "$(dirname -- "$0")"
work=$(mktemp -d)
trap 'rm -rf -- "$work"' EXIT
export GNUPGHOME="$work/gnupg" LC_ALL=C SOURCE_DATE_EPOCH=1798149542
install -dm 0700 "$GNUPGHOME"

release_base=https://github.com/denialwm/droidloom/releases/download/packages
curl_options=(--retry 3 --proto '=https' --proto-redir '=https' -fsSL)
fetch() {
    local url=$1 file=${1##*/} digest=$2
    if [[ -f "$sources/$file" ]]; then
        ln -s -- "$sources/$file" "$work/$file"
    else
        curl "${curl_options[@]}" -o "$work/$file" "$url"
    fi
    printf '%s  %s\n' "$digest" "$work/$file" | sha256sum -c --strict >&2
}

fetch https://packages.denialwm.org/denial-repo-key.asc \
    1b388fda64771cdc2b02695b1d418d354d5afe6bc001d69816f1c4ec43bc4b9c
key="$work/denial-repo-key.asc"
fingerprint=$(gpg --batch --show-keys --with-colons "$key" | awk -F: '$1=="fpr" && !seen++ {print $10}')
[[ "$fingerprint" == AE4108FA5E91E26BE0EE331E0F5B3AD16E023091 ]]
gpg --batch --dearmor --output "$work/release.gpg" "$key"

build() {
    local component=$1 release=$2 digest=$3 signature=$4 license=$5
    local file="droidloom-$component-0.1.0-$release-aarch64.pkg.tar.zst"
    fetch "$release_base/$file" "$digest"
    fetch "$release_base/$file.sig" "$signature"
    gpgv --keyring "$work/release.gpg" "$work/$file.sig" "$work/$file"
    for f in denial-session.conf denial-socket.conf denial-mobile.conf armada-denial-android.desktop; do
        [[ -e "$work/$f" ]] || ln -s -- "$PWD/$f" "$work/$f"
    done
    rpmbuild -bb --target aarch64 \
        --define "_topdir $work/rpm-$component" --define "_sourcedir $work" \
        --define "_rpmdir $work/rpms" --define '_rpmformat 4' \
        --define 'use_source_date_epoch_as_buildtime 1' \
        --define 'clamp_mtime_to_source_date_epoch 1' \
        --define '_buildhost armada.invalid' \
        --define "component $component" --define "upstream_release $release" \
        --define "package_license $license" droidloom.spec
}

if [[ "$mode" != --runtime-only ]]; then
    build base 49 \
        40712a6eb1bcc451c8c4bdd2ca5b2951f845d041c4746a4bb2a07b3259b49473 \
        450d5218cefa19853fb6677e8dbb52e30ed000e917deeaf9df81a46ed6f551c3 \
        'GPL-3.0-or-later AND LicenseRef-Android AND Apache-2.0'
    build image 73 \
        943a30a28c8bab3f233fc331bc3dadedfb6227b08cc0cdba81e629b780ab917c \
        765d2a1f1d6170e6fce61ca06df9a3f177838916ab0996d2a9994a20b3b4b06b \
        'GPL-3.0-or-later AND LicenseRef-Android AND LicenseRef-Mesa'
fi
build runtime 73 \
    b3e5db4465786c404a94f67d6606e47a2918a3e1338872b9dd2b80f3147c0fb6 \
    51da089d5dfe89b81739bf0fdc4ee35a5359cb2b4693041164ef56174ccdb506 \
    'GPL-3.0-or-later'
install -m 0644 "$work"/rpms/aarch64/*.rpm "$output/"
