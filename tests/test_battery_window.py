import json
from pathlib import Path
import runpy
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

SCRIPT = Path(__file__).resolve().parents[1] / "system_files/usr/bin/armada-battery-window"
API = runpy.run_path(str(SCRIPT))


def point(second, **changes):
    now = second * 1_000_000_000
    return {
        "boot_id": "boot-1",
        "phase": "A",
        "boottime_ns": now,
        "monotonic_ns": now,
        "display": "Off",
        "external_power": False,
        "status": "Discharging",
        "current_ua": -100_000,
        "voltage_uv": 4_000_000,
    } | changes


class BatteryWindowTests(unittest.TestCase):
    def test_cli_integrates_and_separates_display_windows(self):
        rows = [point(second) for second in range(0, 91, 10)]
        rows += [point(100, phase="B", display="On"), point(109, phase="B", display="On", current_ua=-300_000)]
        text = "".join(json.dumps(row) + "\n" for row in rows)
        run = subprocess.run([sys.executable, "-B", str(SCRIPT)], input=text,
                             capture_output=True, check=True, text=True)
        result = json.loads(run.stdout)
        dark, lit = result["estimates"]
        self.assertAlmostEqual(dark.pop("estimated_mwh"), 10)
        self.assertAlmostEqual(lit.pop("estimated_mwh"), 2)
        self.assertEqual(dark, {"phase": "A", "display": "Off", "observed_seconds": 90})
        self.assertEqual(lit, {"phase": "B", "display": "On", "observed_seconds": 9})
        self.assertEqual(result["uncovered_seconds"], {"phase-change": 10})

    def test_uncovered_intervals_and_suspend(self):
        scenarios = (
            (point(10, external_power=None), "external-power-online-or-unknown", 10),
            (point(10, external_power=True), "external-power-online-or-unknown", 10),
            (point(10, status="Charging"), "battery-not-confirmed-discharging", 10),
            (point(10, display="On"), "display-unknown-or-changed", 10),
            (point(10, display=None), "display-unknown-or-changed", 10),
            (point(10, current_ua=0), "invalid-instantaneous-reading", 10),
            (point(10, voltage_uv=None), "invalid-instantaneous-reading", 10),
            (point(10, current_ua=100_000), "invalid-instantaneous-reading", 10),
            (point(20), "sample-gap", 20),
            (point(45, monotonic_ns=10_000_000_000), "suspend-or-clock-gap", 45),
        )
        for endpoint, reason, duration in scenarios:
            with self.subTest(reason=reason, endpoint=endpoint):
                result = API["summarize"]([point(0), endpoint])
                self.assertEqual(result["uncovered_seconds"], {reason: duration})
                self.assertEqual(result["estimates"], [])

    def test_cross_boot_and_reversed_intervals_are_incomparable(self):
        result = API["summarize"]([point(30), point(0, boot_id="boot-2"), point(40), point(20)])
        self.assertEqual(result["incomparable_intervals"], 3)
        self.assertEqual(result["estimates"], [])

    def test_sampling_display_and_external_inputs(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)

            def write(path, value):
                path = root / path
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(value.encode("ascii"))

            write("sys/firmware/devicetree/base/compatible", "lenovo,baldur\0")
            write("proc/sys/kernel/random/boot_id", "boot-1")
            write("sys/class/power_supply/battery/status", "Discharging")
            write("sys/class/power_supply/battery/current_now", "-100000")
            write("sys/class/power_supply/battery/voltage_now", "4000000")
            write("sys/class/power_supply/usb/online", "0")
            write("sys/class/drm/card7-DSI-1/status", "connected")
            write("sys/class/drm/card7-DSI-1/enabled", "disabled")
            write("sys/class/drm/card7-DSI-1/dpms", "Off")
            write("sys/class/drm/card7-DP-1/enabled", "disabled")
            write("sys/class/drm/card7-DP-1/dpms", "On")
            with patch("time.CLOCK_BOOTTIME", 7, create=True), patch("time.clock_gettime_ns", return_value=0, create=True), patch("time.monotonic_ns", return_value=0):
                def sample():
                    return API["sample"]("A", root / "sys", root / "proc")

                self.assertEqual(sample(), point(0))
                write("sys/class/drm/card7-DP-1/enabled", "enabled")
                self.assertEqual(sample()["display"], "On")
                write("sys/class/power_supply/usb/online", "1")
                self.assertIs(sample()["external_power"], True)
                (root / "sys/class/power_supply/usb/online").unlink()
                self.assertIsNone(sample()["external_power"])
                write("sys/firmware/devicetree/base/compatible", "lenovo,elden\0")
                with self.assertRaisesRegex(ValueError, "TB323FU"):
                    sample()


if __name__ == "__main__":
    unittest.main()
