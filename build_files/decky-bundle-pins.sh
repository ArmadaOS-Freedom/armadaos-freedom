#!/usr/bin/env bash
# Emit bundle name, update track and exact upstream tag for each offline Loader.
set -euo pipefail

pins_dir="$(dirname -- "$0")"
has_webpack=false
has_vite=false
for track in stable preview; do
    file="$pins_dir/decky-$track-version"
    tag="$(<"$file")"
    tag="${tag%$'\r'}"
    if [[ ! "$tag" =~ ^v([0-9]+)\.[0-9]+\.[0-9]+(-[0-9A-Za-z][0-9A-Za-z.-]*)?$ ]]; then
        echo "Invalid pinned Decky tag in $file: $tag" >&2
        exit 1
    fi
    if (( 10#${BASH_REMATCH[1]} >= 4 )); then
        has_vite=true
    else
        has_webpack=true
    fi
    printf '%s %s %s\n' "$track" "$track" "$tag"
done

# Keep both Steam UIs bootable when the normal update tracks pin the same family.
if ! "$has_webpack"; then
    echo 'compat-webpack stable v3.3.1'
fi
if ! "$has_vite"; then
    echo 'compat-vite preview v4.0.0-pre2'
fi
