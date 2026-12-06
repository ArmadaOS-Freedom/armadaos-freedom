#!/usr/bin/env bash
# Exercise the read-only bind-mount semantics used by the Decky systemd unit
# without touching the host's installed Loader or running systemd as PID 1.
set -euo pipefail

root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
dropin="$root/system_files/usr/lib/systemd/system/plugin_loader.service.d/50-armada-decky-channel.conf"
grep -Fxq 'Environment=KEEP_SYSTEMD_SERVICE=1' "$dropin"
grep -Fxq 'ReadOnlyPaths=/var/home/armada/homebrew/services' "$dropin"

work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT
mkdir "$work/services" "$work/settings" "$work/plugins"
printf 'loader\n' > "$work/services/PluginLoader"
printf 'v3.3.1\n' > "$work/services/.loader.version"
unshare --mount --propagation private bash -euc '
    services="$1/services"
    mount --bind "$services" "$services"
    mount -o remount,bind,ro "$services"
    if (: > "$services/PluginLoader.new") 2>/dev/null; then
        echo "native update can stage a new Loader" >&2
        exit 1
    fi
    if (printf "preview\n" > "$services/.loader.version") 2>/dev/null; then
        echo "native update can change the version marker" >&2
        exit 1
    fi
    if rm "$services/PluginLoader" 2>/dev/null; then
        echo "native update can remove the Loader" >&2
        exit 1
    fi
    printf "settings\n" > "$1/settings/loader.json"
    printf "plugin\n" > "$1/plugins/example"
' guard "$work"
[[ "$(cat "$work/services/PluginLoader")" == loader ]]
[[ "$(cat "$work/services/.loader.version")" == v3.3.1 ]]
[[ "$(cat "$work/settings/loader.json")" == settings ]]
[[ "$(cat "$work/plugins/example")" == plugin ]]
# Freedom's separate updater runs outside the service's mount namespace.
printf 'replacement\n' > "$work/services/PluginLoader"
[[ "$(cat "$work/services/PluginLoader")" == replacement ]]
