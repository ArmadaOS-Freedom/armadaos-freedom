# SPDX-License-Identifier: GPL-2.0-or-later
# Copyright 2026 danyi and the armadaos-freedom contributors
import base64
import hashlib
import json
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'build_files'), str(ROOT / 'tests')]

import test_update_package_builder as fixtures
import verify_wuji_package as verifier
from updates import signature

MODELS = ('TB322FC', 'TB323FU', 'TB710FU', 'TB324ZC')
MODEL = 'TB324ZC'
VERSION = '2026.04.0'
CHECKSUM = 'd' * 64
POINTER = f'/ostree/boot.1/default/{CHECKSUM}/0'
DEPLOYMENT = f'default/{fixtures.COMMIT}.0'
STATIC = ('quiet ufshcd_core.use_mcq_mode=0 clk_ignore_unused pd_ignore_unused '
          'regulator_ignore_unused')
NORMAL = f'root=UUID=root boot=UUID=boot ostree={POINTER} armada.deployment={DEPLOYMENT} {STATIC}'
DIAGNOSTIC = NORMAL + ' rd.break=pre-mount'


class WujiPackageTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.work = Path(tmp.name)
        self.seed = {
            'kernel.img': b'shared-kernel-image',
            'initramfs.img': b'shared-initramfs-image',
            'binding.bin': verifier.encode_binding(POINTER, DEPLOYMENT),
            f'{MODEL}/board.dtb': b'disk-tree',
            f'{MODEL}/manifest.sig': b'test-der',
        }
        self.props = {
            f'dtb-normal-{MODEL}'.encode(): {'bootargs': NORMAL, 'armada,boot-stage': 'os'},
            f'dtb-diagnostic-{MODEL}'.encode(): {'bootargs': DIAGNOSTIC, 'armada,boot-stage': 'maintenance'},
            b'disk-tree': {'bootargs': STATIC, 'armada,boot-stage': 'os',
                           'armada,release-commit': fixtures.COMMIT},
        }
        self.prepare()

    def prepare(self, board=4):
        def configure(bundle, docs, members):
            bundle['offlineUpgrade'] = True
            capsules = bundle['armadaBootCapsules'] = {}
            for number, model in enumerate(MODELS, 1):
                dtb = self.seed[f'{MODEL}/board.dtb'] if model == MODEL else model.encode()
                blobs = (self.seed['kernel.img'], self.seed['initramfs.img'], dtb)
                record = struct.pack('<8sII3Q32s32s32s24x', b'ARMBTV1\0', 1,
                                     board if model == MODEL else number, *map(len, blobs),
                                     *(hashlib.sha256(b).digest() for b in blobs))
                if model == MODEL:
                    self.record = self.seed[f'{MODEL}/manifest.bin'] = record
                capsules[model] = {name: base64.b64encode(data).decode() for name, data in
                                   [('manifest.bin', record), ('manifest.sig', b'test-der'), ('board.dtb', dtb)]}
                docs[model]['bootRecipe'] = {'linuxBootSource': 'armada-boot-v1'}
            doc = docs[MODEL]
            doc['deployment']['bootChecksum'] = CHECKSUM
            doc['bootRecipe'] = {'linuxBootSource': 'armada-boot-v1', 'rootUuid': 'root',
                                 'bootUuid': 'boot', 'normalBootArgs': NORMAL,
                                 'diagnosticBootArgs': DIAGNOSTIC}
            for item in doc['artifacts']:
                if item['role'].endswith('-raw'):
                    item['fsUuid'] = item['role'].split('-')[1]

        out = self.work / str(board)
        out.mkdir()
        self.archive = fixtures.UpdatePackageBuilderTests()._make_bundle(out, MODELS, mutate=configure)
        parts, _ = fixtures._split_to_manifest(self.archive, out / 'descriptor', 2048)
        self.package = fixtures.build_descriptor(self.archive, release_id=VERSION, parts_manifest=parts,
                                                 enable_offline_upgrade=True)
        self.descriptor = parts.parent / 'update.json'
        Path(str(self.descriptor) + '.sig').write_bytes(b'descriptor-signature')

    def verify(self):
        self.descriptor.write_text(json.dumps(self.package), encoding='utf-8')

        def dump(image, seed):
            self.assertEqual(image.read_bytes(), b'boot-filesystem-payload-' * 12)
            (seed / MODEL).mkdir(parents=True)
            for name, data in self.seed.items():
                (seed / name).write_bytes(data)

        def fdtget(command, text):
            props = self.props[command[3].read_bytes()]
            return ('internal' if command[-1] == 'armada,root-medium' else props[command[-1]]) + '\n'

        hardware = mock.Mock()
        with mock.patch.object(signature, 'verify_document') as signed, \
                mock.patch.object(verifier, 'read_seed', dump), \
                mock.patch.dict(sys.modules, wuji_dvt2=mock.Mock(verify_dtb=hardware)), \
                mock.patch.object(verifier.subprocess, 'check_output', fdtget):
            verifier.verify_package(self.descriptor, self.archive, fixtures.REV, fixtures.DIGEST, VERSION)
        key = ROOT / 'system_files/etc/pki/containers/armadaos-freedom.pub'
        self.assertEqual(signed.call_args_list, [
            mock.call(self.descriptor.read_bytes(), b'descriptor-signature', trusted_key=key),
            mock.call(self.record, base64.b64encode(b'test-der'), trusted_key=key)])
        self.assertEqual([call.args[0].name for call in hardware.call_args_list],
                         ['normal.dtb', 'diagnostic.dtb', 'board.dtb'])

    def test_signed_universal_package(self):
        self.verify()

    def test_descriptor_cli_will_not_emit_unverified_boot_media(self):
        output = self.work / 'unsigned.json'
        parts = self.descriptor.parent / (self.archive.name + '.parts.json')
        args = [sys.executable, '-B', ROOT / 'build_files/make-universal-update-descriptor.py',
                'make', '--archive', self.archive, '--parts-manifest', parts,
                '--release-id', VERSION, '--offline-upgrade', '--output', output,
                '--verify-universal-boot', fixtures.REV, fixtures.DIGEST]
        # Real descriptor, parts and ZIP, but the fixture DTBs are not valid FDTs.
        result = subprocess.run(args, capture_output=True, text=True, timeout=30)
        self.assertNotEqual(0, result.returncode)
        self.assertIn('fdtget', result.stderr)
        self.assertFalse(output.exists())
        result = subprocess.run([*args[:-1], fixtures.ALT_DIGEST], capture_output=True,
                                text=True, timeout=30)
        self.assertNotEqual(0, result.returncode)
        self.assertIn('unexpected descriptor ociDigest', result.stderr)
        self.assertFalse(output.exists())

    def test_wuji_upgrade_must_be_denied(self):
        with mock.patch.object(verifier.package_contract, 'require_operation'), \
                self.assertRaisesRegex(ValueError, 'must not allow offline-upgrade'):
            self.verify()

    def test_identity(self):
        for key, value in [('operations', ['install']), ('operations', ['offline-upgrade']),
                           ('supportedModels', [MODEL]), ('supportedModels', list(MODELS[:-1])),
                           ('armadaBootCapsules', {MODEL: self.package['armadaBootCapsules'][MODEL]}),
                           ('sourceRevision', fixtures.ALT_REV), ('ociDigest', fixtures.ALT_DIGEST),
                           ('version', 'other'), ('armadaBootCapsules', {})]:
            with self.subTest(key=key), self.assertRaises(ValueError):
                verifier.check_identity({**self.package, key: value}, fixtures.REV, fixtures.DIGEST, VERSION)

    def test_bundle_must_match_descriptor(self):
        for field in ('modelManifests', 'armadaBootCapsules'):
            values = self.package[field]
            other = MODELS[0]
            with self.subTest(field=field), mock.patch.dict(values, {MODEL: values[other], other: values[MODEL]}), \
                    self.assertRaisesRegex(ValueError, 'bundle'):
                self.verify()

    def test_corrupt_part_and_archive(self):
        for path in (self.descriptor.parent / self.package['parts'][-1]['fileName'], self.archive):
            original = path.read_bytes()
            path.write_bytes(original[:-1])
            with self.subTest(path=path), self.assertRaises(ValueError):
                self.verify()
            path.write_bytes(original)

    def test_expanded_root_hash(self):
        root = next(item for item in self.package['files'] if item['role'] == 'linux-root')
        root['expandedSha256'] = '0' * 64
        with self.assertRaisesRegex(ValueError, 'expanded'):
            self.verify()

    def test_actual_dtb_properties(self):
        for tree, props in self.props.items():
            for prop in list(props):
                with self.subTest(tree=tree, prop=prop), mock.patch.dict(props, {prop: ''}), \
                        self.assertRaisesRegex(ValueError, prop):
                    self.verify()

    def test_console_only_recipe_rejected_even_if_diagnostic_agrees(self):
        normal = NORMAL + ' systemd.unit=multi-user.target'
        with self.assertRaisesRegex(ValueError, 'boot arguments'):
            verifier.boot_parameters({'normalBootArgs': normal,
                                      'diagnosticBootArgs': normal + ' rd.break=pre-mount'}, {})

    @unittest.skipUnless(shutil.which('mke2fs') and shutil.which('debugfs'), 'requires e2fsprogs')
    def test_debugfs_seed_layout(self):
        boot = self.work / 'boot'
        seed = boot / 'armada/seed'
        (seed / MODEL).mkdir(parents=True)
        (seed.parent / 'boot').symlink_to('seed')
        for name, data in self.seed.items():
            (seed / name).write_bytes(data)
        image = self.work / 'boot.ext4'
        subprocess.run(['mke2fs', '-q', '-t', 'ext4', '-d', boot, '-F', image, '8M'], check=True)
        dest = self.work / 'dump'
        verifier.read_seed(image, dest)
        for name, data in self.seed.items():
            self.assertEqual((dest / name).read_bytes(), data)

    def test_inactive_seed(self):
        with mock.patch.object(verifier.subprocess, 'check_output', return_value='Fast link dest: "other"\n'), \
                self.assertRaisesRegex(ValueError, 'active link'):
            verifier.read_seed(self.work / 'boot.ext4', self.work / 'seed')

    def test_wrong_board(self):
        self.prepare(board=3)
        with self.assertRaisesRegex(ValueError, 'board mismatch'):
            self.verify()

    def test_seed_corruption(self):
        for name, data in list(self.seed.items()):
            with self.subTest(name=name), mock.patch.dict(self.seed, {name: data[::-1]}), \
                    self.assertRaises(ValueError):
                self.verify()


if __name__ == '__main__':
    unittest.main()
