#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Start the Wuji DSP and enable its internal speaker playback route."""
import subprocess
import time
from pathlib import Path

BASE = Path("/sys/bus/platform/devices/6800000.remoteproc/remoteproc")
FIRMWARE = "qcom/kaanapali/lenovo/wuji/adsp.mdt"


def start_adsp():
    for _ in range(25):
        devices = list(BASE.glob("remoteproc*"))
        if len(devices) == 1 and (devices[0] / "name").read_text().strip() == "adsp":
            device, = devices
            break
        time.sleep(0.4)
    else:
        raise RuntimeError("Wuji ADSP did not register")

    if (device / "firmware").read_text().strip() != FIRMWARE:
        raise RuntimeError("Wuji ADSP firmware path differs from the device tree")
    state_path = device / "state"
    state = state_path.read_text().strip()
    if state == "offline":
        try:
            state_path.write_text("start\n")
        except OSError:
            if state_path.read_text().strip() != "running":
                raise
    if state_path.read_text().strip() != "running":
        raise RuntimeError("Wuji ADSP did not enter the running state")


def main():
    start_adsp()
    playback = Path("/proc/asound/LENOVOTB324ZC/pcm0p")
    for _ in range(40):
        if playback.is_dir():
            break
        time.sleep(0.25)
    else:
        raise RuntimeError("Wuji speaker PCM did not register")

    subprocess.run(
        ["/usr/bin/amixer", "-q", "-c", "LENOVOTB324ZC", "cset",
         "name=PRIMARY_MI2S_RX Audio Mixer MultiMedia1", "on"],
        check=True, timeout=8,
    )
    Path("/run/armada-wuji-audio/pipewire.env").write_text(
        """ARMADA_WUJI_PIPEWIRE_ARGS="-P '{ armada.wuji-speakers = true }'"\n"""
    )


if __name__ == "__main__":
    main()
