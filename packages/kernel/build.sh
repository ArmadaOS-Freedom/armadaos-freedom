#!/usr/bin/bash
# Runs inside the builder container. See ../build-local.sh for the contract.
# ccache at /ccache: a cache mount in the stage, a bind mount locally.
set -euxo pipefail

source ./BASE.env
export KERNEL_VERSION="${VERSION}"
export CCACHE_DIR="${CCACHE_DIR:-/ccache}"
export CCACHE_MAXSIZE=4G
mkdir -p "${CCACHE_DIR}"

rm -rf out
mkdir -p out

kernel_deps=()
if [[ $KERNEL_VERSION == 7.4 ]]; then
    kernel_deps=(rust rust-src bindgen-cli rustfmt)
fi
dnf -y install gcc binutils make bc bison flex openssl-devel \
    elfutils-libelf-devel dwarves zstd xz cpio patch curl perl-interpreter python3 \
    findutils diffutils gawk grep sed coreutils hostname gzip tar ccache kmod dtc \
    "${kernel_deps[@]}"
dnf -y upgrade zstd libzstd
rpm -q zstd libzstd
printf 'armada-zstd-smoke\n' | zstd -q -c | zstd -q -d -c | grep -qx 'armada-zstd-smoke'
# The shared package must include the native TB324ZC DTB and its drivers.
export KERNEL_OVERLAYS='wuji-dvt2 wuji-dvt2-cellular'
export WUJI_AW88480_SOURCE=/tmp/AW882XX_Driver_Qcom_Android_V2.0.13.zip
curl --fail --location --retry 3 --proto '=https' \
    "https://doc.awinic.com/soft/20260922092610408/${WUJI_AW88480_SOURCE##*/}" \
    -o "$WUJI_AW88480_SOURCE"
# extract-source.py pins the Awinic archive; extract_dvt2.py checks each mode.
WORK_DIR=/tmp/armada-kernel-build OUT_DIR=/work/out \
    bash scripts/build-kernel.sh
