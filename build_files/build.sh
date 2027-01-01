#!/bin/bash
set -euxo pipefail

cd /ctx/build_files

# Keep RPMs in the /var/cache build mount so local rebuilds fetch only changes.
keepcache=/etc/dnf/libdnf5.conf.d/90-armada-build-keepcache.conf
printf '[main]\nkeepcache=True\n' > "${keepcache}"
trap 'rm -f "${keepcache}"' EXIT

run_step() {
    local step="${1#./}"
    local start="${SECONDS}"

    "$@"
    printf '%s completed in %d seconds\n' "${step}" "$((SECONDS - start))"
}

run_step ./10-base-packages.sh
run_step ./20-install-kernel.sh
run_step ./30-install-steam-session.sh
run_step ./40-vendor-system-files.sh
run_step bash ./41-install-denial-mobile.sh
run_step ./45-install-decky-plugins.sh
run_step ./46-install-bundled-plugins.sh
run_step bash ./42-install-droidloom.sh
run_step ./50-create-user.sh
run_step ./52-configure-os-release.sh
run_step ./55-generate-initramfs.sh
if [[ -d /run/src/pr-kernel-test ]]; then
    export_dir=/run/src/pr-kernel-test
    modules=(/usr/lib/modules/*)
    [[ ${#modules[@]} -eq 1 ]]
    mkdir "$export_dir/pending"
    install -m 0644 "${modules[0]}/initramfs.img" "$export_dir/pending/initramfs.img"
    install -m 0644 "/packages/kernel/armada-kernel-${modules[0]##*/}.tar.zst.sha256" "$export_dir/pending/kernel-package.sha256"
    (cd "${modules[0]}" && sha256sum vmlinuz) > "$export_dir/pending/vmlinuz.sha256"
    (cd "$export_dir/pending" && sha256sum initramfs.img > SHA256SUMS)
    mv "$export_dir/pending" "$export_dir/verified"
fi
run_step bash ./56-install-update-boot.sh
run_step ./60-set-default-target.sh
run_step ./70-cleanup.sh
run_step ./80-finalize-update-state.sh
if [[ "${ARMADA_DENIAL_MOBILE:-1}" == 1 ]]; then
    run_step python3 -B ./verify_denial.py --runtime
fi
run_step python3 ./verify_plasma_runtime.py --check-runtime
