#!/bin/bash
set -euo pipefail

case "${ARMADA_DENIAL_MOBILE:-1}" in
    0) exit 0 ;;
    1) ;;
    *) echo 'ARMADA_DENIAL_MOBILE must be 0 or 1' >&2; exit 2 ;;
esac

test "$(rpm --eval '%{_arch}')" = aarch64
test "$(rpm --eval '%{fedora}')" = 44
verify=/ctx/build_files/verify_denial.py
python3 -B "$verify" --input /packages/denial
python3 -B "$verify" --control /ctx/decky/freedom-control/decky/armada-control/py_modules

work=$(mktemp -d)
trap 'rm -rf -- "$work"' EXIT
cd "$work"
# packages.denialwm.org keeps only the newest builds. The GitHub release of
# the pinned tag keeps the same signed files; the digests below are unchanged.
version=0.7.10-1
release=https://github.com/denialwm/denial/releases/download/v${version%-*}
main="denial-$version.aarch64.rpm"
engine="denial-flutter-engine-$version.aarch64.rpm"
wuji="armada-denial-wuji-$version.aarch64.rpm"
install -m 0644 "/packages/denial/$wuji" "$wuji"
for rpm in "$main" "$engine"; do
    curl --retry 3 --proto '=https' --proto-redir '=https' -fsSL \
        -o "$rpm" "$release/$rpm"
done
curl --retry 3 --proto '=https' --proto-redir '=https' -fsSL \
    -o release.asc "$release/denial-repo-key.asc"
sha256sum --check --strict <<EOF
85c9aee8f2f04a37f7c45ff72177dfb849702ad8a8ef07f3788f814763f86dda  $main
25504aacf7601f23e536423bca3b62e9c2fe1cbda8ae855e36761ff13595c269  $engine
1b388fda64771cdc2b02695b1d418d354d5afe6bc001d69816f1c4ec43bc4b9c  release.asc
EOF
mkdir rpmdb
rpmkeys --dbpath "$work/rpmdb" --import release.asc
rpmkeys --dbpath "$work/rpmdb" --checksig "$main" "$engine"

# Upstream packages have pinned signatures. The Wuji companion is pinned by
# its package digest and requires those exact upstream packages.
dnf5 -y --setopt=localpkg_gpgcheck=False --setopt=install_weak_deps=False \
    install "$work/$main" "$work/$engine" "$work/$wuji" fcitx5 fcitx5-chinese-addons
# Do not offer a generic desktop on every board. Both SDDM and SteamOS
# Manager enumerate files; the latter does not interpret TryExec.
rm -f -- /usr/share/wayland-sessions/denial.desktop
# Denial is an upstream desktop identifier, not in desktop-file-utils' list.
for app in /usr/share/applications/org.denialwm.{Settings,Welcome}.desktop; do
    sed -i '/^\[Desktop Entry\]$/a OnlyShowIn=Denial;' "$app"
done
python3 -B "$verify" --install-launcher

files=/ctx/denial-wuji/usr
for helper in armada-denial-session armada-denial-ime; do
    install -Dpm 0755 "$files/libexec/armada/$helper" "/usr/libexec/armada/$helper"
done
for path in lib/systemd/user/armada-denial-ime.service \
            lib/systemd/user/armada-denial-environment.service \
            lib/systemd/user/gamescope-session-plus@steam.service.d/60-armada-wuji-native-display.conf \
            share/dbus-1/services/org.fcitx.Fcitx5.service \
            lib/systemd/system/armada-denial-desktop.service \
            share/applications/armada-denial-return-to-gamemode.desktop \
            share/armada/denial/outputs.conf; do
    install -Dpm 0644 "$files/$path" "/usr/$path"
done
install -d -m 0755 /usr/local/share/wayland-sessions
install -Dpm 0644 "$files/share/wayland-sessions/armada-denial-mobile.desktop" \
    /usr/share/armada/denial/wayland-sessions/armada-denial-mobile.desktop
systemctl enable armada-denial-desktop.service
systemctl --global enable armada-denial-ime.service armada-denial-environment.service
update-desktop-database -q /usr/share/applications
