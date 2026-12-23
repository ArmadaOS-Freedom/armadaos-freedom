#!/usr/bin/python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Exercise the Elden s2idle workaround using only synthetic sysfs files."""

import importlib.machinery
import importlib.util
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

helper = Path(__file__).resolve().parents[1] / 'system_files/usr/libexec/armada/tb322fc-soccp-suspend'
loader = importlib.machinery.SourceFileLoader('soccp', str(helper))
soccp = importlib.util.module_from_spec(importlib.util.spec_from_loader(loader.name, loader))
loader.exec_module(soccp)


class SuspendTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        map_path = lambda path: root / str(path).lstrip('/')
        for attr, value in [('Path', map_path), ('TCSR', root / 'registers')]:
            mock = patch.object(soccp, attr, value)
            mock.start()
            self.addCleanup(mock.stop)
        self.dt = map_path('/sys/firmware/devicetree/base')
        self.rp = map_path('/sys/class/remoteproc/remoteproc7')
        self.success = map_path('/sys/power/suspend_stats/success')
        self.firmware = map_path('/run/armada-firmware') / soccp.FW
        for p, data in [
            (self.dt / 'compatible', 'lenovo,elden\0qcom,sm8750\0'),
            (self.dt / 'remoteproc-soccp/firmware-name', soccp.FW + '\0'),
            (self.success, '1'), (self.firmware, 'firmware'),
            (map_path('/sys/module/firmware_class/parameters/path'), '/run/armada-firmware'),
            (self.rp / 'name', 'soccp'), (self.rp / 'firmware', soccp.FW),
            (self.rp / 'state', 'running'),
        ]:
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(data)
        self.register('1a000: 00000001')

    def register(self, line):
        with soccp.TCSR.open('wb') as f:
            f.seek(0x68000)
            f.write((line + '\n').encode())

    def test_target(self):
        self.assertEqual(soccp.target(), self.rp / 'state')
        for path, invalid in [(self.dt / 'compatible', 'lenovo,baldur\0'),
                              (self.dt / 'remoteproc-soccp/firmware-name', 'other'),
                              (self.rp / 'name', 'adsp'), (self.rp / 'firmware', 'other'),
                              (self.success, '0'), (self.firmware, '')]:
            with self.subTest(path=path):
                original = path.read_text()
                path.write_text(invalid)
                self.assertIsNone(soccp.target())
                path.write_text(original)

    def test_skip_other_states_and_layouts(self):
        for line in ['1a000: 00000008', '1a000: 00000004', '1a000: 00000002',
                     '1a000: 00000000', '1a004: 00000001', '1a000: 01']:
            self.register(line)
            soccp.prepare()
            self.assertEqual((self.rp / 'state').read_text(), 'running')
        self.register('1a000: 00000001')
        (self.rp / 'state').write_text('offline')
        soccp.prepare()
        self.assertEqual((self.rp / 'state').read_text(), 'offline')

    def test_reload_and_recovery(self):
        write = Path.write_text
        state = self.rp / 'state'
        for failures in (0, 1, 2):
            self.register('1a000: 00000001')
            state.write_text('running')
            calls = []

            def transition(path, command):
                self.assertEqual(path, state)
                calls.append(command.strip())
                if command == 'stop\n':
                    write(path, 'offline')
                elif calls.count('start') <= failures:
                    raise OSError('test start failure')
                else:
                    write(path, 'running')
                    self.register('1a000: 00000008')

            with self.subTest(failures=failures), patch.object(Path, 'write_text', transition):
                if failures == 2:
                    with self.assertRaises(SystemExit):
                        soccp.prepare()
                else:
                    soccp.prepare()
                    self.assertEqual(state.read_text(), 'running')
                    self.assertEqual(soccp.dstate(), 8)
                self.assertEqual(calls, ['stop'] + ['start'] * (1 if not failures else 2))


if __name__ == '__main__':
    unittest.main()
