"""Board conditions for Steam adaptive brightness and the legacy light bridge."""

import shlex
import subprocess
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
SYSTEM = REPO / 'system_files'
ADAPTIVE = SYSTEM / 'usr/lib/systemd/user/armada-steam-adaptive-brightness.service'
BRIDGE = SYSTEM / 'usr/lib/systemd/system/armada-als-bridge.service'


class SteamBrightnessUnitTests(unittest.TestCase):
    def check_compatible(self, compatible, expected):
        condition = next(line.split('=', 1)[1] for line in ADAPTIVE.read_text().splitlines()
                         if line.startswith('ExecCondition='))
        args = shlex.split(condition)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'compatible'
            path.write_bytes(compatible)
            args[-1] = str(path)
            result = subprocess.run(args, capture_output=True)
        self.assertEqual(result.returncode == 0, expected)

    def test_adaptive_supports_listed_boards(self):
        for value in (b'lenovo,elden\0qcom,sm8750\0', b'lenovo,baldur\0qcom,kaanapali\0',
                      b'lenovo,wuji\0qcom,kaanapali\0'):
            self.check_compatible(value, True)
        self.check_compatible(b'lenovo,tb710fu\0qcom,sm8650\0', False)

    def test_old_iio_bridge_is_disabled_on_game_mode_boards(self):
        sections = {}
        section = None
        for line in BRIDGE.read_text().splitlines():
            if line.startswith('[') and line.endswith(']'):
                section = line
            elif line.startswith('ConditionFirmware='):
                sections.setdefault(section, []).append(line)
        self.assertEqual(sections.get('[Unit]'), [
            'ConditionFirmware=!device-tree-compatible(lenovo,elden)',
            'ConditionFirmware=!device-tree-compatible(lenovo,baldur)',
            'ConditionFirmware=!device-tree-compatible(lenovo,wuji)',
        ])


if __name__ == '__main__':
    unittest.main()
