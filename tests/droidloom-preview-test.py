#!/usr/bin/python3
import os
from pathlib import Path
import subprocess
import unittest


BUILD = Path(__file__).resolve().parents[1] / 'build_files'


class DroidLoomPreviewTest(unittest.TestCase):
    def test_mobile_runtime_follows_the_active_denial_session(self):
        config = BUILD / 'droidloom'
        for name in ('denial-session.conf', 'denial-socket.conf'):
            with self.subTest(name=name):
                directives = (config / name).read_text().splitlines()
                self.assertIn('PartOf=denial-session.target', directives)
                self.assertIn('ConditionEnvironment=XDG_CURRENT_DESKTOP=Denial', directives)
                self.assertIn('ConditionEnvironment=DENIAL_SOCKET', directives)
        mobile = (config / 'denial-mobile.conf').read_text().splitlines()
        self.assertIn('ExecCondition=/usr/libexec/armada/armada-denial-session --available', mobile)
        self.assertIn('Environment=DROIDLOOM_MODE=mobile', mobile)

    def test_launcher_is_opt_in_and_only_visible_in_denial(self):
        launcher = (BUILD / 'droidloom/armada-denial-android.desktop').read_text().splitlines()
        self.assertIn('OnlyShowIn=Denial;', launcher)
        self.assertIn('TryExec=droidloomctl', launcher)
        self.assertIn('Exec=droidloomctl start --mode mobile', launcher)

    def test_droidloom_is_not_silently_enabled_or_allowed_without_denial(self):
        script = ['bash', str(BUILD / '42-install-droidloom.sh')]
        for denial, droidloom, exit_status in [('0', '0', 0), ('0', '1', 2), ('1', 'mistyped', 2)]:
            with self.subTest(denial=denial, droidloom=droidloom):
                out = subprocess.run(script, env={**os.environ, 'ARMADA_DENIAL_MOBILE': denial,
                                                   'ARMADA_DROIDLOOM': droidloom},
                                     text=True, capture_output=True)
                self.assertEqual(out.returncode, exit_status, out.stderr)


if __name__ == '__main__':
    unittest.main()
