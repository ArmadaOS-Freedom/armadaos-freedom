#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Stage Awinic's AW882XX V2.0.13 Linux driver source for TB324ZC."""
import hashlib
import sys
from pathlib import Path
from zipfile import ZipFile

SOURCE_SHA256 = "01dd380bfa0b857b095fecbb24ce1ac18b4a224e3ce1ca1e5ba2554d18ed1033"
SOURCE_FILES = (
    "aw882xx.c", "aw882xx.h", "aw882xx_bin_parse.c", "aw882xx_bin_parse.h",
    "aw882xx_calib.c", "aw882xx_calib.h", "aw882xx_data_type.h",
    "aw882xx_device.c", "aw882xx_device.h", "aw882xx_dsp.c", "aw882xx_dsp.h",
    "aw882xx_init.c", "aw882xx_init.h", "aw882xx_log.h", "aw882xx_monitor.c",
    "aw882xx_monitor.h", "aw882xx_spin.c", "aw882xx_spin.h",
)


def main():
    source, target = map(Path, sys.argv[1:])
    with source.open("rb") as archive:
        if hashlib.file_digest(archive, "sha256").hexdigest() != SOURCE_SHA256:
            raise SystemExit("AW88480 source must match the tested Awinic V2.0.13 archive")
        with ZipFile(archive) as zip_file:
            for name in SOURCE_FILES:
                content = zip_file.read(name).replace(b"\r\n", b"\n")
                (target / name).write_bytes(content)


if __name__ == "__main__":
    main()
