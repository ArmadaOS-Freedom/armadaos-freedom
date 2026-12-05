#!/usr/bin/env bash
set -euo pipefail

fetch_release() {
    local file=$1 tag
    tag="$(<"$file")"
    tag="${tag%$'\r'}"
    if [[ ! "$tag" =~ ^v[A-Za-z0-9._+-]+$ ]]; then
        echo "Invalid pinned Decky tag in $file: $tag" >&2
        return 1
    fi
    gh api -H 'Accept: application/vnd.github+json' \
        "repos/SteamDeckHomebrew/decky-loader/releases/tags/$tag"
}

stable_json="$(fetch_release build_files/decky-stable-version)"
preview_json="$(fetch_release build_files/decky-preview-version)"
jq -n --argjson stable "$stable_json" --argjson preview "$preview_json" '[$stable, $preview]'
