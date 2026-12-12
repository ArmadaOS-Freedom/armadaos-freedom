# Patches

Patches applied on top of BASE.env. Each entry's `source` is an upstream URL pinned
to a commit, or `armada` if it's original; a URL source with no `notes` is verbatim.
`notes` mean the file was modified.

- `patches/0001-disable-turnip-sparse-sync.patch`
  source: https://github.com/batocera-linux/batocera.linux/blob/bca5c05d90b606ad859ba2e4e82ab0a515ccb956/board/batocera/patches/mesa3d/001-fix-freedreno-vulkan.patch
  notes: temporary diagnostic workaround for A740 GPU translation-fault storms;
  disables the graphics/sparse-queue cross-sync introduced by Mesa commit
  `0cc0e786e096dca8cfd88d7088ab7e1a0147d045`
- `patches/0003-ir3-disable-bindless-ubo-const-lowering.patch`
  source: https://github.com/ROCKNIX/distribution/blob/0adbe00f1745512609b289ef9435df897c28b780/projects/ROCKNIX/packages/graphics/mesa/patches/SM8550/0001-freedreno-ir3-vulkan-disable-bindless-ubo-const-lowering.patch
  notes: offsets updated for Mesa 26.2.0
- `patches/0015-ir3-array-to-ssa-resolve-trivial-phi-chains.patch`
  source: https://github.com/armada-os/armada/blob/a0659ce363d2360e4cc7a46cd799ea171df087ee/packages/mesa/patches/0015-ir3-array-to-ssa-resolve-trivial-phi-chains.patch
- `patches/0016-freedreno-a8xx-wait-for-zpass-sample-counts.patch`
  source: armada
  affects: A8xx (freedreno GL only)
- `patches/0017-freedreno-a8xx-rb-done-ts-after-each-draw.patch`
  source: armada
  affects: A8xx (freedreno GL only)
- `patches/0018-dri3-gamescope-limiter-swap-interval-override.patch`
  source: https://steamdeck-packages.steamos.cloud/archlinux-mirror/sources/jupiter-main/mesa-26.1.2.221562.radeonsi_26.1.2-5.src.tar.gz (steamos-mesa commit `18b3910ac08ebf58e7f43ff1bcf864bee4a077ab`)
  affects: OpenGL over X11 (GLX/EGL DRI3), all GPUs
  notes: line offsets refreshed for 26.3.0. While gamescope's frame limiter is on
  (`GAMESCOPE_LIMITER_FILE` reads 1), GL windows swap with interval 1, so the
  limiter can pace games that turned vsync off.
- `patches/0019-tu-ir3-assume-speculatable-loads.patch`
  source: armada
  affects: all GPUs (Turnip only)
  notes: undoes the performance cost of https://gitlab.freedesktop.org/mesa/mesa/-/merge_requests/42159
  without reverting it; `TU_DEBUG=strictspec` restores upstream behavior
- `patches/0020-tu-a8xx-reset-lrz-cntl-after-lrz-flush.patch`
  source: https://github.com/Droid-Deck/Drivers/blob/b3b8cd7880b7bfa7ac79b8e2a92bca6999088491/patches/lrz/0001-tu-a8xx-lrz-reset-cntl-after-flush.patch
  affects: A8xx
  notes: header and description added
- `patches/0021-tu-enable-ssbo-emulation-for-memories-in-orbit-and-uncharted-4.patch`
  source: https://gitlab.freedesktop.org/mesa/mesa/-/commit/a58e5881f5c5320da2f6efe32f2e139c1fa41e88.patch
  affects: A7xx (Turnip, MIO: Memories in Orbit and Uncharted 4 only)
  notes: upstream email trailers trimmed
- `patches/0022-driconf-allow-ranges-to-match-a-single-value.patch`
  source: https://gitlab.freedesktop.org/mesa/mesa/-/commit/9bcbe5975033a663e05a019f4b827e683b884b42.patch
  affects: all GPUs (driconf version ranges)
  notes: upstream email trailers trimmed
- `patches/0023-driconf-support-application-versions-attribute-on-engine.patch`
  source: https://gitlab.freedesktop.org/mesa/mesa/-/commit/d964945505d692d98b9508590cc2c04c6066829a.patch
  affects: all GPUs (driconf engine rules); 0024 needs it
  notes: upstream email trailers trimmed
