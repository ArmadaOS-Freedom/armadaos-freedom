#!/bin/bash
set -euxo pipefail

# Copy dist from the image build stage, not the source tree. The destination
# keeps the historical armada-control directory name; the source defaults to the
# in-tree plugin and can be overridden for dependency-owned sources.
install_plugin() {
    local name=$1 dist=$2 src=${3:-/ctx/decky/$1} dest=/usr/share/decky-plugins/$1 catalog
    install -d -m 0755 "${dest}"
    cp -a "${src}/plugin.json" "${src}/package.json" "${src}/main.py" "${dest}/"
    cp -a "${src}/py_modules" "${dest}/"
    # The shared common runtime, only for the plugins explicitly scoped to it.
    case "${name}" in
        armada-store|armada-emulation|armada-mobile)
            cp -a /ctx/decky/shared/armada-apps/py_modules/armada_apps "${dest}/py_modules/"
            ;;
    esac
    for catalog in "${src}"/catalog.json "${src}"/catalog-v*.json; do
        [[ ! -f "${catalog}" ]] || cp -a "${catalog}" "${dest}/"
    done
    [[ ! -d "${src}/icons" ]] || cp -a "${src}/icons" "${dest}/"
    [[ ! -d "${src}/templates" ]] || cp -a "${src}/templates" "${dest}/"
    cp -a "${dist}" "${dest}/dist"
    rm -f "${dest}/dist/"*.map
    find "${dest}" -name __pycache__ -type d -prune -exec rm -rf {} +
}
install_plugin armada-control /packages/decky-dist /ctx/decky/freedom-control/decky/armada-control
install_plugin armada-store /packages/decky-store-dist
install_plugin armada-emulation /packages/decky-emulation-dist
install_plugin armada-mobile /packages/decky-mobile-dist
chmod 0755 /usr/lib/decky-loader/armada-decky-sync

decky_tmp_dir="$(mktemp -d)"
cleanup_decky_tmp() {
    rm -rf -- "${decky_tmp_dir}"
}
trap cleanup_decky_tmp EXIT

decky_releases_json="${decky_tmp_dir}/releases.json"
decky_service_tmp="${decky_tmp_dir}/plugin_loader.service"

bundles="$(bash /ctx/build_files/decky-bundle-pins.sh)"
if [[ -e /run/secrets/decky_releases ]]; then
    cp /run/secrets/decky_releases "$decky_releases_json"
else
    while read -r name track tag; do
        curl --retry 12 --retry-delay 10 --proto '=https' --proto-redir '=https' -fsSL \
            "https://api.github.com/repos/SteamDeckHomebrew/decky-loader/releases/tags/$tag" || exit 1
    done <<<"$bundles" | jq -s '.' >"$decky_releases_json"
fi

PYTHONPATH=/usr/lib/armada python3 - "$decky_releases_json" "$decky_tmp_dir" "$bundles" <<'PY'
from dataclasses import asdict
import json
from pathlib import Path
import sys

from updates.decky_release import select_release

metadata, directory, bundles = sys.argv[1:]
with open(metadata, encoding="utf-8") as handle:
    releases = json.load(handle)
for bundle in bundles.splitlines():
    name, track, tag = bundle.split()
    release = select_release(releases, track=track, pinned_tag=tag)
    with (Path(directory) / f"{name}.json").open("w", encoding="utf-8") as handle:
        json.dump(asdict(release), handle)
        handle.write("\n")
PY

while read -r name track tag; do
    release_json="${decky_tmp_dir}/$name.json"
    loader="${decky_tmp_dir}/$name.loader"
    release_url="$(jq -er '.url' "$release_json")"
    curl --retry 12 --retry-delay 10 --proto '=https' --proto-redir '=https' -fL \
        -o "$loader" "$release_url"
    PYTHONPATH=/usr/lib/armada python3 - "$release_json" "$loader" <<'PY'
import json
import sys

from updates.decky_release import DeckyRelease, verify_payload

with open(sys.argv[1], encoding="utf-8") as handle:
    release = DeckyRelease(**json.load(handle))
verify_payload(release, sys.argv[2])
PY
done <<<"$bundles"

stable_tag="$(jq -er .tag "${decky_tmp_dir}/stable.json")"
decky_service_url="https://raw.githubusercontent.com/SteamDeckHomebrew/decky-loader/$stable_tag/dist/plugin_loader-release.service"
curl --retry 12 --retry-delay 10 --proto '=https' --proto-redir '=https' -fsSL "$decky_service_url" |
    sed 's#${HOMEBREW_FOLDER}#/var/home/armada/homebrew#g' >"$decky_service_tmp"

# All OS channels promote the same signed image. Seed the applicable loader on-device.
while read -r name track tag; do
    destination=/usr/share/decky-loader
    if [[ "$name" != stable ]]; then
        destination="$destination/$name"
    fi
    install -d -m 0755 "$destination"
    install -m 0755 "${decky_tmp_dir}/$name.loader" "$destination/PluginLoader"
    printf '%s\n' "$tag" > "$destination/.loader.version"
    install -m 0644 "${decky_tmp_dir}/$name.json" "$destination/release.json"
done <<<"$bundles"
install -D -m 0644 "$decky_service_tmp" /etc/systemd/system/plugin_loader.service

systemctl enable armada-decky-sync.service
systemctl enable plugin_loader.service
systemctl enable armada-decky-ui.path
systemctl enable armada-decky-ui-pending.path
systemctl enable armada-decky-ui.service
