#!/usr/bin/python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Exercise the Elden s2idle helper without touching sysfs."""

import importlib.machinery
import importlib.util
from pathlib import Path
import unittest
from unittest.mock import patch

helper = Path(__file__).resolve().parents[1] / 'system_files/usr/libexec/armada/tb322fc-soccp-suspend'
loader = importlib.machinery.SourceFileLoader('soccp', str(helper))
soccp = importlib.util.module_from_spec(importlib.util.spec_from_loader(loader.name, loader))
loader.exec_module(soccp)


IDLE = 'ready=1 tcsr=0x1 held=0 trace=0 pong_irq=221 pongs=0\n'
D3 = IDLE.replace('0x1', '0x8')
HELD = IDLE.replace('held=0', 'held=1')


class SuspendTest(unittest.TestCase):
    def setUp(self):
        self.dt = self.patch_path('COMPATIBLE')
        self.dt.read_bytes.return_value = b'lenovo,elden\0qcom,sm8750\0'
        self.h = self.patch_path('HANDSHAKE')

    def patch_path(self, name):
        mock = patch.object(soccp, name, autospec=True)
        self.addCleanup(mock.stop)
        return mock.start()

    def test_other_device(self):
        self.dt.read_bytes.return_value = b'lenovo,baldur\0qcom,sm8750\0'
        soccp.prepare()
        self.h.read_text.assert_not_called()
        self.h.write_text.assert_not_called()

    def test_skip_unavailable_or_unexpected_state(self):
        for status in (FileNotFoundError(), 'bad data', 'ready=1 tcsr=0x1',
                       IDLE.replace('ready=1', 'ready=0'), D3,
                       IDLE.replace('0x1', '0x2'), IDLE.replace('0x1', '0x4'),
                       IDLE.replace('0x1', '0x10')):
            with self.subTest(status=status):
                self.h.read_text.side_effect = [status]
                soccp.prepare()
                self.h.write_text.assert_not_called()

    def test_held_blocks_suspend(self):
        self.h.read_text.return_value = HELD
        with self.assertRaises(SystemExit):
            soccp.prepare()
        self.h.write_text.assert_not_called()

    def test_one_cycle_and_verify(self):
        self.h.read_text.side_effect = [IDLE, D3]
        soccp.prepare()
        self.h.write_text.assert_called_once_with('cycle\n')
        self.assertEqual(self.h.read_text.call_count, 2)

    def test_no_fallback_on_write_failure(self):
        self.h.read_text.return_value = IDLE
        self.h.write_text.side_effect = OSError('wake timeout')
        with self.assertRaises(SystemExit):
            soccp.prepare()
        self.h.write_text.assert_called_once_with('cycle\n')

    def test_abort_without_confirmed_release_and_d3(self):
        for status in (OSError(), 'malformed', IDLE, HELD, D3.replace('held=0', 'held=1'),
                       D3.replace('ready=1', 'ready=0')):
            with self.subTest(status=status):
                self.h.reset_mock()
                self.h.read_text.side_effect = [IDLE, status]
                with self.assertRaises(SystemExit):
                    soccp.prepare()
                self.h.write_text.assert_called_once_with('cycle\n')


if __name__ == '__main__':
    unittest.main()
