#!/usr/bin/bash
# Run in the pinned Armada Fedora builder on aarch64.
set -euo pipefail

here=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
source "$here/../toolchain.env"
commit=5c24e58dd2cb38de84c8069dfa22eb910273b901
sha256=3021cf9d7bcf397a87351a015cc3ae24364aa9ebbc352c7e96eafb01ef2bd362
out=$(realpath -m "${1:?usage: build-chromavk.sh <output-dir> [source-archive]}")
archive="$out/Mesa-Chromaos-$commit.tar.gz"
[[ $(uname -m) == aarch64 ]]
mkdir -p "$out"

work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
if [[ $# -gt 1 ]]; then
    cp -- "$2" "$work/source.tar.gz"
else
    curl --fail --silent --show-error --location --retry 3 \
        "https://codeload.github.com/Project-ChromaOS/Mesa-Chromaos/tar.gz/$commit" \
        --output "$work/source.tar.gz"
fi
printf '%s  %s\n' "$sha256" "$work/source.tar.gz" | sha256sum --check --status --strict

dnf -y install --setopt=install_weak_deps=False \
    meson ninja-build python3-mako python3-yaml python3-ply python3-packaging \
    bison flex glslang pkgconf gcc gcc-c++ binutils tar gzip zip \
    libdrm-devel wayland-devel wayland-protocols-devel libxcb-devel libX11-devel \
    libXext-devel libXxf86vm-devel libXrandr-devel libxshmfence-devel \
    zlib-ng-compat-devel libzstd-devel expat-devel systemd-devel

src="$work/src"
build="$work/build"
mkdir "$src"
tar -xf "$work/source.tar.gz" -C "$src" --strip-components=1
meson_options=(--buildtype release --prefix /usr
    -Dvulkan-drivers=freedreno -Dfreedreno-kmds=msm -Dgallium-drivers=
    -Dplatforms=x11,wayland -Dglx=disabled -Degl=disabled -Dgbm=disabled
    -Dopengl=false -Dllvm=disabled -Ddisplay-info=disabled -Dspirv-tools=disabled)
build_id=$(bash "$here/turnip-build-id.sh" aarch64 "$BUILDER_IMAGE $ARMADA_MARCH -O2 ${meson_options[*]}" "$sha256")
CFLAGS="-O2 $ARMADA_MARCH" CXXFLAGS="-O2 $ARMADA_MARCH" \
    meson setup "$build" "$src" "${meson_options[@]}" -Dtu-build-id="$build_id"
ninja -C "$build" src/freedreno/vulkan/libvulkan_chromavk.so

payload="$work/chromavk"
lib="$payload/libvulkan_chromavk.so"
install -D -m 0755 "$build/src/freedreno/vulkan/libvulkan_chromavk.so" "$lib"
strip --strip-unneeded "$lib"
readelf -h "$lib" | grep -E 'Machine:.*AArch64'
objdump -p "$lib" | grep -E 'NEEDED[[:space:]]+libc\.so\.6$'
ldd -r "$lib" | tee "$work/dependencies.txt"
if grep -E 'not found|undefined symbol' "$work/dependencies.txt"; then
    exit 1
fi

printf '{"schemaVersion": 1, "name": "ChromaVK", "libc": "glibc", "mesaVersion": "%s", "mesaCommit": "%s"}\n' \
    "$(tr -d '[:space:]' <"$src/VERSION")" "$commit" >"$payload/meta.json"
cp "$src/LICENSE" "$payload/"
cp -r "$src/licenses" "$payload/"
(cd "$work" && zip -qr chromavk.zip chromavk)
install -m 0644 "$work/chromavk.zip" "$out/chromavk.zip"
install -m 0644 "$work/source.tar.gz" "$archive"
(cd "$out" && sha256sum chromavk.zip >chromavk.zip.sha256)
