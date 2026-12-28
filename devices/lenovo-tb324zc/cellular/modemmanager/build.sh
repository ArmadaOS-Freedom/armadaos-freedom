#!/usr/bin/bash
# SPDX-License-Identifier: GPL-2.0-or-later
# Copyright 2026 danyi and the armadaos-freedom contributors
# Rebuild both sides of the ModemManager ABI from the same Fedora SRPM.
set -euo pipefail
export HOME=/tmp
src=ModemManager-1.24.2-3.fc44
dnf -y install rpm-build rpmdevtools koji 'dnf-command(builddep)'
rpmdev-setuptree
cd /tmp
koji download-build --arch=src "$src"
printf '%s  %s\n' b631c92474bd8cbc5410fab9a80a7522543ef2984ff84c4c12a920c9098d4a7c "$src.src.rpm" | sha256sum -c -
rpm -i "$src.src.rpm"
spec=$HOME/rpmbuild/SPECS/ModemManager.spec
last=$(grep -nE '^(Source|Patch)[0-9]*:' "$spec" | tail -1 | cut -d: -f1)
grep -Eq '^%autosetup[[:space:]].*-p1' "$spec"
cp /input/*.patch "$HOME/rpmbuild/SOURCES/"
sed -i "${last}a Patch9001: 0001-qmi-select-wuji-primary-gw-sim.patch\nPatch9002: 0002-netlink-completion-lifetime.patch" "$spec"
sed -i '/^%autochangelog/d; s/^Release:.*/Release: 3%{?dist}/; s/^%meson /%meson -Db_lto_threads=2 /' "$spec"
dnf -y builddep "$spec"
rpmbuild -bb --define 'dist .fc44.armada.wuji.netlink' "$spec"
mkdir -p /output
for name in ModemManager ModemManager-glib; do
    rpm="$HOME/rpmbuild/RPMS/aarch64/$name-1.24.2-3.fc44.armada.wuji.netlink.aarch64.rpm"
    rpm --checksig "$rpm"
    install -m 0644 "$rpm" /output/
done
