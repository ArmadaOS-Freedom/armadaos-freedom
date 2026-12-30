# Kernel overlays

The package entry point (`../build.sh`) selects `wuji-dvt2` and
`wuji-dvt2-cellular` for the shared kernel. The low-level script below has
no implicit overlays; pass the desired list when building it directly.

```sh
KERNEL_OVERLAYS="<name> [<name>...]" bash scripts/build-kernel.sh
```

For each named overlay, `scripts/build-kernel.sh` adds, after the shared
`patches/series`, `dts/` and config fragment:

| Path | Use |
|---|---|
| `<name>/patches/*.patch` | applied in name order with the same strict `-F0` checks as `patches/series` |
| `<name>/dts/*.dts`, `*.dtsi`, `*.dtso` | copied into `arch/arm64/boot/dts/qcom/` |
| `<name>/dts/*.mk` | Kbuild lines appended once to the qcom Makefile: `dtb-$(CONFIG_ARCH_QCOM) += x.dtb` and composite `x-dtbs := base.dtb y.dtbo`, which Kbuild merges with fdtoverlay; every `dtb-… += x.dtb` target is staged under `dtb/qcom/` |
| `<name>/config/*.config` | merged after `config/armada-kernel.config.overrides`, in name order; a later fragment overrides an earlier one, and only each symbol's last request is checked for surviving `=y` |

Board overlays included in the shared package inherit the base kernel release
and module directory. Only separate kernel variants such as Infinity set
their own `CONFIG_LOCALVERSION`.

`FAST=1` reuses a source tree only when it was patched for the same overlay
list (recorded in `linux-<version>.overlays` next to the tree); otherwise the
build stops and asks for a full rebuild.
