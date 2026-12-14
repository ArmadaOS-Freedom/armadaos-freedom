"""Regressions for Elden's preserved SMMU mappings and asynchronous cDSP probe."""

import os
from pathlib import Path
import re
import subprocess
import tempfile
import time
import unittest


ROOT = Path(__file__).resolve().parents[1]
DTS = ROOT / "packages/kernel/dts"
HELPER = ROOT / "system_files/usr/libexec/armada/tb322fc-cdsp-prepare"
FIRMWARE = "qcom/sm8750/lenovo/elden"


class EldenCdspTests(unittest.TestCase):
    def test_compiled_source_uses_exact_stream_ids(self):
        with tempfile.TemporaryDirectory() as tmp:
            board = Path(tmp) / "arch/arm64/boot/dts/qcom/sm8750-lenovo-elden.dts"
            board.parent.mkdir(parents=True)
            board.write_text((DTS / board.name).read_text(encoding="utf-8"), encoding="utf-8")
            for patch in sorted(DTS.glob("sm8750-lenovo-elden*.patch")):
                subprocess.run(["patch", "-s", "-p1", "--batch", "--fuzz=0"], cwd=tmp,
                               input=patch.read_text(encoding="utf-8"), text=True, check=True)
            cdsp = board.read_text(encoding="utf-8").split("&remoteproc_cdsp {", 1)[1].split("\n};", 1)[0]

        self.assertIn('status = "okay";', cdsp)
        for image in ("cdsp.mdt", "cdsp_dtb.mdt"):
            self.assertIn(f'"{FIRMWARE}/{image}"', cdsp)
        banks = re.findall(r"compute-cb@(\d+)\s*\{([^}]+)\}", cdsp)
        self.assertEqual([int(bank) for bank, _ in banks], [1, 2, 3, 4, 5, 6, 7, 8, 12, 13, 14])
        for bank, body in banks:
            index = int(bank)
            bases = [0x0C00, 0x0C20, 0x19C0]
            if index != 1:
                bases.append(0x1960)
            if index != 14:
                bases.append(0x0C40)
            mappings = re.findall(r"<&apps_smmu (\w+) (\w+)>", body)
            self.assertCountEqual([(int(sid, 0), int(mask, 0)) for sid, mask in mappings],
                                  [(base + index, 0) for base in bases])

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.sys = Path(directory.name)
        self.compatible = self.sys / "firmware/devicetree/base/compatible"
        self.compatible.parent.mkdir(parents=True)
        self.compatible.write_bytes(b"lenovo,elden\0qcom,sm8750\0")
        self.controller = self.sys / "bus/platform/devices/32300000.remoteproc/remoteproc"
        param = self.sys / "module/firmware_class/parameters/path"
        param.parent.mkdir(parents=True)
        param.write_text(str(self.sys / "fw"), encoding="utf-8")
        self.env = dict(os.environ, TB322FC_SYS_ROOT=str(self.sys))

    def processor(self, name="remoteproc7", state="offline"):
        device = self.controller / name
        device.mkdir(parents=True)
        (device / "name").write_text("cdsp\n")
        (device / "firmware").write_text(f"{FIRMWARE}/cdsp.mdt\n")
        (device / "state").write_text(state + "\n")
        return device

    def test_late_registration_and_repeat(self):
        dest = self.sys / "fw" / FIRMWARE
        dest.mkdir(parents=True)
        for prefix, segments in (("cdsp", [*range(14), 15]), ("cdsp_dtb", range(3))):
            (dest / f"{prefix}.mdt").write_bytes(b"fixture")
            for index in segments:
                (dest / f"{prefix}.b{index:02d}").write_bytes(b"fixture")
        with subprocess.Popen(["bash", HELPER], env=self.env) as process:
            time.sleep(0.3)
            device = self.processor()
            self.assertEqual(process.wait(timeout=4), 0)
        self.assertEqual((device / "state").read_text(), "start\n")
        (device / "state").write_text("running\n")
        subprocess.run(["bash", HELPER], env=self.env, check=True, timeout=4)
        self.assertEqual((device / "state").read_text(), "running\n")

    def test_unsupported_board_and_duplicate_processors(self):
        self.compatible.write_bytes(b"lenovo,elden-other\0qcom,sm8750\0")
        subprocess.run(["bash", HELPER], env=self.env, check=True, timeout=4)
        self.compatible.write_bytes(b"lenovo,elden\0qcom,sm8750\0")
        first = self.processor()
        second = self.processor("remoteproc8")
        result = subprocess.run(["bash", HELPER], env=self.env, capture_output=True, timeout=4)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn(b"multiple cDSP", result.stderr)
        for device in (first, second):
            self.assertEqual((device / "state").read_text(), "offline\n")
