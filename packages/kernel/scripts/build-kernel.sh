#!/bin/bash
# Build aarch64 kernel from kernel.org tarball + patches/ + config overrides into
# the tarball layout armada's 20-install-kernel.sh consumes. FAST=1 reuses the
# work dir. Native on aarch64; cross-compiles via aarch64-linux-gnu-gcc on x86_64.

set -euo pipefail

# ---------- Config ----------
REPO_ROOT="$(cd "$(dirname "$0")/.." && pwd)"
KERNEL_VERSION="${KERNEL_VERSION:-$(. "${REPO_ROOT}/BASE.env"; echo "$VERSION")}"
KERNEL_MAJOR="${KERNEL_VERSION%%.*}"
WORK_DIR="${WORK_DIR:-/var/tmp/armada-kernel-build}"
OUT_DIR="${OUT_DIR:-${REPO_ROOT}/out}"
PATCHES_DIR="${REPO_ROOT}/patches"
DTS_DIR="${REPO_ROOT}/dts"
KCONFIG_OVERRIDES="${REPO_ROOT}/config/armada-kernel.config.overrides"
KERNEL_OVERLAYS="${KERNEL_OVERLAYS:-}"
# Match the whitespace accepted by the overlay loop in all feature checks.
KERNEL_OVERLAYS="${KERNEL_OVERLAYS//[[:space:]]/ }"
wuji_74=0
if [[ "${KERNEL_VERSION}" == 7.4 && " ${KERNEL_OVERLAYS} " == *" wuji-dvt2 "* ]]; then
    wuji_74=1
fi

# Use one patch queue and one configuration for all boards in the checkout.
# Linux 7.2.6 ships every board. For a 7.4 development build, a board brings
# its own series, device tree and config fragment.
board_enabled() {
    [[ "${KERNEL_VERSION}" != 7.4 || -s "${PATCHES_DIR}/7.4/$1/series" ]]
}

SERIES_FILES=("${PATCHES_DIR}/series")
BOARD_CONFIGS=()
BOARD_DTBS=()
if [[ "${KERNEL_VERSION}" == 7.4 ]]; then
    SERIES_FILES=("${PATCHES_DIR}/7.4/common/series")
    BOARD_CONFIGS+=("${REPO_ROOT}/config/binder-7.4.config")
else
    BOARD_CONFIGS+=("${REPO_ROOT}/config/binder.config")
fi
all_boards=1
for board in tb322fc tb323fu tb710fu; do
    if ! board_enabled "$board"; then
        all_boards=0
        continue
    fi
    BOARD_CONFIGS+=("${REPO_ROOT}/config/$board.config")
    if [[ "${KERNEL_VERSION}" == 7.4 ]]; then
        SERIES_FILES+=("${PATCHES_DIR}/7.4/$board/series")
    fi
    case "$board" in
        tb322fc) BOARD_DTBS+=(sm8750-lenovo-elden.dts) ;;
        tb323fu) BOARD_DTBS+=(kaanapali-lenovo-baldur.dts kaanapali-lenovo-baldur-display.dts) ;;
        tb710fu) BOARD_DTBS+=(sm8650-lenovo-tb710fu.dts) ;;
    esac
