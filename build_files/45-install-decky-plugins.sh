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
        armada-store|armada-emulation)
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
chmod 0755 /usr/lib/decky-loader/armada-decky-sync

decky_tmp_dir="$(mktemp -d)"
cleanup_decky_tmp() {
    rm -rf -- "${decky_tmp_dir}"
}
trap cleanup_decky_tmp EXIT

decky_releases_json="${decky_tmp_dir}/releases.json"
decky_service_tmp="${decky_tmp_dir}/plugin_loader.service"

read_decky_pin() {
    local file=$1 tag
    tag="$(<"$file")"
    tag="${tag%$'\r'}"
    if [[ ! "$tag" =~ ^v[A-Za-z0-9._+-]+$ ]]; then
        echo "Invalid pinned Decky tag in $file: $tag" >&2
        return 1
    fi
    printf '%s\n' "$tag"
}

stable_tag="$(read_decky_pin /ctx/build_files/decky-stable-version)"
preview_tag="$(read_decky_pin /ctx/build_files/decky-preview-version)"
if [[ -e /run/secrets/decky_releases ]]; then
    cp /run/secrets/decky_releases "$decky_releases_json"
else
    for tag in "$stable_tag" "$preview_tag"; do
        curl --retry 12 --retry-delay 10 --proto '=https' --proto-redir '=https' -fsSL \
            -o "${decky_tmp_dir}/$tag.json" \
            "https://api.github.com/repos/SteamDeckHomebrew/decky-loader/releases/tags/$tag"
    done
    jq -s '.' "${decky_tmp_dir}/$stable_tag.json" "${decky_tmp_dir}/$preview_tag.json" >"$decky_releases_json"
fi

PYTHONPATH=/usr/lib/armada python3 - "$decky_releases_json" "$decky_tmp_dir" "$stable_tag" "$preview_tag" <<'PY'
from dataclasses import asdict
import json
from pathlib import Path
import sys

from updates.decky_release import select_release

metadata, directory, stable_tag, preview_tag = sys.argv[1:]
with open(metadata, encoding="utf-8") as handle:
    releases = json.load(handle)
for track, tag in (("stable", stable_tag), ("preview", preview_tag)):
    release = select_release(releases, track=track, pinned_tag=tag)
    with (Path(directory) / f"{track}.json").open("w", encoding="utf-8") as handle:
        json.dump(asdict(release), handle)
        handle.write("\n")
PY

for track in stable preview; do
    release_json="${decky_tmp_dir}/$track.json"
    loader="${decky_tmp_dir}/$track.loader"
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
done

decky_service_url="https://raw.githubusercontent.com/SteamDeckHomebrew/decky-loader/$stable_tag/dist/plugin_loader-release.service"
curl --retry 12 --retry-delay 10 --proto '=https' --proto-redir '=https' -fsSL "$decky_service_url" |
    sed 's#${HOMEBREW_FOLDER}#/var/home/armada/homebrew#g' >"$decky_service_tmp"

# All OS channels promote the same signed image. Seed the applicable loader on-device.
install -d -m 0755 /usr/share/decky-loader/preview
install -m 0755 "${decky_tmp_dir}/stable.loader" /usr/share/decky-loader/PluginLoader
printf '%s\n' "$stable_tag" > /usr/share/decky-loader/.loader.version
install -m 0644 "${decky_tmp_dir}/stable.json" /usr/share/decky-loader/release.json
install -m 0755 "${decky_tmp_dir}/preview.loader" /usr/share/decky-loader/preview/PluginLoader
printf '%s\n' "$preview_tag" > /usr/share/decky-loader/preview/.loader.version
install -m 0644 "${decky_tmp_dir}/preview.json" /usr/share/decky-loader/preview/release.json
install -D -m 0644 "$decky_service_tmp" /etc/systemd/system/plugin_loader.service

systemctl enable armada-decky-sync.service
systemctl enable plugin_loader.service
