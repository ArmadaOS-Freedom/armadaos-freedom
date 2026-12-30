# SPDX-License-Identifier: GPL-2.0-or-later
# Copyright 2026 danyi and the armadaos-freedom contributors
import hashlib
import importlib.util
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
BUILD = ROOT / 'build_files'
SPEC = importlib.util.spec_from_file_location('verify_denial', BUILD / 'verify_denial.py')
denial = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(denial)

LAUNCHER = '''readonly DENIALD="$launcher_bin/deniald"
seed() {
  install -m 600 -- "$source" "$state_temp"
}
denial_args=(--wayland)
DENIAL_RESTART_STATUS=75
while true; do
  denial_status=0
  "$DENIALD" "${denial_args[@]}" "$@" || denial_status=$?
  [[ "$denial_status" == "$DENIAL_RESTART_STATUS" ]] || break
done
'''


class DenialPackagingTest(unittest.TestCase):
    def test_wuji_panel_defaults(self):
        profile = ROOT / 'devices/lenovo-tb324zc/denial/usr/share/armada/denial/outputs.conf'
        settings = profile.read_text().splitlines()
        self.assertIn('mode=DSI-1,1600,2560,165000', settings)
        self.assertIn('transform=DSI-1,270', settings)
        self.assertIn('scale=DSI-1,1.75', settings)

    def test_clean_checkout_and_both_image_jobs(self):
        denial.verify_input(ROOT / 'denial-inputs')
        for workflow in ('build.yml', 'pr.yml'):
            text = (ROOT / '.github/workflows' / workflow).read_text()
            with self.subTest(workflow=workflow):
                args = text.split('- name: Build container image', 1)[1].split('extra-args:', 1)[0]
                self.assertIn('./Containerfile', args)
                self.assertNotIn('ARMADA_DENIAL_MOBILE=', args)
        self.assertIn('ARG ARMADA_DENIAL_MOBILE=1', (ROOT / 'Containerfile').read_text())
        self.assertIn('denial="${ARMADA_DENIAL_MOBILE:-1}"', (ROOT / 'Justfile').read_text())
        build = (BUILD / 'build.sh').read_text()
        self.assertIn('verify_denial.py --runtime', build)
        self.assertIn('run_step bash ./41-install-denial-mobile.sh', build)
        install = (BUILD / '41-install-denial-mobile.sh').read_text()
        self.assertLess(install.index('--input /packages/denial'), install.index('dnf5 -y'))
        raw = (BUILD / 'make-edl-raw-package.py').read_text()
        self.assertLess(raw.index('denial.verify_deployment(deployment)'), raw.index('        _write_deployment_markers('))

    def test_wuji_mobile_power_defaults_ship_in_the_session_directory(self):
        relative = 'share/armada/denial/xdg/denial/settings.json'
        settings = ROOT / 'devices/lenovo-tb324zc/denial/usr' / relative
        self.assertIn(relative, (BUILD / '41-install-denial-mobile.sh').read_text())
        self.assertEqual(json.loads(settings.read_text()), {
            'power': {'idleDpmsTimeoutSeconds': 180, 'idleLockEnabled': False},
        })

    def test_chunkah_reads_v4_and_v6_sizes_only_in_query_format(self):
        recipe = (ROOT / 'Containerfile').read_text().split('FROM ${CHUNKAH_IMAGE} AS chunkah')
        self.assertNotIn('chunkah-rpm', recipe[0])
        self.assertIn('COPY --chmod=0755 build_files/chunkah-rpm /usr/local/bin/rpm', recipe[1])
        self.assertIn('PATH="/usr/local/bin:$PATH" chunkah build', recipe[1])
        script = (BUILD / 'chunkah-rpm').read_text().replace('exec /usr/bin/rpm', "printf '%s\\n'")
        fmt = '%{NAME} %{SIZE} [%{FILENAMES} %{FILESIZES}] %{LONGSIZE}'
        args = ['--root', '/a path/%{SIZE}', '--dbpath', '/usr/lib/sysimage/rpm', '-qa', '--queryformat', fmt]
        result = subprocess.check_output(['bash', '-c', script, 'rpm', *args], text=True)
        self.assertEqual(result.splitlines(), args[:-1] + [
            '%{NAME} %{LONGSIZE} [%{FILENAMES} %{LONGFILESIZES}] %{LONGSIZE}'])

    def test_missing_corrupt_and_symlinked_input(self):
        with tempfile.TemporaryDirectory() as work:
            directory = Path(work)
            with self.assertRaises(ValueError):
                denial.verify_input(directory)
            rpm = directory / denial.RPM
            rpm.write_bytes(b'broken')
            with self.assertRaisesRegex(ValueError, 'SHA-256'):
                denial.verify_input(directory)
            rpm.unlink()
            rpm.symlink_to(ROOT / 'denial-inputs' / denial.RPM)
            with self.assertRaises(ValueError):
                denial.verify_input(directory)

    def test_executes_fixed_binary_not_an_environment_path(self):
        with tempfile.TemporaryDirectory() as work:
            tmp = Path(work)
            for name in ('deniald', 'deniald-wuji', 'other'):
                f = tmp / name
                f.write_text(f'#!/bin/sh\necho {name}\n')
                f.chmod(0o755)
            with mock.patch.object(denial, 'COMPOSITOR', str(tmp / 'deniald-wuji')):
                output = subprocess.check_output(['bash', '-c', denial.launcher_text(LAUNCHER)],
                                                 text=True, env={'launcher_bin': work,
                                                                'DENIAL_COMPOSITOR_BINARY': str(tmp / 'other')})
            self.assertEqual(output.strip(), 'deniald-wuji')
            with self.assertRaises(ValueError):
                denial.launcher_text(LAUNCHER.replace('"$DENIALD"', 'other'))

    def test_restart_checks_current_lock_instead_of_reusing_login_flags(self):
        with tempfile.TemporaryDirectory() as work:
            tmp = Path(work)
            compositor = tmp / 'deniald'
            compositor.write_text('#!/bin/bash\necho "$*"\n'
                                  'if [[ ! -e "$stamp" ]]; then touch "$stamp"; exit 75; fi\n')
            compositor.chmod(0o755)
            check = tmp / 'libexec/armada/armada-denial-session'
            check.parent.mkdir(parents=True)
            check.write_text('#!/bin/bash\n[[ "$*" == --check-restart && $allowed == yes ]]\n')
            check.chmod(0o755)
            with mock.patch.object(denial, 'COMPOSITOR', str(compositor)):
                script = denial.launcher_text(LAUNCHER)
            for initial, allowed in ((True, 'yes'), (False, 'yes'), (True, 'no'), (False, 'no')):
                with self.subTest(initial=initial, allowed=allowed):
                    args = ['--start-locked'] if initial else []
                    output = subprocess.check_output(
                        ['bash', '-eu', '-c', script, 'launcher', *args, '--extra'], text=True,
                        env={'launcher_bin': work, 'package_prefix': work, 'allowed': allowed,
                             'stamp': str(tmp / f'{initial}-{allowed}')}, timeout=5)
                    again = [] if allowed == 'yes' else ['--start-locked']
                    self.assertEqual(output.splitlines(), [
                        ' '.join(['--wayland', *flags, '--extra']) for flags in (args, again)])
            with self.assertRaises(ValueError):
                denial.launcher_text(LAUNCHER.replace('|| break', '|| exit 0'))

    def test_new_board_defaults_preserve_custom_display_settings(self):
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            board, admin, state, snapshot, result = [root / name for name in
                                                     ('board', 'admin', 'state', 'snapshot', 'result')]
            original = 'mode=DSI-1,1600,2560,120000\nscale=DSI-1,1.75\n'
            new = original.replace('120000', '165000')
            custom = new.replace('1.75', '1.5')
            board.write_text(new)
            admin.write_text(new)
            snapshot.write_text(original)
            with mock.patch.object(denial, 'OUTPUT_CONFIG', str(board)):
                script = denial.launcher_text(LAUNCHER).split('denial_args=', 1)[0] + 'seed\n'
            for config, current, expected in ((board, None, new), (board, original, new),
                                              (board, custom, custom), (admin, custom, new)):
                with self.subTest(config=config.name, current=current):
                    if current is not None:
                        state.write_text(current)
                    subprocess.run(['bash', '-eu', '-c', script], check=True, env={
                        'launcher_bin': work, 'source': str(config), 'target': str(state),
                        'snapshot': str(snapshot), 'state_temp': str(result)})
                    self.assertEqual(result.read_text(), expected)

    def test_pinned_release_assets_match_the_companion_requirements(self):
        script = (BUILD / '41-install-denial-mobile.sh').read_text()
        fetch = script.split('cd "$work"\n', 1)[1].split('sha256sum --check', 1)[0]
        stub = 'install() { :; }\ncurl() { echo "${!#}"; }\n'
        urls = subprocess.check_output(['/bin/bash', '-eu', '-c', stub + fetch],
                                       env={'PATH': '/nonexistent', 'wuji': denial.RPM}, text=True).splitlines()
        evr = denial.PACKAGES['denial'].removesuffix('.aarch64')
        tag = evr.rsplit('-', 1)[0]
        release = f'https://github.com/denialwm/denial/releases/download/v{tag}'
        self.assertEqual(urls[:2], [f'{release}/{name}-{evr}.aarch64.rpm'
                                    for name in ('denial', 'denial-flutter-engine')])
        spec = (BUILD / 'denial-wuji/armada-denial-wuji.spec').read_text()
        requires = [line.split() for line in spec.splitlines() if line.startswith('Requires:')]
        for name in ('denial', 'denial-flutter-engine'):
            version = denial.PACKAGES[name].removesuffix('.aarch64')
            self.assertIn(['Requires:', name, '=', version], requires)

    def test_wuji_compositor_keeps_the_name_required_by_denial_protect(self):
        binary = Path(denial.COMPOSITOR)
        self.assertEqual(binary.name, 'deniald')
        self.assertNotEqual(binary, Path('/usr/bin/deniald'))
        self.assertIn(str(binary.relative_to('/usr')), denial.DIGESTS)
        session = ROOT / 'devices/lenovo-tb324zc/denial/usr/libexec/armada/armada-denial-session'
        self.assertIn(f'"ARMADA_DENIAL_COMPOSITOR", "{binary}"', session.read_text())

    def test_wuji_companion_has_an_independent_release(self):
        package = subprocess.check_output([
            'python3', '-B', str(BUILD / 'verify_denial.py'), '--input', str(ROOT / 'denial-inputs'),
        ], text=True).strip()
        self.assertEqual(package, f"armada-denial-wuji-{denial.PACKAGES['armada-denial-wuji']}.rpm")
        self.assertIn(f'!denial-inputs/{package}', (ROOT / '.dockerignore').read_text().splitlines())
        self.assertIn(f'!{package}', (ROOT / 'denial-inputs/.gitignore').read_text().splitlines())

    def test_all_deployment_pins_and_exec_bits_are_required(self):
        with tempfile.TemporaryDirectory() as work:
            usr = Path(work) / 'usr'
            fixture = b'ELF fixture'
            digest = hashlib.sha256(fixture).hexdigest()
            pins = {relative: digest for relative in denial.DIGESTS}
            for relative in pins:
                f = usr / relative
                f.parent.mkdir(parents=True, exist_ok=True)
                f.write_bytes(fixture)
            with mock.patch.object(denial, 'DIGESTS', pins):
                for relative in ('lib/denial/flutter/lib/libflutter_engine.so', denial.COMPOSITOR_REL):
                    file = usr / relative
                    file.unlink()
                    with self.assertRaisesRegex(ValueError, file.name):
                        denial.verify_deployment(Path(work))
                    file.write_bytes(fixture)
                (usr / denial.LAUNCHER).write_bytes(fixture)
                with self.assertRaisesRegex(ValueError, 'non-executable'):
                    denial.verify_deployment(Path(work))


if __name__ == '__main__':
    unittest.main()