done
if (( all_boards )); then
    DTS_FILES=("${DTS_DIR}"/*.dts)
elif (( ${#BOARD_DTBS[@]} )); then
    DTS_FILES=("${BOARD_DTBS[@]/#/${DTS_DIR}/}")
elif (( wuji_74 )); then
    DTS_FILES=()
else
    echo "ERROR: no device series available for Linux ${KERNEL_VERSION}" >&2
    exit 1
fi

# The package entry point selects the required overlays. Direct callers can
# still patch just the shared tree for source checks.
if [[ " ${KERNEL_OVERLAYS} " == *" wuji-dvt2-cellular "* &&
      " ${KERNEL_OVERLAYS} " != *" wuji-dvt2 "* ]]; then
    echo "ERROR: wuji-dvt2-cellular requires the wuji-dvt2 overlay" >&2
    exit 1
fi
OVERLAY_DIRS=()
WUJI_MODULE_SOURCE=
WUJI_MODULE_BUILD=
for overlay in ${KERNEL_OVERLAYS}; do
    if [ ! -d "${REPO_ROOT}/overlays/${overlay}" ]; then
        echo "ERROR: unknown kernel overlay: ${overlay}" >&2
        exit 1
    fi
    OVERLAY_DIRS+=("${REPO_ROOT}/overlays/${overlay}")
done

if [[ " ${KERNEL_OVERLAYS} " == *" wuji-dvt2 "* ]] &&
   [[ -z "${KERNEL_HOST_CHECKS_ONLY:-}" ]]; then
    WUJI_STOCK_DTB="${WUJI_STOCK_DTB:-${REPO_ROOT}/overlays/wuji-dvt2/rm693a0-dvt2.dtb}"
    : "${WUJI_AW88480_SOURCE:?Set WUJI_AW88480_SOURCE to the Awinic V2.0.13 source ZIP}"
    WUJI_AW88480_SOURCE="$(realpath -e -- "${WUJI_AW88480_SOURCE}")"
    WUJI_STOCK_DTB="$(realpath -e -- "${WUJI_STOCK_DTB}")"
    WUJI_MODULE_SOURCE="${REPO_ROOT}/overlays/wuji-dvt2/modules"
fi

# ---------- Host arch / cross-compile setup ----------
HOST_ARCH=$(uname -m)
JOBS=$(nproc)
MAKE_ARGS=(-j"${JOBS}")
if [[ "${HOST_ARCH}" == "aarch64" ]]; then
    echo "==> Native aarch64 build (${JOBS} jobs)"
elif [ -z "${KERNEL_HOST_CHECKS_ONLY:-}" ]; then
    if ! command -v aarch64-linux-gnu-gcc >/dev/null 2>&1; then
        echo "ERROR: aarch64-linux-gnu-gcc not found. Install the cross toolchain:" >&2
        echo "  sudo pacman -S aarch64-linux-gnu-gcc aarch64-linux-gnu-binutils  # CachyOS/Arch" >&2
        echo "  sudo apt install gcc-aarch64-linux-gnu                            # Debian/Ubuntu" >&2
        exit 1
    fi
    MAKE_ARGS+=(ARCH=arm64 CROSS_COMPILE=aarch64-linux-gnu-)
    echo "==> Cross-compiling from ${HOST_ARCH} to aarch64 (${JOBS} jobs)"
fi

mkdir -p "${WORK_DIR}" "${OUT_DIR}"
SERIES_FILE="${WORK_DIR}/series-${KERNEL_VERSION}"
for series in "${SERIES_FILES[@]}"; do
    if [[ ! -s "$series" ]]; then
        echo "ERROR: missing or empty patch series $series" >&2
        exit 1
    fi
done
cat "${SERIES_FILES[@]}" > "${SERIES_FILE}"
export KBUILD_BUILD_USER="${KBUILD_BUILD_USER:-armada}"
export KBUILD_BUILD_HOST="${KBUILD_BUILD_HOST:-builder}"

if command -v ccache >/dev/null 2>&1; then
    ccache -M 2G >/dev/null 2>&1 || true
    ccache -z >/dev/null 2>&1 || true
    if [[ "${HOST_ARCH}" == "aarch64" ]]; then
        MAKE_ARGS+=(CC="ccache gcc")
    else
        MAKE_ARGS+=(CC="ccache aarch64-linux-gnu-gcc")
    fi
fi

# ---------- 1. Fetch upstream source ----------
if [[ "${KERNEL_VERSION}" == *-rc* ]]; then
    SRC_TARBALL="linux-${KERNEL_VERSION}.tar.gz"
    SRC_URL="${KERNEL_SRC_URL:-https://git.kernel.org/torvalds/t/${SRC_TARBALL}}"
    SRC_URL_FALLBACK="https://github.com/torvalds/linux/archive/refs/tags/v${KERNEL_VERSION}.tar.gz"
else
    SRC_TARBALL="linux-${KERNEL_VERSION}.tar.xz"
    # Some build environments cannot fetch from cdn.kernel.org; gregkh/linux
    # mirrors the stable tags and provides a fallback source.
    SRC_URL="${KERNEL_SRC_URL:-https://cdn.kernel.org/pub/linux/kernel/v${KERNEL_MAJOR}.x/${SRC_TARBALL}}"
    SRC_URL_FALLBACK="https://github.com/gregkh/linux/archive/refs/tags/v${KERNEL_VERSION}.tar.gz"
fi

cd "${WORK_DIR}"
if [ ! -f "${SRC_TARBALL}" ]; then
    echo "==> Downloading ${SRC_URL}"
    curl -fsSL -o "${SRC_TARBALL}" "${SRC_URL}" \
        || { echo "==> primary source failed, trying ${SRC_URL_FALLBACK}"; curl -fsSL -o "${SRC_TARBALL}" "${SRC_URL_FALLBACK}"; }
else
    echo "==> Using cached ${SRC_TARBALL}"
fi

SRC_DIR="${WORK_DIR}/linux-${KERNEL_VERSION}"
# The overlay set a tree was patched for; FAST=1 must not reuse it for another.
OVERLAY_STAMP="${SRC_DIR}.overlays"
OVERLAY_NAMES="$(echo ${KERNEL_OVERLAYS})"
if [[ "${KERNEL_VERSION}" == 7.4 ]]; then
    OVERLAY_NAMES+=" ${BOARD_DTBS[*]}"
fi
if [ -n "${FAST:-}" ] && [ -d "${SRC_DIR}" ]; then
    echo "==> FAST=1: reusing existing ${SRC_DIR} (skipping extract + patches)"
    built_overlays="$(cat "${OVERLAY_STAMP}" 2>/dev/null || true)"
    if [ "${built_overlays}" != "${OVERLAY_NAMES}" ]; then
        echo "ERROR: ${SRC_DIR} was built with KERNEL_OVERLAYS='${built_overlays}'," \
             "not '${OVERLAY_NAMES}'; rebuild without FAST=1" >&2
        exit 1
    fi
else
    rm -rf "${SRC_DIR}"
    echo "==> Extracting ${SRC_TARBALL}"
    tar -xf "${SRC_TARBALL}"
    # github archives name the top dir after the tag, not linux-<version>
    [ -d "${SRC_DIR}" ] || mv "${WORK_DIR}/$(tar -tf "${SRC_TARBALL}" | head -1 | cut -d/ -f1)" "${SRC_DIR}"
    echo "${OVERLAY_NAMES}" > "${OVERLAY_STAMP}"
fi
cd "${SRC_DIR}"
PREFIX_MAP_FLAGS="-ffile-prefix-map=${SRC_DIR}=linux-${KERNEL_VERSION} -fdebug-prefix-map=${SRC_DIR}=linux-${KERNEL_VERSION} -fmacro-prefix-map=${SRC_DIR}=linux-${KERNEL_VERSION} -ffile-prefix-map=${WORK_DIR}=armada-kernel-build -fdebug-prefix-map=${WORK_DIR}=armada-kernel-build -fmacro-prefix-map=${WORK_DIR}=armada-kernel-build"
export KCFLAGS="${KCFLAGS:-} ${PREFIX_MAP_FLAGS}"
export HOSTCFLAGS="${HOSTCFLAGS:-} ${PREFIX_MAP_FLAGS}"
export KAFLAGS="${KAFLAGS:-} ${PREFIX_MAP_FLAGS}"

# ---------- 2. Apply patches ----------
# Apply one patch strictly; updates APPLIED/FAILED. $1 = file, $2 = label.
apply_patch_file() {
    local PATCH="$1" line="$2"

    # GNU patch can return success after consuming only the first hunk of a
    # malformed patch and labelling the rest "trailing garbage". Preflight
    # verbosely and require every hunk header in the payload to be applied.
    patch_log=$(mktemp)
    expected_hunks=$(grep -c '^@@ ' "${PATCH}" || true)
    if ! patch -p1 --batch --forward -F0 --dry-run --verbose \
            < "${PATCH}" > "${patch_log}" 2>&1; then
        cat "${patch_log}"
        rm -f "${patch_log}"
        FAILED=$((FAILED+1))
        echo "  ✗ ${line}  (preflight failed in ${SRC_DIR})"
        return
    fi
    applied_hunks=$(grep -c '^Hunk #[0-9].*succeeded' "${patch_log}" || true)
    if [ "${applied_hunks}" -ne "${expected_hunks}" ]; then
        cat "${patch_log}"
        rm -f "${patch_log}"
        FAILED=$((FAILED+1))
        echo "  ✗ ${line}  (${applied_hunks}/${expected_hunks} hunks parsed)"
        return
    fi
    rm -f "${patch_log}"

    if patch -p1 --batch --forward -F0 --no-backup-if-mismatch --quiet \
            < "${PATCH}"; then
        APPLIED=$((APPLIED+1))
        echo "  ✓ ${line}"
    else
        FAILED=$((FAILED+1))
        echo "  ✗ ${line}  (rejects in ${SRC_DIR})"
    fi
}

# Precount for the .armada-source metadata; FAST=1 skips the apply loop below.
APPLIED=$(sed 's/#.*//' "${SERIES_FILE}" | awk 'NF { count++ } END { print count+0 }')
if [ -z "${FAST:-}" ]; then
    echo "==> Applying patches from ${SERIES_FILES[*]}"
    APPLIED=0
    FAILED=0
    while IFS= read -r line; do
        line="${line%%#*}"
        line="${line## }"
        line="${line%% *}"
        [ -z "${line}" ] && continue
        PATCH="${PATCHES_DIR}/${line}"
        if [ ! -f "${PATCH}" ]; then
            echo "ERROR: missing kernel patch ${line}" >&2
            exit 1
        fi
        apply_patch_file "${PATCH}" "${line}"
    done < "${SERIES_FILE}"
    # A versioned series can reuse unchanged patches from the original overlay.
    for ovdir in "${OVERLAY_DIRS[@]}"; do
        echo "==> Applying overlay $(basename "${ovdir}")"
        if [[ -f "${ovdir}/${KERNEL_VERSION}/series" ]]; then
            queues=("${ovdir}/${KERNEL_VERSION}/series")
            # Baldur already supplies the Kaanapali fixes on a combined build.
            if [[ ${ovdir##*/} == wuji-dvt2 ]] && ! board_enabled tb323fu; then
                queues=("${ovdir}/7.4/sm8850.series" "${queues[@]}")
            fi
            for queue in "${queues[@]}"; do
                while IFS= read -r line; do
                    line="${line%%#*}"
                    [[ -n "$line" ]] || continue
                    apply_patch_file "${ovdir}/${line}" "overlays/$(basename "${ovdir}")/${line}"
                done < "$queue"
            done
        else
            for PATCH in "${ovdir}"/patches/*.patch; do
                [ -e "${PATCH}" ] || continue
                apply_patch_file "${PATCH}" "overlays/$(basename "${ovdir}")/patches/$(basename "${PATCH}")"
            done
        fi
    done
    echo "==> Patches: ${APPLIED} applied, ${FAILED} failed"
    if [ "${FAILED}" -gt 0 ]; then
        echo "ERROR: some patches failed. Look for *.rej files in ${SRC_DIR} and either:"
        echo "  - refresh the patch against ${KERNEL_VERSION}"
        echo "  - drop it from patches/series (comment out)"
        echo "  - try an older KERNEL_VERSION that matches the patch base"
        exit 1
    fi
fi

# ---------- 3. Vendor DTS files (kernel only builds DTBs listed in its Makefile) ----------
echo "==> Copying DTS files into arch/arm64/boot/dts/qcom/"
DTS_TARGET="${SRC_DIR}/arch/arm64/boot/dts/qcom"
mkdir -p "${DTS_TARGET}"
cp -v "${DTS_DIR}"/*.dts "${DTS_DIR}"/*.dtsi "${DTS_TARGET}/" 2>&1 | sed 's/^/  /'

# Apply armada's DTS edits (dts/*.dts(i) are vendored verbatim; the deltas are
# dts/*.patch). Board DTS aren't in the tree at patch time, so they patch here,
# after the copy above.
echo "==> Applying DTS edit patches"
dts_patches=("${DTS_DIR}"/*.patch "${DTS_DIR}/${KERNEL_VERSION}"/*.patch)
if (( wuji_74 && ! ${#BOARD_DTBS[@]} )); then
    dts_patches=("${DTS_DIR}/0100-sm8850-output-lut.patch")
fi
for p in "${dts_patches[@]}"; do
    # A version-specific edit replaces the original with the same name.
    if [[ "${p%/*}" == "${DTS_DIR}" && -f "${DTS_DIR}/${KERNEL_VERSION}/${p##*/}" ]]; then
        continue
    fi
    [ -e "${p}" ] || continue
    # kaanapali.dtsi stays patched across FAST builds. Board files are recopied.
    if [[ -n "${FAST:-}" && ${p##*/} == 0100-sm8850-output-lut.patch ]] &&
       patch -p1 -d "${SRC_DIR}" -F0 --dry-run -f -R -s < "${p}" >/dev/null 2>&1; then
        continue
    fi
    if patch -p1 -d "${SRC_DIR}" -F0 --no-backup-if-mismatch -s < "${p}"; then
        echo "  ✓ $(basename "${p}")"
    else
        echo "  ✗ $(basename "${p}") failed (see *.rej in ${DTS_TARGET})"; exit 1
    fi
done

# Append missing DTB entries to the qcom Makefile so they get built. The
# marker is only a comment: FAST=1 re-runs after a board is added must still
# register the new .dtb, while already-registered boards stay untouched.
QCOM_MAKEFILE="${DTS_TARGET}/Makefile"
echo "==> Adding DTB entries to qcom Makefile"
if ! grep -qxF "# armada-kernel DTBs" "${QCOM_MAKEFILE}" 2>/dev/null; then
    {
        echo ""
        echo "# armada-kernel DTBs"
    } >> "${QCOM_MAKEFILE}"
fi
added_dtbs=0
for dts in "${DTS_FILES[@]}"; do
    base=$(basename "${dts}" .dts)
    entry="dtb-\$(CONFIG_ARCH_QCOM) += ${base}.dtb"
    if grep -qxF "${entry}" "${QCOM_MAKEFILE}"; then
        continue
    fi
    echo "${entry}" >> "${QCOM_MAKEFILE}"
    added_dtbs=$((added_dtbs+1))
done
echo "  added ${added_dtbs} DTB entries"

# Overlay DTS: board sources and .dtso overlays are copied in; dts/*.mk lines
# (plain dtb-y entries and composite <name>-dtbs := base.dtb x.dtbo lines,
# merged by fdtoverlay) are appended to the qcom Makefile once.
for ovdir in "${OVERLAY_DIRS[@]}"; do
    [ -d "${ovdir}/dts" ] || continue
    echo "==> Adding overlay DTS from $(basename "${ovdir}")"
    for f in "${ovdir}"/dts/*.dts "${ovdir}"/dts/*.dtsi "${ovdir}"/dts/*.dtso; do
        [ -e "${f}" ] || continue
        cp -v "${f}" "${DTS_TARGET}/" 2>&1 | sed 's/^/  /'
    done
    for mk in "${ovdir}"/dts/*.mk; do
        [ -e "${mk}" ] || continue
        while IFS= read -r mkline; do
            [ -n "${mkline}" ] || continue
            grep -qxF "${mkline}" "${QCOM_MAKEFILE}" || echo "${mkline}" >> "${QCOM_MAKEFILE}"
        done < "${mk}"
    done
done

# ---------- 3b. Host source checks ----------
if [[ " ${KERNEL_OVERLAYS} " == *" wuji-dvt2-cellular "* ]]; then
    wuji_board="${DTS_TARGET}/kaanapali-lenovo-wuji-storage-dvt2.dts"
    if ! grep -qxF '#include "wuji-dvt2-usb.dtsi"' "${wuji_board}"; then
        echo "ERROR: missing base Wuji DVT2 include in ${wuji_board}" >&2
        exit 1
    fi
    sed -i '/^#include "wuji-dvt2-usb.dtsi"$/a#include "wuji-dvt2-cellular.dtsi"' "${wuji_board}"
fi

# These run against the actual patched tree, not repository prose. They are
# part of every real build so a source regression fails before the compile.
# KERNEL_HOST_CHECKS_ONLY=1 stops here, which lets CI verify the tree without
# building a whole kernel.
KERNEL_CHECK_WORK="${WORK_DIR}/kernel-host-checks"
if [ -z "${WORK_DIR}" ] || [ "${WORK_DIR}" = "/" ]; then
    echo "ERROR: refusing to clear ${KERNEL_CHECK_WORK}: unsafe WORK_DIR" >&2
    exit 1
fi
rm -rf "${KERNEL_CHECK_WORK}"
mkdir -p "${KERNEL_CHECK_WORK}"
echo "==> Running kernel host source checks"
python3 "${REPO_ROOT}/tests/test_dpu_rotation.py" "${SRC_DIR}" \
    --work "${KERNEL_CHECK_WORK}/dpu-rotation"
python3 "${REPO_ROOT}/tests/test_dpu_sspp_format.py" "${SRC_DIR}" \
    --work "${KERNEL_CHECK_WORK}/dpu-sspp-format"
if [[ "${KERNEL_VERSION}" == 7.4 ]]; then
    KERNEL_TREE="${SRC_DIR}" python3 "${REPO_ROOT}/tests/test_dpu_dsc_width.py"
fi
python3 "${REPO_ROOT}/tests/test_dpu_core_perf.py" \
    --core-source "${SRC_DIR}/drivers/gpu/drm/msm/disp/dpu1/dpu_core_perf.c" \
    --plane-source "${SRC_DIR}/drivers/gpu/drm/msm/disp/dpu1/dpu_plane.c" \
    --msm-atomic-source "${SRC_DIR}/drivers/gpu/drm/msm/msm_atomic.c" \
    --work "${KERNEL_CHECK_WORK}/dpu-core-perf"
if board_enabled tb322fc; then
    python3 "${REPO_ROOT}/tests/test_y700_camera_pm.py" "${SRC_DIR}" \
        --work "${KERNEL_CHECK_WORK}/y700-camera-pm"
    python3 "${REPO_ROOT}/tests/test_elden_peripherals.py" "${SRC_DIR}"
    python3 "${REPO_ROOT}/tests/test_soccp_handshake.py" "${SRC_DIR}"
fi
python3 "${REPO_ROOT}/tests/test_q6apm_lifecycle.py" "${SRC_DIR}" \
    --work "${KERNEL_CHECK_WORK}/q6apm-lifecycle"
KERNEL_TREE="${SRC_DIR}" python3 "${REPO_ROOT}/tests/test_msm_telemetry_pm.py"
python3 "${REPO_ROOT}/tests/test_aw882xx_probe.py"
python3 "${REPO_ROOT}/tests/test_aw882xx_list.py"
KERNEL_TREE="${SRC_DIR}" python3 "${REPO_ROOT}/tests/test_baldur_clx.py"
if board_enabled tb323fu || (( wuji_74 )); then
    KERNEL_TREE="${SRC_DIR}" python3 "${REPO_ROOT}/tests/test_sm8850_lutdma.py"
fi
python3 "${REPO_ROOT}/tests/test_aw882xx_gpio.py"
python3 "${REPO_ROOT}/tests/test_infinity_package.py"

# The review checks read Infinity functions, so they only apply when the
# infinity overlay is part of this tree.
infinity_source=0
for ovdir in "${OVERLAY_DIRS[@]}"; do
    if [ "$(basename "${ovdir}")" = "infinity" ]; then
        infinity_source=1
    fi
done
if [ "${infinity_source}" -eq 1 ]; then
    KERNEL_TREE="${SRC_DIR}" python3 "${REPO_ROOT}/tests/test_infinity_review.py"
else
    echo "  infinity review not applicable: infinity overlay not applied"
fi

if [ -n "${KERNEL_HOST_CHECKS_ONLY:-}" ]; then
    echo "==> KERNEL_HOST_CHECKS_ONLY=1: source checks passed; stopping before config/compile"
    exit 0
fi

# ---------- 4. Generate config ----------
# defconfig + fragment via merge_config.sh. Explicit =y requests are checked
# after Kconfig resolution so a dependency cannot silently demote them to =m.
if [ -z "${FAST:-}" ]; then
    echo "==> Generating .config from defconfig"
    make "${MAKE_ARGS[@]}" defconfig >/dev/null
else
    echo "==> FAST=1: reusing existing .config (fragment re-merged below)"
fi

if [ -f "${KCONFIG_OVERRIDES}" ]; then
    echo "==> Merging config fragment $(basename "${KCONFIG_OVERRIDES}")"
    # merge_config.sh's internal `make` reads ARCH/CROSS_COMPILE from the env
    export ARCH="${ARCH:-arm64}"
    [ "${HOST_ARCH}" = "aarch64" ] || export CROSS_COMPILE="${CROSS_COMPILE:-aarch64-linux-gnu-}"
    frag=$(mktemp); merge_log=$(mktemp)
    # kconfig's conf can't parse trailing inline comments; strip them off assignments
    # overlay fragments (overlays/<name>/config/*.config) follow and win
    overlay_frags=()
    for ovdir in "${OVERLAY_DIRS[@]}"; do
        for f in "${ovdir}"/config/*.config "${ovdir}/${KERNEL_VERSION}"/*.config; do
            [ -e "${f}" ] && overlay_frags+=("${f}")
        done
    done
    [ "${#overlay_frags[@]}" -eq 0 ] || echo "==> Overlay config fragments: ${overlay_frags[*]##*/}"
    cat "${KCONFIG_OVERRIDES}" "${BOARD_CONFIGS[@]}" "${overlay_frags[@]}" \
        | sed -E '/^[[:space:]]*CONFIG_[A-Z0-9_]+=/ s/[[:space:]]*#.*$//' > "${frag}"
    bash scripts/kconfig/merge_config.sh .config "${frag}" 2>&1 | tee "${merge_log}"
    config_error=0
    # Later fragments win: check only each symbol's last request.
    while IFS= read -r requested; do
        case "${requested}" in
            CONFIG_*=y)
                symbol="${requested%%=*}"
                if ! grep -qx "${symbol}=y" .config; then
                    actual=$(grep -E "^${symbol}=" .config || true)
                    echo "ERROR: ${requested} did not survive Kconfig dependencies; actual: ${actual:-not set}"
                    config_error=1
                fi
                ;;
        esac
    done < <(awk '
        /^[[:space:]]*CONFIG_[A-Z0-9_]+=/ {
            line = $0; sub(/^[[:space:]]*/, "", line)
            sym = line; sub(/=.*/, "", sym)
        }
        /^[[:space:]]*# CONFIG_[A-Z0-9_]+ is not set/ { sym = $2; line = sym "=n" }
        sym != "" {
            if (!(sym in last)) order[++n] = sym
            last[sym] = line; sym = ""
        }
        END { for (i = 1; i <= n; i++) print last[order[i]] }' "${frag}")
    if [ "${config_error}" -ne 0 ] || grep -q "not in final .config" "${merge_log}"; then
        rm -f "${frag}" "${merge_log}"
        echo "ERROR: a requested CONFIG didn't survive Kconfig deps (see above); check the depends-on chain."
        exit 1
    fi
    rm -f "${frag}" "${merge_log}"
fi

# Finalize shared and overlay Kconfig fragments before reading kernelrelease.
make "${MAKE_ARGS[@]}" -s syncconfig >/dev/null
KVER=$(make "${MAKE_ARGS[@]}" -s kernelrelease)
echo "==> Kernel version: ${KVER}"
echo "==> Compiler: $(sed -n 's/^CONFIG_CC_VERSION_TEXT="\(.*\)"$/\1/p' .config)"

# Infinity overlay requires its LOCALVERSION in kernelrelease; refuse silently
# mis-versioned artifacts before they get staged or packaged.
# Iterate the overlay tokens so whitespace (tabs, multiple spaces) normalizes
# to a token set and ``infinity`` matches exactly once; ``infinity-extra``
# does NOT match ``infinity``.
for ov in ${KERNEL_OVERLAYS:-}; do
  if [ "${ov}" = "infinity" ]; then
    case "${KVER}" in
      *-freedom-infinity) ;;
      *)
        echo "ERROR: infinity overlay requested but kernelrelease '${KVER}' does not end with -freedom-infinity;" >&2
        echo "       check overlays/infinity/config/infinity.config is present and survived merge_config." >&2
        exit 1
        ;;
    esac
    break
  fi
done

# ---------- 5. Build ----------
dtb_target=dtbs
if (( wuji_74 && ! ${#BOARD_DTBS[@]} )); then
    dtb_target=qcom/kaanapali-lenovo-wuji-storage-dvt2.dtb
fi
echo "==> Building Image + ${dtb_target} + modules"
make "${MAKE_ARGS[@]}" Image "${dtb_target}" modules

if board_enabled tb323fu; then
    # Out-of-tree Gen5 speaker module. The symbol is a make variable only: the
    # driver's Kconfig is never merged into the kernel tree. Build from a fresh
    # per-run copy under WORK_DIR so the vendored tree on the NAS stays clean.
    AW_OOT_SRC="${REPO_ROOT}/out-of-tree/aw882xx"
    AW_OOT_BUILD="${WORK_DIR}/aw882xx-build"
    if [ ! -d "${AW_OOT_SRC}" ]; then
        echo "ERROR: out-of-tree aw882xx source missing: ${AW_OOT_SRC}" >&2
        exit 1
    fi
    if [ -z "${WORK_DIR}" ] || [ "${WORK_DIR}" = "/" ]; then
        echo "ERROR: refusing to clear ${AW_OOT_BUILD}: unsafe WORK_DIR" >&2
        exit 1
    fi
    rm -rf "${AW_OOT_BUILD}"
    mkdir -p "${AW_OOT_BUILD}"
    cp -a "${AW_OOT_SRC}/." "${AW_OOT_BUILD}/"
    echo "==> Building out-of-tree aw882xx module"
    make "${MAKE_ARGS[@]}" M="${AW_OOT_BUILD}" CONFIG_SND_SOC_AW882XX=m modules
fi

# SensorProxy-to-IIO bridge for Steam's adaptive-brightness interface.
ALS_OOT_SRC="${REPO_ROOT}/out-of-tree/als-bridge"
ALS_OOT_BUILD="${WORK_DIR}/als-bridge-build"
if [ ! -d "${ALS_OOT_SRC}" ]; then
    echo "ERROR: out-of-tree als-bridge source missing: ${ALS_OOT_SRC}" >&2
    exit 1
fi
rm -rf "${ALS_OOT_BUILD}"
mkdir -p "${ALS_OOT_BUILD}"
cp -a "${ALS_OOT_SRC}/." "${ALS_OOT_BUILD}/"
echo "==> Building out-of-tree als-bridge module"
make "${MAKE_ARGS[@]}" M="${ALS_OOT_BUILD}" modules

if [[ -n "${WUJI_MODULE_SOURCE:-}" ]]; then
    WUJI_MODULE_BUILD="$(mktemp -d "${WORK_DIR}/wuji-dvt2-modules.XXXXXXXX")"
    trap 'rm -rf -- "${WUJI_MODULE_BUILD}"' EXIT
    cp -a "${WUJI_MODULE_SOURCE}/." "${WUJI_MODULE_BUILD}/"
    python3 -B "${WUJI_MODULE_BUILD}/extract_dvt2.py" "${WUJI_STOCK_DTB}" \
        "${WUJI_MODULE_BUILD}/wuji-dvt2.h"
    WUJI_AMP_BUILD="${WUJI_MODULE_BUILD}/aw88480"
    python3 -B "${WUJI_AMP_BUILD}/extract-source.py" "${WUJI_AW88480_SOURCE}" "${WUJI_AMP_BUILD}"
    patch --batch --forward --fuzz=0 -p1 -d "${WUJI_AMP_BUILD}" -i "${WUJI_AMP_BUILD}/linux-wuji.patch"
    echo "==> Building Wuji DVT2 panel, touchscreen and amplifier modules"
    make "${MAKE_ARGS[@]}" M="${WUJI_MODULE_BUILD}" modules
fi

command -v ccache >/dev/null 2>&1 && ccache -s || true
size vmlinux 2>/dev/null || true

# ---------- 6. Stage outputs ----------
STAGE="${WORK_DIR}/staging-${KVER}"
rm -rf "${STAGE}"
mkdir -p "${STAGE}/lib/modules/${KVER}/dtb/qcom"

echo "==> Staging vmlinuz + modules + DTBs"
cp arch/arm64/boot/Image "${STAGE}/lib/modules/${KVER}/vmlinuz"
make "${MAKE_ARGS[@]}" INSTALL_MOD_PATH="${STAGE}" INSTALL_MOD_STRIP=1 modules_install >/dev/null

if board_enabled tb323fu; then
    echo "==> Staging out-of-tree aw882xx module to extra/aw882xx"
    make "${MAKE_ARGS[@]}" M="${AW_OOT_BUILD}" CONFIG_SND_SOC_AW882XX=m \
        INSTALL_MOD_PATH="${STAGE}" INSTALL_MOD_DIR="extra/aw882xx" \
        INSTALL_MOD_STRIP=1 modules_install
    installed_ko=$(find "${STAGE}/lib/modules/${KVER}/extra/aw882xx" -maxdepth 1 \
        -name 'snd-soc-aw882xx.ko*' -print -quit || true)
    if [ -z "${installed_ko}" ]; then
        echo "ERROR: snd-soc-aw882xx module was not installed into ${STAGE}" >&2
        exit 1
    fi
fi

echo "==> Staging out-of-tree als-bridge module to extra/als-bridge"
make "${MAKE_ARGS[@]}" M="${ALS_OOT_BUILD}" \
    INSTALL_MOD_PATH="${STAGE}" INSTALL_MOD_DIR="extra/als-bridge" \
    INSTALL_MOD_STRIP=1 modules_install
installed_als=$(find "${STAGE}/lib/modules/${KVER}/extra/als-bridge" -maxdepth 1 \
    -name 'als-bridge.ko*' -print -quit || true)
if [ -z "${installed_als}" ]; then
    echo "ERROR: als-bridge module was not installed into ${STAGE}" >&2
    exit 1
fi

rm -f "${STAGE}/lib/modules/${KVER}/build" "${STAGE}/lib/modules/${KVER}/source"

if [[ -n "${WUJI_MODULE_BUILD:-}" ]]; then
    make "${MAKE_ARGS[@]}" M="${WUJI_MODULE_BUILD}" \
        INSTALL_MOD_PATH="${STAGE}" INSTALL_MOD_DIR=extra/wuji INSTALL_MOD_STRIP=1 modules_install
fi

# Regenerate the stage index after the out-of-tree installs. A missing depmod
# is a hard failure, not a silent skip.
if ! command -v depmod >/dev/null 2>&1; then
    echo "ERROR: depmod not found; cannot index ${STAGE}" >&2
    exit 1
fi
depmod -b "${STAGE}" "${KVER}"

for dts in "${DTS_FILES[@]}"; do
    base=$(basename "${dts}" .dts)
    dtb_src="arch/arm64/boot/dts/qcom/${base}.dtb"
    if [ -f "${dtb_src}" ]; then
        cp "${dtb_src}" "${STAGE}/lib/modules/${KVER}/dtb/qcom/"
    else
        echo "ERROR: built DTB missing: ${dtb_src}" >&2
        exit 1
    fi
done
# Overlay DTBs: every "dtb-... += <name>.dtb" target of the overlay .mk files
for ovdir in "${OVERLAY_DIRS[@]}"; do
    for dtb in $(cat "${ovdir}"/dts/*.mk 2>/dev/null | sed -n 's/^dtb-.*+=[[:space:]]*\([^[:space:]]*\.dtb\)[[:space:]]*$/\1/p'); do
        if [ -f "arch/arm64/boot/dts/qcom/${dtb}" ]; then
            cp "arch/arm64/boot/dts/qcom/${dtb}" "${STAGE}/lib/modules/${KVER}/dtb/qcom/"
        else
            echo "ERROR: built overlay DTB missing: ${dtb}" >&2
            exit 1
        fi
    done
done

built_dtbs=("${STAGE}/lib/modules/${KVER}/dtb/qcom/"*.dtb)
cat > "${STAGE}/lib/modules/${KVER}/.armada-source" <<EOF
Source: linux-${KERNEL_VERSION} (kernel.org stable)
Built: armada-builder on ${HOST_ARCH}
Patches applied: ${APPLIED:-?}
DTBs included: ${#built_dtbs[@]}
Repackaged for: armada
EOF
[ -z "${KERNEL_OVERLAYS}" ] || echo "Overlays: ${KERNEL_OVERLAYS}" >> "${STAGE}/lib/modules/${KVER}/.armada-source"

# >>> freedom-scheduler-capability >>>
# Emit a versioned capability marker under lib/modules/${KVER}/freedom-scheduler
# only when the infinity overlay is active. Ordinary and other-overlay builds
# must not receive this marker. No binary or fake module is created; the file
# is a plain text capability contract read by userspace.
# The overlay list is iterated as words so tabs/multiple spaces normalize to
# the same token set; only the exact token ``infinity`` triggers staging.
infinity_active=0
for ov in ${KERNEL_OVERLAYS:-}; do
  if [ "${ov}" = "infinity" ]; then
    infinity_active=1
    break
  fi
done
if [ "${infinity_active}" -eq 1 ]; then
  case "${KVER:-}" in
    *-freedom-infinity) ;;
    *)
      echo "ERROR: refusing to stage infinity marker: kernelrelease '${KVER:-}' lacks -freedom-infinity" >&2
      exit 1
      ;;
  esac
  marker_dir="${STAGE}/lib/modules/${KVER}"
  mkdir -p "${marker_dir}"
  printf 'infinity-v1\n' > "${marker_dir}/freedom-scheduler"
  echo "==> Staged freedom-scheduler capability: infinity-v1"
fi
# <<< freedom-scheduler-capability <<<

# ---------- 7. Package ----------
OUT_NAME="armada-kernel-${KVER}.tar.zst"
OUT_PATH="${OUT_DIR}/${OUT_NAME}"
echo "==> Compressing → ${OUT_PATH}"
cd "${STAGE}"
tar --owner=0 --group=0 -cf - lib | zstd -f -10 -T0 -o "${OUT_PATH}"
cd "${REPO_ROOT}"
(
    cd "${OUT_DIR}"
    sha256sum "${OUT_NAME}" > "${OUT_NAME}.sha256"
)

echo ""
echo "==> Done."
ls -lh "${OUT_PATH}" "${OUT_PATH}.sha256"
cat "${OUT_PATH}.sha256"
