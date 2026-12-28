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
    findutils diffutils gawk grep sed coreutils hostname gzip tar ccache kmod \
    "${kernel_deps[@]}"
dnf -y upgrade zstd libzstd
rpm -q zstd libzstd
printf 'armada-zstd-smoke\n' | zstd -q -c | zstd -q -d -c | grep -qx 'armada-zstd-smoke'
WORK_DIR=/tmp/armada-kernel-build OUT_DIR=/work/out \
    bash scripts/build-kernel.sh
