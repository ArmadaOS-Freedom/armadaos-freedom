#!/usr/bin/python3
import os
from pathlib import Path
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
BOARD = ROOT / 'devices/lenovo-tb324zc/denial/usr'
BUILD = ROOT / 'build_files'


class PreviewExtrasTest(unittest.TestCase):
    def test_native_game_session_does_not_inherit_the_previous_display(self):
        dropin = 'lib/systemd/user/gamescope-session-plus@steam.service.d/60-armada-wuji-native-display.conf'
        unit = (BOARD / dropin).read_text()
        directives = [line for line in unit.splitlines() if line and not line.startswith('#')]
        self.assertEqual(directives, ['[Service]', 'UnsetEnvironment=WAYLAND_DISPLAY'])
        self.assertIn(dropin, (BUILD / '41-install-denial-mobile.sh').read_text())

    def test_denial_releases_its_own_portal_settings_on_logout(self):
        name = 'armada-denial-environment.service'
        unit = (BOARD / 'lib/systemd/user' / name).read_text().splitlines()
        for directive in ('PartOf=denial-session.target', 'After=denial-session.target',
                          'WantedBy=denial-session.target', 'RemainAfterExit=yes',
                          'ConditionEnvironment=XDG_CURRENT_DESKTOP=Denial',
                          'ConditionEnvironment=DENIAL_SOCKET'):
            self.assertIn(directive, unit)
        self.assertEqual([line for line in unit if line.startswith('ExecStop=')], [
            'ExecStop=/usr/bin/systemctl --user unset-environment '
            'QT_QPA_PLATFORMTHEME=xdgdesktopportal DENIAL_SOCKET=%t/denial/control.sock'])
        installer = (BUILD / '41-install-denial-mobile.sh').read_text()
        self.assertIn('lib/systemd/user/' + name, installer)
        self.assertTrue(any(line.startswith('systemctl --global enable ') and name in line.split()
                            for line in installer.splitlines()))

    def test_pinyin_has_a_separate_profile_and_preserves_user_choices(self):
        with tempfile.TemporaryDirectory() as work:
            home = Path(work)
            engine = home / 'fcitx5'
            engine.write_text('#!/bin/sh\nprintf "%s\\n" "$@"\n')
            engine.chmod(0o755)
            legacy = home / '.config/fcitx5/profile'
            legacy.parent.mkdir(parents=True)
            legacy.write_text('existing desktop profile\n')
            config = home / 'denial-config'
            env = {**os.environ, 'HOME': work, 'XDG_CONFIG_HOME': str(config),
                   'PATH': work + ':' + os.environ['PATH']}
            launch = ['bash', str(BOARD / 'libexec/armada/armada-denial-ime')]
            self.assertEqual(subprocess.check_output(launch, env=env, text=True), '-D\n')
            profile = config / 'fcitx5/profile'
            text = profile.read_text()
            self.assertIn('DefaultIM=pinyin', text)
            self.assertIn('Name=keyboard-us', text)
            self.assertIn('Name=pinyin', text)
            self.assertEqual(profile.stat().st_mode & 0o777, 0o600)
            profile.write_text('edited Denial profile\n')
            subprocess.run(launch, env=env, check=True, stdout=subprocess.DEVNULL)
            self.assertEqual(profile.read_text(), 'edited Denial profile\n')
            self.assertEqual(legacy.read_text(), 'existing desktop profile\n')

    def test_fcitx_dbus_activation_has_no_shell_fallback_in_other_sessions(self):
        descriptor = BOARD / 'share/dbus-1/services/org.fcitx.Fcitx5.service'
        self.assertEqual(descriptor.read_text().splitlines(), [
            '[D-BUS Service]', 'Name=org.fcitx.Fcitx5', 'Exec=/usr/bin/false',
            'SystemdService=armada-denial-ime.service',
        ])
        unit = (BOARD / 'lib/systemd/user/armada-denial-ime.service').read_text()
        self.assertIn('Requisite=denial-session.target\n', unit)
        self.assertIn('After=denial-session.target\n', unit)
        self.assertIn('ConditionEnvironment=DENIAL_SOCKET\n', unit)


if __name__ == '__main__':
    unittest.main()