- `patches/0024-tu-apply-tu-enable-ssbo-emulation-workaround-to-all-ue5-games.patch`
  source: https://gitlab.freedesktop.org/mesa/mesa/-/commit/a799b0baca93870e722b12391a0c273d77023bf3.patch
  affects: A7xx (Turnip, D3D12 games vkd3d-proton reports as Unreal Engine 5 or Unreal Engine of unknown version)
- `patches/0025-tu-make-all-descriptor-sets-available-to-vkd3d-proton.patch`
  source: https://gitlab.freedesktop.org/mesa/mesa/-/commit/39ab13b6159fea9831c1b7521f3ac72c3ce4e5e0.patch
  affects: all GPUs (Turnip, D3D12 games through vkd3d-proton)
  notes: upstream email trailers trimmed
- `patches/0026-tu-skip-flush-invalidate-of-host-coherent-memory.patch`
  source: armada
  affects: all GPUs (Turnip; games that flush or invalidate HOST_COHERENT memory, e.g. DOOM (2016))
  notes: upstream email trailers trimmed

## Variants

Each `variants/<id>/` is an extra Turnip-only build. `VARIANT.env` sets its Mesa
source (`SOURCE_URL` + `SOURCE_SHA256`, default BASE.env's) and which patches
above apply (`BASE_PATCHES`, default all), or takes both from another variant
(`BASED_ON`). Its own `patches/` go on top. `devel` tracks Mesa main.

### winnative

- `variants/winnative/patches/0001-tu-emulate-mesh-shaders.patch`
  source: https://github.com/WinNative-Emu/Drivers/blob/c71f600a2977a141f21a922c9ed2e14fb09b13d3/linux/patches/0001-tu-Emulate-VK_EXT_mesh_shader-with-compute.patch
  notes: modified; rebased onto the devel pin, where the shader cache hunks use the shared serializer and the render pass merge hunk follows its new signature
- `variants/winnative/patches/0002-ir3-support-half-wave-subgroups.patch`
  source: https://github.com/WinNative-Emu/Drivers/blob/c71f600a2977a141f21a922c9ed2e14fb09b13d3/linux/patches/0002-tu-ir3-Support-a-required-subgroup-size-of-half-a-wa.patch
  notes: offsets updated for the devel pin
- `variants/winnative/patches/0003-ir3-sanitize-a8xx-cube-map-directions.patch`
  source: https://github.com/WinNative-Emu/Drivers/blob/c71f600a2977a141f21a922c9ed2e14fb09b13d3/linux/patches/0003-ir3-Sanitize-cube-map-directions-on-A8XX.patch
  notes: offsets updated for the devel pin
- `variants/winnative/patches/0004-tu-invalidate-a8xx-bindless-descriptors.patch`
  source: https://github.com/WinNative-Emu/Drivers/blob/c71f600a2977a141f21a922c9ed2e14fb09b13d3/linux/patches/0004-tu-Invalidate-bindless-descriptors-through-the-A8XX-.patch
  notes: offsets updated for the devel pin
- `variants/winnative/patches/0005-freedreno-enable-a740-ubwc-hint.patch`
  source: https://github.com/WinNative-Emu/Drivers/blob/c71f600a2977a141f21a922c9ed2e14fb09b13d3/patches/apply_a7xx_gen2_ubwc_hint.py
  notes: modified; converted the GPU-property script to a patch
- `variants/winnative/patches/0006-tu-autotune-lower-gmem-bandwidth-multiplier.patch`
  source: https://github.com/WinNative-Emu/Drivers/blob/c71f600a2977a141f21a922c9ed2e14fb09b13d3/patches/apply_balance_variant.py
  notes: modified; converted the tuning script to a patch

## Game profiles

- `patches/0028-tu-expose-softfloat64.patch`
  source: https://github.com/armada-os/armada/blob/859c552cf84de9fd8fa49dace8acdf2fc5799dcd/packages/mesa/patches/0028-tu-expose-softfloat64.patch
  affects: stable Turnip, DIRT5.exe
