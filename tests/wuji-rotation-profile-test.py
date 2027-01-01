#!/usr/bin/python3
"""Exercise the Wuji SSC profile on simulated device trees."""
import re
from pathlib import Path
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
RULE = ROOT / 'system_files/usr/lib/udev/rules.d/81-armada-tb324zc-sensors.rules'
PANEL = 'soc@0/display-subsystem@9800000/dsi@9ac0000/panel@0/compatible'


def ssc_profile(root):
    # Evaluate the compatible tests on NUL-delimited DT fixtures; udevadm
    # verify checks the complete rule separately in the Fedora image test.
    result = set()
    matrix = None
    for line in RULE.read_text().splitlines():
        types = re.search(r'ENV\{IIO_SENSOR_PROXY_TYPE\}="([^"]+)"', line)
        mount = re.search(r'ENV\{ACCEL_MOUNT_MATRIX\}="([^"]+)"', line)
        if types is None and mount is None:
            continue
        matches = re.findall(r'PROGRAM=="/usr/bin/grep -azFxq (\S+) /sys/firmware/devicetree/base/([^"]+)"', line)
        if not matches:
            raise AssertionError(f'missing compatible checks: {line}')
        for expected, path in matches:
            file = root / path
            if not file.is_file() or expected.encode() not in file.read_bytes().split(b'\0'):
                break
        else:
            if types:
                result = set(types.group(1).split())
            if mount:
                matrix = mount.group(1)
    return result, matrix


class WujiRotationProfileTest(unittest.TestCase):
    def profile(self, board, name):
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            (root / 'compatible').write_bytes(board + b'\0qcom,kaanapali\0')
            panel = root / PANEL
            if name is not None:
                panel.parent.mkdir(parents=True)
                panel.write_bytes(name + b'\0')
            return ssc_profile(root)

    def test_accelerometer_is_exposed_only_for_the_native_dvt2_panel(self):
        for board, panel, expected in (
            (b'lenovo,wuji', b'lenovo,wuji-other', {'ssc-light'}),
            (b'lenovo,wuji', None, {'ssc-light'}),
            (b'lenovo,baldur', b'lenovo,wuji-rm693a0-dvt2', set()),
        ):
            with self.subTest(board=board, panel=panel):
                self.assertEqual(self.profile(board, panel), (expected, None))

    def test_native_panel_uses_landscape_sensor_axes(self):
        types, matrix = self.profile(b'lenovo,wuji', b'lenovo,wuji-rm693a0-dvt2')
        self.assertEqual(types, {'ssc-light', 'ssc-accel'})

        self.assertIsNotNone(matrix)
        rows = [tuple(map(int, row.split(','))) for row in matrix.split(';')]
        # Upright landscape reads +X (left-up) before mount correction.
        # SensorProxy expects -Y for normal. Turn clockwise, then lay flat.
        for raw, expected in (
            ((1, 0, 0), (0, -1, 0)),
            ((0, 1, 0), (1, 0, 0)),
            ((-1, 0, 0), (0, 1, 0)),
            ((0, -1, 0), (-1, 0, 0)),
            ((0, 0, 1), (0, 0, 1)),
        ):
            with self.subTest(raw=raw):
                actual = tuple(sum(a * b for a, b in zip(row, raw, strict=True)) for row in rows)
                self.assertEqual(actual, expected)


if __name__ == '__main__':
    unittest.main()
