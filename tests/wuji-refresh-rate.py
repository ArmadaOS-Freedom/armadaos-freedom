#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Measure TB324ZC DSI vblank cadence in the refresh mode already selected."""

import argparse
import ctypes
import os
from pathlib import Path
import re
import sys


class VBlank(ctypes.Structure):
    _fields_ = [
        ("type", ctypes.c_uint),
        ("sequence", ctypes.c_uint),
        ("seconds", ctypes.c_long),
        ("microseconds", ctypes.c_long),
    ]


def active_mode(card):
    state = Path(f"/sys/kernel/debug/dri/{card}/state").read_text()
    connector = re.search(r"^connector\[\d+\]: DSI-1\n((?:[ \t].*\n)+)", state, re.M)
    if not connector:
        raise ValueError("DSI-1 is unavailable")
    active = re.search(r"^\s*crtc=(crtc-(\d+))$", connector[1], re.M)
    if not active:
        raise ValueError("DSI-1 has no active CRTC")
    crtc = re.search(rf"^crtc\[\d+\]: {active[1]}\n((?:[ \t].*\n)+)", state, re.M)
    if not crtc:
        raise ValueError("active DSI CRTC is unavailable")
    mode = re.search(r'^\s*mode:\s+"1600x2560":\s+(\d+)\s+(\d+)', crtc[1], re.M)
    if not mode:
        raise ValueError("DSI-1 is not running its native mode")
    return int(active[2]), int(mode[1]), int(mode[2])


def measure_vblank(card, crtc):
    wait = ctypes.CDLL("libdrm.so.2", use_errno=True).drmWaitVBlank
    wait.argtypes = [ctypes.c_int, ctypes.POINTER(VBlank)]
    fd = os.open(f"/dev/dri/card{card}", os.O_RDONLY)
    samples = []
    try:
        for _ in range(241):
            # DRM_VBLANK_RELATIVE and the CRTC index in DRM_VBLANK_HIGH_CRTC_MASK.
            sample = VBlank(1 | (crtc << 1), 1, 0, 0)
            ret = wait(fd, ctypes.byref(sample))
            if ret:
                err = ctypes.get_errno() or abs(ret)
                raise OSError(err, os.strerror(err))
            samples.append((sample.sequence, sample.seconds * 1_000_000 + sample.microseconds))
    finally:
        os.close(fd)
    elapsed = samples[-1][1] - samples[0][1]
    sequence_delta = (samples[-1][0] - samples[0][0]) & 0xFFFFFFFF
    if elapsed <= 0 or sequence_delta < len(samples) - 1:
        raise ValueError("incomplete vblank sample")
    return sequence_delta * 1_000_000 / elapsed


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("hz", type=int, choices=(60, 120, 144, 165))
    parser.add_argument("--card", type=int, default=0)
    args = parser.parse_args()

    model = Path("/proc/device-tree/model").read_bytes()
    if b"TB324ZC" not in model:
        raise ValueError("expected a TB324ZC")
    before = active_mode(args.card)
    crtc, hz, clock = before
    if hz != args.hz:
        raise ValueError(f"expected {args.hz} Hz, but KMS shows {hz} Hz")
    measured = measure_vblank(args.card, crtc)
    if active_mode(args.card) != before:
        raise ValueError("DSI mode changed during sampling")
    print(f"DSI-1 KMS {hz} Hz ({clock} kHz), vblank {measured:.3f} Hz")
    return int(abs(measured - hz) > hz * 0.02)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, ValueError) as error:
        sys.exit(str(error))
