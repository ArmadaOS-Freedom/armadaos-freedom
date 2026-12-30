# SPDX-License-Identifier: GPL-2.0-or-later
# Copyright 2026 danyi and the armadaos-freedom contributors
import hashlib
import importlib.util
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


class DenialPackagingTest(unittest.TestCase):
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
            source = ('readonly DENIALD="$launcher_bin/deniald"\n'
                      'denial_args=(--wayland)\n"$DENIALD" "${denial_args[@]}"\n')
            with mock.patch.object(denial, 'COMPOSITOR', str(tmp / 'deniald-wuji')):
                output = subprocess.check_output(['bash', '-c', denial.launcher_text(source)],
                                                 text=True, env={'launcher_bin': work,
                                                                'DENIAL_COMPOSITOR_BINARY': str(tmp / 'other')})
            self.assertEqual(output.strip(), 'deniald-wuji')
            with self.assertRaises(ValueError):
                denial.launcher_text(source.replace('"$DENIALD"', 'other'))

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
                for relative in ('lib/denial/flutter/lib/libflutter_engine.so', 'libexec/armada/deniald-wuji'):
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
