#!/bin/bash
set -euo pipefail

case "${ARMADA_DROIDLOOM:-0}" in
    0) exit 0 ;;
    1) ;;
    *) echo 'ARMADA_DROIDLOOM must be 0 or 1' >&2; exit 2 ;;
esac
if [[ "${ARMADA_DENIAL_MOBILE:-0}" != 1 ]]; then
    echo 'ARMADA_DROIDLOOM requires ARMADA_DENIAL_MOBILE=1' >&2
    exit 2
fi
[[ $(rpm -E '%{_arch} %{fedora}') == 'aarch64 44' ]]
rpm -q denial >/dev/null

# Inputs come from the preview RPM builder, not a package repository on the device.
if [[ ! "${ARMADA_DROIDLOOM_RPMS:-}" =~ ^build-inputs/([^/]+\.tar)$ ]]; then
    echo 'Expected build-inputs/<bundle>.tar' >&2
    exit 2
fi
bundle="/packages/droidloom/${BASH_REMATCH[1]}"
if [[ ! -f "$bundle" || ! -s "$bundle" || -L "$bundle" ||
      ! "${ARMADA_DROIDLOOM_RPMS_SHA256:-}" =~ ^[0-9a-f]{64}$ ]]; then
    echo 'The pinned DroidLoom RPM bundle and its SHA-256 are required' >&2
    exit 2
fi
digest=$(sha256sum <"$bundle")
if [[ "${digest%% *}" != "$ARMADA_DROIDLOOM_RPMS_SHA256" ]]; then
    echo 'DroidLoom RPM bundle digest mismatch' >&2
    exit 2
fi
work=$(mktemp -d)
trap 'rm -rf -- "$work"' EXIT
rpms=(droidloom-base-0.1.0-49.armada.fc44.aarch64.rpm
      droidloom-image-0.1.0-73.armada.fc44.aarch64.rpm
      droidloom-runtime-0.1.0-73.armada.fc44.aarch64.rpm)
# tar -cf bundle.tar *.rpm stores exactly these root-level member names.
tar -xf "$bundle" -C "$work" --no-same-owner --no-same-permissions -- "${rpms[@]}"
for i in "${!rpms[@]}"; do
    file=${rpms[i]}
    rpm_path="$work/$file"
    [[ -f "$rpm_path" && ! -L "$rpm_path" ]]
    [[ $(rpm -qp --qf '%{NAME}-%{VERSION}-%{RELEASE}.%{ARCH}.rpm' "$rpm_path") == "$file" ]]
    rpms[i]=$rpm_path
done
dnf5 -y --setopt=localpkg_gpgcheck=False --setopt=install_weak_deps=False install "${rpms[@]}"
integration="$(dirname -- "${BASH_SOURCE[0]}")/droidloom"
install -Dpm 0644 "$integration/sync_locale.py" /usr/libexec/armada/droidloom-locale.py
install -Dpm 0644 "$integration/armada-droidloom-locale.service" \
    /usr/lib/systemd/user/armada-droidloom-locale.service
install -Dpm 0644 "$integration/70-armada-locale.conf" \
    /usr/lib/systemd/user/droidloom.service.d/70-armada-locale.conf
install -Dpm 0644 "$integration/60-armada-media.conf" \
    /usr/lib/systemd/system/droidloomd.service.d/60-armada-media.conf
update-desktop-database -q /usr/share/applications
# First start sets up the actual logged-in user. Do not preset either daemon.
