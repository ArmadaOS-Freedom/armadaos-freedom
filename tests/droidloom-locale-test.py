#!/usr/bin/python3
import importlib.util
import io
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
BUILD = ROOT / 'build_files/droidloom'
spec = importlib.util.spec_from_file_location("sync_locale", BUILD / "sync_locale.py")
locale = importlib.util.module_from_spec(spec)
spec.loader.exec_module(locale)


class DroidLoomLocaleTest(unittest.TestCase):
    def test_current_denial_settings_and_fallback(self):
        pick = locale.denial_language
        self.assertEqual(pick("english", "zh_CN.UTF-8"), "en-US")
        self.assertEqual(pick("simplifiedChinese", "en_US.UTF-8"), "zh-Hans-CN")
        self.assertEqual(pick("system", "zh_CN.UTF-8"), "zh-Hans-CN")
        self.assertEqual(pick("system", "en_US.utf8"), "en-US")
        self.assertIsNone(pick("unsupported", "zh_CN.UTF-8"))
        self.assertIsNone(pick("system", "C.UTF-8"))

    def test_factory_android_follows_changes_but_manual_override_survives(self):
        with tempfile.TemporaryDirectory() as tmp:
            state = Path(tmp) / 'state'
            current = ['en-US']
            writes = []

            def android(*args):
                if args == ('cmd', 'locale', 'get-device-locale'):
                    return current[0]
                if args == ('settings', 'get', 'system', 'system_locales'):
                    return current[0] if writes else 'null'
                self.assertEqual(args[:3], ('cmd', 'locale', 'set-device-locale'))
                current[0] = args[-1]
                writes.append(args[-1])
                return ''

            with patch.object(locale, 'android', side_effect=android):
                for wanted in ['zh-Hans-CN', 'zh-Hans-CN', 'en-US']:
                    locale.sync(wanted, state)
                current[0] = 'ja-JP'
                locale.sync('zh-Hans-CN', state)
            self.assertEqual(writes, ['zh-Hans-CN', 'en-US'])
            self.assertEqual(current[0], 'ja-JP')

    def test_existing_selection_is_preserved_even_without_a_marker(self):
        with tempfile.TemporaryDirectory() as tmp:
            state = Path(tmp) / 'state'
            with patch.object(locale, 'android', side_effect=['en-US', 'en-US,fr-FR']):
                locale.sync('zh-Hans-CN', state)
            self.assertFalse(state.exists())

    def test_write_must_be_confirmed_before_marking_synced(self):
        with tempfile.TemporaryDirectory() as tmp:
            state = Path(tmp) / 'state'
            with patch.object(locale, 'android', side_effect=['en-US', 'null', '', 'en-US']):
                with self.assertRaises(RuntimeError):
                    locale.sync('zh-Hans-CN', state)
            self.assertFalse(state.exists())

    def test_refuse_other_transports_before_any_android_command(self):
        with patch.object(locale, 'run', return_value='10.177.0.2 dev usb0') as calls:
            with self.assertRaises(RuntimeError):
                locale.android('cmd', 'locale', 'get-device-locale')
            self.assertFalse(any('adb' in str(c) for c in calls.call_args_list))

    def test_only_the_droidloom_guest_can_receive_locale_changes(self):
        def fake(*cmd, **kwargs):
            if 'route' in cmd:
                return f'10.177.0.2 dev dlh{os.getuid()} src 10.177.0.1 uid {os.getuid()}'
            if 'systemctl' in cmd:
                return '4417'
            if 'ss' in cmd:
                return 'LISTEN 0 4096 127.0.0.1:5037 0.0.0.0:* users:(("adb",pid=4417,fd=9))'
            self.assertEqual(cmd[:7], ('adb', '-H', '127.0.0.1', '-P', '5037', '-s', '10.177.0.2:5555'))
            self.assertEqual(cmd[7:], ('shell', 'getprop', 'ro.product.name'))
            return 'other_android'

        with patch.object(locale, 'run', side_effect=fake):
            with self.assertRaises(RuntimeError):
                locale.android('cmd', 'locale', 'set-device-locale', 'zh-Hans-CN')

    def test_language_waits_for_the_cell_before_the_first_query(self):
        target = ('adb', '-H', '127.0.0.1', '-P', '5037', '-s', '10.177.0.2:5555')
        order = []

        def fake(*cmd, **options):
            if 'route' in cmd:
                return f'10.177.0.2 dev dlh{os.getuid()}'
            if cmd[0] == 'systemctl':
                return '4417'
            if cmd[0] == 'ss':
                return 'LISTEN 0 4096 127.0.0.1:5037 0.0.0.0:* users:(("adb",pid=4417,fd=9))'
            if cmd == (*target, 'wait-for-device'):
                self.assertGreater(options["timeout"], 0)
                self.assertLessEqual(options["timeout"], 45)
            elif cmd != ('droidloomctl', 'wait'):
                self.fail(f'Unexpected command {cmd}')
            order.append(cmd[-1])

        lines = []
        for i, choice in enumerate(['system', 'system', 'english']):
            document = json.dumps({'localization': {'locale': choice}})
            data = {'document': document, 'revision': i + 1}
            event = {'ok': True, 'result': data}
            lines.append(json.dumps(event).encode() + b'\n')
        with patch.dict(os.environ, {'DENIAL_SOCKET': '/run/test-denial.sock'}), \
                patch.object(locale, 'run', side_effect=fake), \
                patch.object(locale, 'messages_locale', return_value='zh_CN.UTF-8'), \
                patch.object(locale.socket, 'socket') as sock, \
                patch.object(locale, 'sync', side_effect=lambda choice, state: order.append(choice)):
            peer = sock.return_value.__enter__.return_value
            peer.makefile.return_value = io.BytesIO(b''.join(lines))
            with self.assertRaises(ConnectionError):
                locale.watch()
        self.assertEqual(order, ['wait', 'wait-for-device', 'zh-Hans-CN', 'en-US'])

    def test_a_foreign_adb_listener_cannot_receive_a_wait_or_a_query(self):
        answers = [f'10.177.0.2 dev dlh{os.getuid()}', '4417',
                   'LISTEN 0 4096 127.0.0.1:5037 0.0.0.0:* users:(("adb",pid=7788,fd=9))']
        with patch.object(locale, 'run', side_effect=answers) as calls:
            with self.assertRaises(RuntimeError):
                locale.android('cmd', 'locale', 'get-device-locale')
        self.assertEqual(calls.call_count, 3)

    def test_install_connects_the_two_optional_units(self):
        script = (BUILD.parent / '42-install-droidloom.sh').read_text()
        for file in ['sync_locale.py', 'armada-droidloom-locale.service',
                     '70-armada-locale.conf', '60-armada-media.conf']:
            self.assertIn(file, script)
        self.assertIn('Wants=armada-droidloom-locale.service',
                      (BUILD / '70-armada-locale.conf').read_text())
        self.assertIn('ExecStartPre=-/usr/sbin/modprobe system_heap',
                      (BUILD / '60-armada-media.conf').read_text())
        unit = (BUILD / 'armada-droidloom-locale.service').read_text()
        for value in ['After=droidloom.service', 'PartOf=droidloom.service denial-session.target',
                      'ConditionEnvironment=XDG_CURRENT_DESKTOP=Denial', 'ConditionEnvironment=DENIAL_SOCKET']:
            self.assertIn(value, unit)
        self.assertNotIn('WantedBy=graphical-session.target', unit)


if __name__ == '__main__':
    unittest.main()
