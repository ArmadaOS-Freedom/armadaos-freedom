#!/usr/bin/env python3
"""Build a Wuji Android-only boot for the matching unlocked .262 B slot."""

import runpy
from pathlib import Path

STOCK_BOOT_SHA256 = "64418eb27128c523e9869ef660bc92d564c12f410cf07478afde5a2183c2ffec"


def main():
    repo = Path(__file__).resolve().parents[3]
    driver = runpy.run_path(
        str(repo / "devices/lenovo-tb322fc/boot/build_android_boot.py")
    )
    return driver["main"](
        description=__doc__,
        default_source_label="TB324ZC_PRC ZUXOS 2.0.10.262 boot_b",
        required_stock_sha256=STOCK_BOOT_SHA256,
        default_repacker=repo / "packages/kshim-tools/vendor/repack_boot_v4.py",
    )


if __name__ == "__main__":
    raise SystemExit(main())
