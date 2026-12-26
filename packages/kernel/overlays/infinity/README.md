# Infinity scheduler overlay

Build from `packages/kernel` with:

```sh
KERNEL_OVERLAYS=infinity ./scripts/build-kernel.sh
```

This optional overlay replaces the normal fair CPU scheduler and includes
Infinity RT and DRM GPU scheduling changes. It enables a 1000 Hz kernel tick.
The default build remains unchanged.

Linux 7.4 builds as `7.4.0-freedom-infinity` instead of `7.4.0`. Keep the
original boot image and matching modules. Use a separate output directory for
each variant: the image builder expects exactly one kernel archive.

## Freedom Control

The builder stages `lib/modules/<kernel-release>/freedom-scheduler` containing
`infinity-v1`. Freedom Control and armada-powerd inspect only the running kernel's
marker to show its default scheduler. Saved EEVDF/Infinity selections follow the
running kernel without rewriting the user's settings.

`CONFIG_SCHED_CLASS_EXT=y` preserves support for COSMOS and LAVD. These replace
normal CPU scheduling; Infinity's RT and GPU changes remain active. Infinity is
not a sched_ext program, and there is no `scx_infinity` executable. Boot the
original kernel to restore the original EEVDF configuration.

## Sources

The original 19 patches came from
[home:h-cheung:tb322fc/kernel-source, revision 10](https://api.opensuse.org/public/source/home:h-cheung:tb322fc/kernel-source?rev=10).
For comparison, see [galpt/infinity-sched-new at 16d5df5](https://github.com/galpt/infinity-sched-new/tree/16d5df5cb0cef0e624914fba7f884a022da8b92c).

Linux 7.4 already provides the cgroup share modes and single CPU run queue
(01–08), idle timestamp guard (11), LLC utilization and dyntick idle
accounting (18–19). The remaining nine patches keep their original numbering
and apply in the order in [7.4/series](7.4/series). Linux 7.2.6 uses the
original twenty patches in the patches directory.

- 09, 10 and 16 provide the interactive defaults and Piece-Of-Cake selector.
  The selector keeps the 7.4 capacity checks and SMT sibling preference.
- 12 and 15 allocate the task's quantum after computing its hierarchical
  weight. The high-resolution tick uses the remaining quantum, not an EEVDF
  deadline. The divisor includes the full 64-bit weight sum on ARM64.
- 13 and 17 implement the RT changes and RR quantum recharge.
- 14 adds the DRM queue policy and detaches the statistics reader before the
  scheduler frees its queues.
- Freedom's 20 fixes cgroup yield queue ownership, debugfs removal locking,
  affinity-mask bounds and zero shifts, and the recent-CPU shortcut on
  asymmetric-capacity systems.

## Checks

`python3 tests/test_infinity_package.py` executes the packaging marker block
with temporary staging directories, checking opt-in selection and the kernel
release guard. It does not build or boot a kernel. Performance and device
stability require separate hardware testing.

`KERNEL_TREE=/path/to/patched/linux python3 tests/test_infinity_review.py`
executes the affected production functions with minimal host shims under
ASan/UBSan, including quantum accounting, high-resolution tick timing and
concurrent debugfs teardown and replacement. Run this
from `packages/kernel` in the build environment; it does not boot a device.
