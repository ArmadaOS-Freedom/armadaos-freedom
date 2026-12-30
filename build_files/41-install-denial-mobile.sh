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
wuji=$(python3 -B "$verify" --input /packages/denial)
python3 -B "$verify" --control /ctx/decky/freedom-control/decky/armada-control/py_modules

work=$(mktemp -d)
trap 'rm -rf -- "$work"' EXIT
cd "$work"
version=0.7.14-1
release="https://github.com/denialwm/denial/releases/download/v${version%-*}"
main="denial-$version.aarch64.rpm"
engine="denial-flutter-engine-$version.aarch64.rpm"
install -m 0644 "/packages/denial/$wuji" "$wuji"
for rpm in "$main" "$engine"; do
    curl --retry 3 --proto '=https' --proto-redir '=https' -fsSL \
        -o "$rpm" "$release/$rpm"
done
curl --retry 3 --proto '=https' --proto-redir '=https' -fsSL \
    -o release.asc "https://packages.denialwm.org/denial-repo-key.asc"
sha256sum --check --strict <<EOF
a86785179f1d1219f6653a231d7c6d3b4a947b5b3af3e78999ac2e471883bdc0  $main
b0dbb880d7af8b5c2a06d9b3554eefa1a2b6f3fae298684f0ce2785559bc04a3  $engine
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
            share/armada/denial/xdg/denial/settings.json \
            share/armada/denial/outputs.conf; do
    install -Dpm 0644 "$files/$path" "/usr/$path"
done
install -d -m 0755 /usr/local/share/wayland-sessions
install -Dpm 0644 "$files/share/wayland-sessions/armada-denial-mobile.desktop" \
    /usr/share/armada/denial/wayland-sessions/armada-denial-mobile.desktop
systemctl enable armada-denial-desktop.service
systemctl --global enable armada-denial-ime.service armada-denial-environment.service
update-desktop-database -q /usr/share/applications
