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
FILES = (
    *(f"cdsp.b{i:02d}" for i in [*range(14), 15]),
    *(f"cdsp_dtb.b{i:02d}" for i in range(3)),
    "cdsp_dtb.mdt", "cdsp.mdt",
)

# Run the real helper unprivileged. Each simulated block device is a directory
# with an image/ tree. Deliver delayed udev events on the next polling interval.
MODEM_STUBS = r"""
test() {
    if [[ $1 == -b ]]; then
        [[ -d $TB322FC_SYS_ROOT/${2##*/} ]]
    else
        builtin test "$@"
    fi
}
udevadm() { echo "${BOOT_FLAGS:-0}"; }
mount() {
    [[ $1 == -t && $2 == vfat && $3 == -o && $4 == ro,nosuid,nodev,noexec ]] || return 1
    local label=${5##*/}
    echo "$label" >> "$TB322FC_SYS_ROOT/mounts"
    ln -s "$TB322FC_SYS_ROOT/$label/image" "$6/image"
}
umount() { unlink "$1/image"; }
install() {
    command install "$@" || return 1
    if [[ $1 == -m && -f failure ]]; then
        printf partial > "${!#}/cdsp.mdt"
        return "$(<failure)"
    fi
}
sleep() {
    if [[ -d $TB322FC_SYS_ROOT/late ]]; then
        mv "$TB322FC_SYS_ROOT/late" "$TB322FC_SYS_ROOT/modem_b"
    elif [[ -n ${FAST_TIMEOUT:-} ]]; then
        SECONDS=$((SECONDS + 30))
    else
        command sleep "$@"
    fi
}
"""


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
        self.dest = self.sys / "fw" / FIRMWARE
        stubs = self.sys / "stubs.sh"
        stubs.write_text(MODEM_STUBS)
        self.env = dict(os.environ, TB322FC_SYS_ROOT=str(self.sys), BASH_ENV=str(stubs))

    def processor(self, name="remoteproc7", state="offline"):
        device = self.controller / name
        device.mkdir(parents=True)
        (device / "name").write_text("cdsp\n")
        (device / "firmware").write_text(f"{FIRMWARE}/cdsp.mdt\n")
        (device / "state").write_text(state + "\n")
        return device

    def test_late_registration_and_repeat(self):
        self.modem("modem_a")
        with subprocess.Popen(["bash", HELPER], env=self.env) as process:
            time.sleep(0.3)
            device = self.processor()
            self.assertEqual(process.wait(timeout=4), 0)
        self.assertEqual((device / "state").read_text(), "start\n")
        (device / "state").write_text("running\n")
        subprocess.run(["bash", HELPER], env=self.env, check=True, timeout=4)
        self.assertEqual((device / "state").read_text(), "running\n")

    def modem(self, label, failure=None):
        image = self.sys / label / "image"
        image.mkdir(parents=True)
        for file in FILES:
            (image / file).write_text(f"{label}/{file}")
        if failure is not None:
            (image / "failure").write_text(str(failure))

    def prepare(self, **overrides):
        result = subprocess.run(["bash", HELPER], capture_output=True, text=True, timeout=4,
                                env=dict(self.env, FAST_TIMEOUT="1", **overrides))
        self.assertFalse(list(self.dest.glob(".cdsp-stage.*")))
        return result

    def test_late_modem_b_and_cached_restart(self):
        device = self.processor()
        self.modem("late")
        result = self.prepare()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual((device / "state").read_text(), "start\n")
        (device / "state").write_text("offline\n")
        result = self.prepare()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual((device / "state").read_text(), "start\n")
        self.assertEqual((self.sys / "mounts").read_text(), "modem_b\n")

    def test_modem_timeout_leaves_processor_offline(self):
        device = self.processor()
        result = self.prepare()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("timed out", result.stderr)
        self.assertEqual((device / "state").read_text(), "offline\n")

    def test_partial_copy_falls_back_to_late_slot(self):
        device = self.processor()
        self.modem("modem_a", failure=1)
        self.modem("late")
        result = self.prepare()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual((self.sys / "mounts").read_text(), "modem_a\nmodem_b\n")
        for file in FILES:
            self.assertEqual((self.dest / file).read_text(), f"late/{file}")
        self.assertEqual((device / "state").read_text(), "start\n")

    def test_failed_copies_preserve_shared_directory_and_allow_retry(self):
        device = self.processor()
        self.dest.mkdir(parents=True)
        (self.dest / "cdsp.b00").write_bytes(b"original")
        (self.dest / "gpu.mbn").write_bytes(b"gpu")
        self.modem("modem_b", failure=1)
        # A short copy must also be rejected if the copy command reports success.
        self.modem("modem_a", failure=0)
        result = self.prepare(BOOT_FLAGS="0x4000000000000")
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual((self.sys / "mounts").read_text(), "modem_b\nmodem_a\n")
        self.assertEqual((device / "state").read_text(), "offline\n")
        self.assertEqual({p.name: p.read_bytes() for p in self.dest.iterdir()},
                         {"cdsp.b00": b"original", "gpu.mbn": b"gpu"})
        (self.sys / "modem_a/image/failure").unlink()
        result = self.prepare()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual((self.dest / "cdsp.mdt").read_text(), "modem_a/cdsp.mdt")
        self.assertEqual((self.dest / "gpu.mbn").read_bytes(), b"gpu")
        self.assertEqual((device / "state").read_text(), "start\n")

    def test_truncated_cache_is_replaced_before_start(self):
        device = self.processor()
        self.modem("modem_a")
        result = self.prepare()
        self.assertEqual(result.returncode, 0, result.stderr)
        (device / "state").write_text("offline\n")
        (self.dest / "cdsp.mdt").write_bytes(b"partial")
        result = self.prepare()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual((self.dest / "cdsp.mdt").read_text(), "modem_a/cdsp.mdt")
        self.assertEqual((device / "state").read_text(), "start\n")

    def test_legacy_cache_and_incomplete_slot_are_not_reused(self):
        device = self.processor()
        self.dest.mkdir(parents=True)
        for file in FILES:
            (self.dest / file).write_bytes(b"unverified")
        self.modem("modem_a")
        (self.sys / "modem_a/image/cdsp.b15").unlink()
        self.modem("modem_b")
        result = self.prepare()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual((self.sys / "mounts").read_text(), "modem_a\nmodem_b\n")
        for file in FILES:
            self.assertEqual((self.dest / file).read_text(), f"modem_b/{file}")
        self.assertEqual((device / "state").read_text(), "start\n")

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
