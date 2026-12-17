#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Check a Wuji USB diagnostic DTB against the corresponding merged stock tree."""
import argparse
from pathlib import Path
import subprocess


def check(ok, label):
    if not ok:
        raise ValueError(label)


class Tree:
    def __init__(self, file):
        self.file = file

    def get(self, node, prop, fmt="u"):
        process = subprocess.run(["fdtget", "-t", fmt, str(self.file), node, prop],
                                 text=True, capture_output=True)
        check(process.returncode == 0, f"{self.file.name} {node} {prop} missing or invalid")
        result = process.stdout.strip()
        return result if fmt == "s" else tuple(map(int, result.split()))

    def link(self, node, key, target, *parameters):
        handle, = self.get(target, "phandle")
        check(self.get(node, key) == (handle, *parameters), f"{node} {key} -> {target}")

    def symbol(self, key):
        return self.get("/__symbols__", key, "s")


def validate(stock, linux):
    check(linux.get("/", "compatible", "s") == "lenovo,wuji qcom,kaanapali", "wrong board")
    for node in ("/tpdm@10003000", "/tn@111b8000"):
        prop = "arm,primecell-periphid"
        value, = stock.get("/soc" + node, prop)
        check(value and linux.get("/soc@0" + node, prop) == (value,), f"{node} peripheral ID")
    tlmm = "/soc@0/pinctrl@f100000"
    ref = stock.get(stock.symbol("tlmm"), "qcom,gpios-reserved")
    pairs = linux.get(tlmm, "gpio-reserved-ranges")
    total = linux.get(tlmm, "gpio-ranges")[-1]
    check(len(pairs) % 2 == 0 and total == 218, "unexpected GPIO geometry")
    pins = []
    for first, count in zip(pairs[::2], pairs[1::2]):
        check(0 < count and first + count <= total, "out-of-range GPIO reservation")
        pins.extend(range(first, first + count))
    check(tuple(pins) == ref, "GPIO reservations do not match the firmware")
    check(not {52, 53}.intersection(pins), "I2C5 pins reserved")
    for prop in ("reg", "qcom,pdc-ranges"):
        node = "/interrupt-controller@b220000"
        check(stock.get("/soc" + node, prop) == linux.get("/soc@0" + node, prop), f"PDC {prop}")

    engine = "/soc@0/dma-controller@a00000"
    for src, dst in (("qcom,gpii-mask", "dma-channel-mask"), ("reg", "reg"),
                     ("interrupts", "interrupts")):
        check(stock.get("/soc/qcom,gpi-dma@a00000", src) == linux.get(engine, dst), f"GPI {dst}")
    se = "/soc@0/geniqup@ac0000/i2c@a94000"
    se_old = "/soc/qcom,qupv3_1_geni_se@ac0000/i2c@a94000"
    addr, length = stock.get(se_old, "reg")
    check(linux.get(se, "reg") == (0, addr, 0, length), "SE5 register span")
    check(linux.get(se, "interrupts") == stock.get(se_old, "interrupts"), "SE5 IRQ")
    i2c = tlmm + "/qup-i2c5-data-clk-state"
    linux.link(se, "pinctrl-0", i2c)
    check(linux.get(i2c, "pins", "s") == "gpio52 gpio53", "SE5 pins")

    usb, phy = "/soc@0/usb@a600000", "/soc@0/phy@88e3000"
    rep = se + "/redriver@4f"
    old_phy = stock.symbol("eusb2_phy0")
    old_rep = se_old + "/eusb2_repeater@4f"
    check(stock.get(old_rep, "reg") == linux.get(rep, "reg") == (0x4f,), "repeater address")
    check(linux.get(rep, "compatible", "s") == "nxp,ptn3222", "repeater driver")
    check(linux.get(phy, "reg") == stock.get(old_phy, "reg")[:4], "M31 PHY base")
    stock.link(old_phy, "dummy-supply", old_rep)
    stock.link(old_rep, "reset-gpio", stock.symbol("pmh0110_f_gpios"), 14, 0)
    linux.link(rep, "reset-gpios", "/soc@0/arbiter@c400000/spmi@c426000/pmic@5/gpio@8800", 14, 1)
    linux.link(phy, "phys", rep)
    linux.link(usb, "phys", phy)
    for old, src, name, new, dst, bank, ldo, pmic in (
        (old_rep, "vdd3", "pmh0101_l5", rep, "vdd3v3", 0, 5, "B_E0"),
        (old_rep, "vdd18", "pmh0101_l15", rep, "vdd1v8", 0, 15, "B_E0"),
        (old_phy, "vdda12", "pmh0110_d_l1", phy, "vdda12", 1, 1, "D_E0"),
        (old_phy, "vdd", "pmh0110_f_l4", phy, "vdd", 2, 4, "F_E0"),
    ):
        regs = f"/soc@0/rsc@18900000/regulators-{bank}"
        stock.link(old, src + "-supply", stock.symbol(name))
        check(linux.get(regs, "qcom,pmic-id", "s") == pmic, f"{dst} PMIC")
        linux.link(new, dst + "-supply", f"{regs}/ldo{ldo}")

    for node in (usb, phy, se):
        check(linux.get(node, "status", "s") == "okay", f"{node} disabled")
    for prop, value in (("maximum-speed", "high-speed"), ("dr_mode", "peripheral"),
                        ("phy-names", "usb2-phy")):
        check(linux.get(usb, prop, "s") == value, f"USB {prop}")
    for name in ("ufs@1d84000", "remoteproc@d00000", "remoteproc@6800000",
                 "remoteproc@26300000", "display-subsystem@9800000", "gpu@3d00000",
                 "gmu@3d6c000", "iommu@3da0000"):
        node = "/soc@0/" + name
        check(linux.get(node, "status", "s") == "disabled", f"unexpected active node {node}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stock_merged", type=Path)
    parser.add_argument("linux_dtb", type=Path)
    args = parser.parse_args()
    try:
        validate(Tree(args.stock_merged), Tree(args.linux_dtb))
    except (OSError, ValueError, IndexError) as exc:
        parser.error(str(exc))
    print("Wuji USB2 diagnostic wiring verified against stock")


if __name__ == "__main__":
    main()
