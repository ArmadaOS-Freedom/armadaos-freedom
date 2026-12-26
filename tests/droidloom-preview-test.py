#!/usr/bin/python3
import os
from pathlib import Path
import subprocess
import tempfile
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

    def test_bundle_uses_a_fixed_read_only_context_directory(self):
        root = BUILD.parent
        container = (root / "Containerfile").read_text()
        self.assertIn("--mount=type=bind,source=build-inputs,target=/packages/droidloom,ro", container)
        self.assertTrue((root / "build-inputs/.gitignore").is_file())
        self.assertNotIn("COPY ${ARMADA_DROIDLOOM_RPMS}", container)

    def test_bundle_cannot_escape_the_input_directory(self):
        with tempfile.TemporaryDirectory() as tmp:
            rpm = Path(tmp) / 'rpm'
            rpm.write_text('#!/bin/sh\nif [ "$1" = -E ]; then echo "aarch64 44"; fi\n')
            rpm.chmod(0o755)
            env = {**os.environ, 'PATH': tmp + ':' + os.environ['PATH'],
                   'ARMADA_DENIAL_MOBILE': '1', 'ARMADA_DROIDLOOM': '1'}
            for source in ('/tmp/file.tar', 'build-inputs/../outside.tar', 'build-inputs/dir/file.tar'):
                with self.subTest(source=source):
                    out = subprocess.run(['bash', str(BUILD / '42-install-droidloom.sh')],
                                         env={**env, 'ARMADA_DROIDLOOM_RPMS': source},
                                         text=True, capture_output=True)
                    self.assertEqual(out.returncode, 2)
                    self.assertIn('Expected build-inputs/<bundle>.tar', out.stderr)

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
