#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Copy the DVT2 profile, or convert a legacy storage-only configuration."""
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
    default = Path(__file__).resolve().parents[3] / 'build_files/edl-devices.json'
    native = json.loads(default.read_bytes())["profiles"]["TB324ZC"]
    if profile["dtb"] == "qcom/kaanapali-lenovo-wuji-storage.dtb":
        profile["dtb"] = native["dtb"]
        profile["extraArgs"].remove("systemd.unit=multi-user.target")
        profile["bootRequirements"] = native["bootRequirements"]
    if (profile["dtb"] != "qcom/kaanapali-lenovo-wuji-storage-dvt2.dtb"
            or profile["bootRequirements"] != native["bootRequirements"]
            or profile["bootRequirements"]["firmwareSha256"].get(ZAP) != ZAP_SHA256
            or "systemd.unit=multi-user.target" in profile["extraArgs"]):
        parser.error("Expected the TB324ZC DVT2 boot requirements")
    with args.output.open("x", encoding="utf-8") as output:
        json.dump(config, output, ensure_ascii=False, indent=2)
        output.write("\n")


if __name__ == "__main__":
    main()
