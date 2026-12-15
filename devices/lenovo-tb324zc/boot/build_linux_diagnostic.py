#!/usr/bin/env python3
"""Pack a temporary Wuji Linux diagnostic alongside stock Android .262 B."""

import runpy
from pathlib import Path


def main():
    boot = Path(__file__).resolve().parent
    repo = boot.parents[2]
    android = runpy.run_path(str(boot / "build_android_boot.py"))
    common = runpy.run_path(
        str(repo / "devices/lenovo-tb322fc/boot/build_android_boot.py")
    )
    driver = runpy.run_path(
        str(repo / "system_files/usr/libexec/armada/kshim-build-boot.py")
    )
    profile = driver["RawMaintenanceProfile"](
        source_label="TB324ZC_PRC ZUXOS 2.0.10.262 boot_b",
        stock_sha256=android["STOCK_BOOT_SHA256"],
        compatible=("lenovo,wuji", "qcom,kaanapali"),
        dtb_name="TB324ZC Diagnostic DTB",
        repacker=str(repo / "packages/kshim-tools/vendor/repack_boot_v4.py"),
        probe_cmdline=common["build_probe_field"],
        timeout_ms=30000,
    )
    return driver["main"](raw_profile=profile)


if __name__ == "__main__":
    raise SystemExit(main())
