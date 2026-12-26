#!/bin/bash
set -euo pipefail

case "${ARMADA_DENIAL_MOBILE:-0}" in
    0) exit 0 ;;
    1) ;;
    *) echo 'ARMADA_DENIAL_MOBILE must be 0 or 1' >&2; exit 2 ;;
esac

test "$(rpm --eval '%{_arch}')" = aarch64
test "$(rpm --eval '%{fedora}')" = 44
control=/ctx/decky/freedom-control/decky/armada-control/py_modules
PYTHONPATH="$control" python3 -B - <<'PY'
import inspect
from armada_control.system import desktop_modes

if not inspect.signature(desktop_modes).parameters or not any(
    item["data"] == "denial" for item in desktop_modes({"modes": ["denial"]})
):
    raise SystemExit("Denial Mobile needs a Freedom Control revision with the third desktop option")
PY

work=$(mktemp -d)
trap 'rm -rf -- "$work"' EXIT
cd "$work"
repo=https://packages.denialwm.org
version=0.7.10-1
main="denial-$version.aarch64.rpm"
engine="denial-flutter-engine-$version.aarch64.rpm"
for rpm in "$main" "$engine"; do
    curl --retry 3 --proto '=https' --proto-redir '=https' -fsSL \
        -o "$rpm" "$repo/rpm/fedora/44/aarch64/Packages/$rpm"
done
curl --retry 3 --proto '=https' --proto-redir '=https' -fsSL \
    -o release.asc "$repo/denial-repo-key.asc"
sha256sum --check --strict <<EOF
85c9aee8f2f04a37f7c45ff72177dfb849702ad8a8ef07f3788f814763f86dda  $main
25504aacf7601f23e536423bca3b62e9c2fe1cbda8ae855e36761ff13595c269  $engine
1b388fda64771cdc2b02695b1d418d354d5afe6bc001d69816f1c4ec43bc4b9c  release.asc
EOF
mkdir rpmdb
rpmkeys --dbpath "$work/rpmdb" --import release.asc
rpmkeys --dbpath "$work/rpmdb" --checksig "$main" "$engine"

# These are the only local inputs, already checked against the pinned key in
# an isolated keyring. Do not add the third-party repo or key to the image.
dnf5 -y --setopt=localpkg_gpgcheck=False --setopt=install_weak_deps=False \
    install "$work/$main" "$work/$engine" fcitx5 fcitx5-chinese-addons
# Only the Armada entry supplies the board check and the mobile session profile.
rm -f -- /usr/share/wayland-sessions/denial.desktop

files=/ctx/denial-wuji/usr
for helper in armada-denial-session armada-denial-ime; do
    install -Dpm 0755 "$files/libexec/armada/$helper" "/usr/libexec/armada/$helper"
done
for path in lib/systemd/user/armada-denial-ime.service \
            lib/systemd/user/armada-denial-environment.service \
            lib/systemd/user/gamescope-session-plus@steam.service.d/60-armada-wuji-native-display.conf \
            share/dbus-1/services/org.fcitx.Fcitx5.service \
            share/wayland-sessions/armada-denial-mobile.desktop \
            share/applications/armada-denial-return-to-gamemode.desktop \
            share/armada/denial/outputs.conf; do
    install -Dpm 0644 "$files/$path" "/usr/$path"
done
systemctl --global enable armada-denial-ime.service armada-denial-environment.service
update-desktop-database -q /usr/share/applications
