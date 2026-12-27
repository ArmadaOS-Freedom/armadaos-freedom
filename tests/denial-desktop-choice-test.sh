#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
work=$(mktemp -d)
trap 'rm -rf -- "$work"' EXIT
cat >"$work/steamosctl" <<'EOF'
#!/bin/bash
if [[ "$1" == get-default-desktop-session ]]; then
    printf '%s\n' "${SELECTED_SESSION:-armada-plasma-mobile.desktop}"
else
    printf '%s\n' "$*" >"$SELECT_LOG"
fi
EOF
cat >"$work/denial" <<'EOF'
#!/bin/bash
case "$1" in
    --available) [[ "${DENIAL_AVAILABLE:-0}" == 1 ]] ;;
    --switch-from-game) printf '%s\n' "$*" >"$SELECT_LOG" ;;
    *) exit 2 ;;
esac
EOF
chmod 0755 "$work/steamosctl" "$work/denial"
export SELECT_LOG="$work/log" ARMADA_STEAMOSCTL="$work/steamosctl" ARMADA_DENIAL_SESSION="$work/denial"

check() {
    local expected=$1
    shift
    env "$@" /bin/bash "$ROOT/system_files/usr/libexec/os-session-select" desktop
    [[ "$(<"$SELECT_LOG")" == "$expected" ]]
}
check 'switch-to-desktop-mode'
check 'switch-to-desktop-mode' SELECTED_SESSION=armada-plasma.desktop
check '--switch-from-game' SELECTED_SESSION=armada-denial-mobile.desktop DENIAL_AVAILABLE=1
check 'switch-to-desktop-mode armada-plasma-mobile.desktop' SELECTED_SESSION=armada-denial-mobile.desktop
printf '%s\n' 'Desktop choice tests passed'
