#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Extract the validated 60 Hz RM693A0 DVT2 sequence from a local Wuji DTB."""
import argparse
import hashlib
from pathlib import Path
import subprocess


PANEL = "/soc/qcom,mdss_mdp@9800000/qcom,mdss_dsi_wuji_rm693a0_tianma_dvt2_cmd"
TIMING = PANEL + "/qcom,mdss-dsi-display-timings/timing@3"
PREFIX = "qcom,mdss-dsi-"
PRIMARY = "/soc/qcom,dsi-display-primary"
SUPPLIES = "/soc/dsi_panel_pwr_supply_wuji"
DIGESTS = {
    "on": "fa796b74dd4627a35da8bc9a5072a79b6e085931a9bd5de97d459a4b92eeadfe",
    "off": "0b64909ce5c15069788374a168c8eb535da1b0ae712a0a2d96a92f5d06b54082",
}


def check(ok, message):
    if not ok:
        raise ValueError(message)


def field(dtb, path, prop, fmt="u"):
    result = subprocess.run(
        ["fdtget", "-t", fmt, str(dtb), path, prop],
        capture_output=True, text=True, check=True,
    ).stdout.strip()
    if fmt == "s":
        return result
    if fmt == "bx":
        return bytes(int(b, 16) for b in result.split())
    return tuple(map(int, result.split()))


def phandle(dtb, symbol):
    path = field(dtb, "/__symbols__", symbol, "s")
    value, = field(dtb, path, "phandle")
    return value


def decode(stream):
    commands = []
    while stream:
        check(len(stream) >= 7, "truncated DSI packet header")
        dtype, last, vc, ack, delay, hi, lo = stream[:7]
        length = hi * 256 + lo
        check((last, vc, ack) == (1, 0, 0), "unexpected routing or response request")
        check((dtype == 0x39 and length in (2, 3)) or (dtype == 0x05 and length == 1),
              "unexpected DCS packet type or length")
        check(len(stream) >= 7 + length, "truncated DSI packet")
        payload = stream[7:7 + length]
        commands.append((dtype, delay, payload))
        stream = stream[7 + length:]
    return commands


def extract(dtb):
    for key, expected in {
        "panel-framerate": 60, "panel-width": 1600, "panel-height": 2560,
        "h-front-porch": 32, "h-pulse-width": 16, "h-back-porch": 16,
        "v-front-porch": 2664, "v-pulse-width": 2, "v-back-porch": 24,
        "panel-clockrate": 1488848000,
    }.items():
        check(field(dtb, TIMING, PREFIX + key) == (expected,), f"unexpected {key}")
    for key, expected in {
        "version": 0x11, "slice-width": 800, "slice-height": 256, "slice-per-pkt": 2,
        "bit-per-component": 10, "bit-per-pixel": 8,
    }.items():
        check(field(dtb, TIMING, "qcom,mdss-dsc-" + key) == (expected,), f"unexpected DSC {key}")
    check(field(dtb, TIMING, "qcom,display-topology") == (2, 2, 1), "wrong topology")
    check(field(dtb, PANEL, PREFIX + "panel-type", "s") == "dsi_cmd_mode", "wrong DSI mode")
    check(field(dtb, PANEL, PREFIX + "reset-sequence") == (1, 10, 0, 10, 1, 100),
          "wrong reset sequence")
    check(field(dtb, PANEL, PREFIX + "bpp") == (30,), "wrong input depth")
    check(field(dtb, PANEL, PREFIX + "bl-max-level") == (4095,), "wrong brightness range")
    check(field(dtb, PANEL, "qcom,mdss-brightness-default-level") == (915,),
          "wrong default brightness")
    check(field(dtb, PANEL, "qcom,mdss-pan-physical-width-dimension") == (113,),
          "wrong panel width")
    check(field(dtb, PANEL, "qcom,mdss-pan-physical-height-dimension") == (181,),
          "wrong panel height")
    check(field(dtb, PANEL, "qcom,platform-te-gpio") == (phandle(dtb, "tlmm"), 86, 0),
          "wrong TE controller or line")
    check(field(dtb, PANEL, "qcom,platform-reset-gpio") == (phandle(dtb, "pmh0110_f_gpios"), 10, 0),
          "wrong reset controller or line")
    check(field(dtb, PANEL, PREFIX + "lane-map", "s") == "lane_map_0123", "wrong lane order")
    for prop in ("qcom,dsi-ctrl-num", "qcom,dsi-phy-num", PREFIX + "virtual-channel-id"):
        check(field(dtb, PANEL, prop) == (0,), "unexpected " + prop)
    check(field(dtb, PANEL, "qcom,panel-supply-entries") == field(dtb, SUPPLIES, "phandle"),
          "wrong panel supplies")
    for index, name, rail, voltage in ((0, "vddio", "pmh0101_l8", 1800000),
                                       (1, "vci", "pmh0101_l13", 3000000)):
        node = SUPPLIES + f"/qcom,panel-supply-entry@{index}"
        check(field(dtb, PRIMARY, name + "-supply") == (phandle(dtb, rail),), "wrong " + name)
        check(field(dtb, node, "qcom,supply-name", "s") == name, "unexpected rail order")
        for bound in ("min", "max"):
            check(field(dtb, node, f"qcom,supply-{bound}-voltage") == (voltage,),
                  "wrong voltage for " + name)
    for prop in ("bl-inverted-dbv", "lane-0-state", "lane-1-state", "lane-2-state", "lane-3-state"):
        check(field(dtb, PANEL, PREFIX + prop) == (), "missing " + prop)
    check(field(dtb, TIMING, "qcom,mdss-dsc-block-prediction-enable") == (),
          "missing DSC block prediction")
    sequences = {}
    for kind, link, expected in (("on", "lp", 142), ("off", "hs", 3)):
        prop = PREFIX + kind + "-command"
        check(field(dtb, TIMING, prop + "-state", "s") == f"dsi_{link}_mode",
              "unexpected DSI link state")
        data = field(dtb, TIMING, prop, "bx")
        commands = decode(data)
        check(len(commands) == expected, f"wrong {kind} command count")
        check(hashlib.sha256(data).hexdigest() == DIGESTS[kind], "unverified " + kind + " table")
        sequences[kind] = commands
    check(sequences["on"][-3][2] == bytes.fromhex("510e65"), "unexpected initial brightness")
    return sequences


def emit(sequences):
    lines = ["/* Generated from the local DVT2 firmware for this build. */"]
    for kind, commands in sequences.items():
        lines.append(f"static const struct wuji_packet wuji_{kind}[] = {{")
        for dtype, delay, payload in commands:
            values = ", ".join(f"0x{x:02x}" for x in payload)
            lines.append(f"\t{{ 0x{dtype:02x}, {delay}, {len(payload)}, {{ {values} }} }},")
        lines.append("};")
    return "\n".join(lines) + "\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("merged_dtb", type=Path)
    parser.add_argument("output_header", type=Path)
    args = parser.parse_args()
    try:
        data = emit(extract(args.merged_dtb))
        with args.output_header.open("x", encoding="ascii", newline="\n") as output:
            output.write(data)
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
