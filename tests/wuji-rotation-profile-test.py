#!/usr/bin/python3
"""Test the candidate's native-panel gate without changing the active udev rules."""
import re
from pathlib import Path
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
RULE = ROOT / 'system_files/usr/lib/udev/rules.d/81-armada-tb324zc-sensors.rules'
PANEL = 'soc@0/display-subsystem@9800000/dsi@9ac0000/panel@0/compatible'


def ssc_types(root):
    # Evaluate the compatible tests on NUL-delimited DT fixtures; udevadm
    # verify checks the complete rule separately in the Fedora image test.
    result = set()
    for line in RULE.read_text().splitlines():
        types = re.search(r'ENV\{IIO_SENSOR_PROXY_TYPE\}="([^"]+)"', line)
        if types is None:
            continue
        matches = re.findall(r'PROGRAM=="/usr/bin/grep -azFxq (\S+) /sys/firmware/devicetree/base/([^"]+)"', line)
        if not matches:
            raise AssertionError(f'missing compatible checks: {line}')
        for expected, path in matches:
            file = root / path
            if not file.is_file() or expected.encode() not in file.read_bytes().split(b'\0'):
                break
        else:
            result = set(types.group(1).split())
    return result


class WujiRotationProfileTest(unittest.TestCase):
    def test_accelerometer_is_exposed_only_for_the_native_dvt2_panel(self):
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            panel = root / PANEL
            panel.parent.mkdir(parents=True)
            for board, name, expected in (
                (b'lenovo,wuji', b'lenovo,wuji-rm693a0-dvt2', {'ssc-light', 'ssc-accel'}),
                (b'lenovo,wuji', b'lenovo,wuji-other', {'ssc-light'}),
                (b'lenovo,baldur', b'lenovo,wuji-rm693a0-dvt2', set()),
            ):
                with self.subTest(board=board, panel=name):
                    (root / 'compatible').write_bytes(board + b'\0qcom,kaanapali\0')
                    panel.write_bytes(name + b'\0')
                    self.assertEqual(ssc_types(root), expected)


if __name__ == '__main__':
    unittest.main()
