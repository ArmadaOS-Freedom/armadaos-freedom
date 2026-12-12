#!/usr/bin/env bash
set -euo pipefail

bundles="$(bash build_files/decky-bundle-pins.sh)"
while read -r name track tag; do
    gh api -H 'Accept: application/vnd.github+json' \
        "repos/SteamDeckHomebrew/decky-loader/releases/tags/$tag" || exit 1
done <<<"$bundles" | jq -s '.'
