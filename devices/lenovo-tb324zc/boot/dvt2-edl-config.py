#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Create an EDL configuration for the private native-display DVT2 build."""
import argparse
import json
from pathlib import Path

ZAP = "qcom/kaanapali/Lenovo/wuji/gen80200_zap.mbn"
ZAP_SHA256 = "218140bf234184d45a03558793c863b5d66dde7a6c20d0d0d3c067d8ab8e425b"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("base_config", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    config = json.loads(args.base_config.read_bytes())
    profile = config["profiles"]["TB324ZC"]
    if profile["dtb"] != "qcom/kaanapali-lenovo-wuji-storage.dtb":
        parser.error("Expected the TB324ZC storage profile from the source tree")
    profile["dtb"] = "qcom/kaanapali-lenovo-wuji-storage-dvt2.dtb"
    profile["extraArgs"].remove("systemd.unit=multi-user.target")
    profile["bootRequirements"]["earlyFirmware"].append(ZAP)
    profile["bootRequirements"]["firmwareSha256"][ZAP] = ZAP_SHA256
    with args.output.open("x", encoding="utf-8") as output:
        json.dump(config, output, ensure_ascii=False, indent=2)
        output.write("\n")


if __name__ == "__main__":
    main()
