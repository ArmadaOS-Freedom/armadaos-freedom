# SPDX-License-Identifier: GPL-2.0-or-later
# Copyright 2026 danyi and the armadaos-freedom contributors
"""Exercise the public DVT2 inputs and the checks that prevent a text-only package."""
import hashlib
import io
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
BUILD = ROOT / 'build_files'
sys.path.insert(0, str(BUILD))
import edl_boot_requirements as requirements
import wuji_dvt2 as wuji


class WujiDvt2Tests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def test_wuji_keeps_the_shared_kernel_release(self):
        kernel = ROOT / 'packages/kernel'
        fragments = [*(kernel / 'config').glob('tb*.config'),
                     *(kernel / 'overlays').glob('wuji-*/*/*.config')]
        for fragment in fragments:
            with self.subTest(fragment=fragment.name):
                self.assertNotRegex(fragment.read_text(encoding='utf-8'),
                                    r'(?m)^\s*CONFIG_LOCALVERSION=')
        # FAST=1 merges into the previous build's .config.
        base = kernel / 'config/armada-kernel.config.overrides'
        self.assertIn('CONFIG_LOCALVERSION="-freedom"', base.read_text(encoding='utf-8').splitlines())

    @unittest.skipUnless(shutil.which('bash'), 'requires Bash')
    def test_default_kernel_waits_for_all_tablets(self):
        queues = ('patches/7.4/common', 'patches/7.4/tb322fc',
                  'patches/7.4/tb323fu', 'patches/7.4/tb710fu',
                  'overlays/wuji-dvt2/7.4', 'overlays/wuji-dvt2-cellular/7.4')
        shutil.copyfile(ROOT / 'packages/kernel/BASE.env', self.root / 'BASE.env')
        for name in queues:
            (self.root / name).mkdir(parents=True)
        for missing in (*queues, None):
            with self.subTest(missing=missing):
                for name in queues:
                    (self.root / name / 'series').write_text('' if missing == name else 'p.patch\n')
                version = subprocess.check_output(
                    ['bash', '-ec', 'source ./BASE.env; echo "$VERSION"'],
                    cwd=self.root, text=True)
                self.assertEqual(version.strip(), '7.2.6' if missing else '7.4')

    @unittest.skipUnless(shutil.which('bash'), 'requires Bash')
    def test_overlay_selection_uses_whole_tokens(self):
        script = ROOT / 'packages/kernel/scripts/build-kernel.sh'
        config = script.read_text().split('# ---------- Host arch')[0]

        def select(overlays):
            return subprocess.run(
                ['bash', '-c', config + '\necho "$wuji_74 ${#OVERLAY_DIRS[@]}"', script],
                env=dict(KERNEL_VERSION='7.4', KERNEL_OVERLAYS=overlays,
                         KERNEL_HOST_CHECKS_ONLY='1'), capture_output=True, text=True)

        for sep in (' ', '\t', '\n'):
            with self.subTest(separator=sep):
                result = select(sep.join(('wuji-dvt2', 'wuji-dvt2-cellular', 'infinity')))
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(result.stdout.strip(), '1 3')
                orphan = select('infinity' + sep + 'wuji-dvt2-cellular')
                self.assertNotEqual(orphan.returncode, 0)
                self.assertIn('requires the wuji-dvt2 overlay', orphan.stderr)

    @unittest.skipUnless(shutil.which('fdtget'), 'requires device-tree-compiler')
    def test_panel_extract_matches_stock_sequences(self):
        overlay = ROOT / 'packages/kernel/overlays/wuji-dvt2'
        header = self.root / 'panel.h'
        subprocess.run([sys.executable, '-B', overlay / 'modules/extract_dvt2.py',
                        overlay / 'rm693a0-dvt2.dtb', header], check=True)
        self.assertEqual(hashlib.sha256(header.read_bytes()).hexdigest(),
                         'd80c8f4e03cf1d1e5d9487c9245aec64cc9e273534cbbe11ac0bf850ae550cb9')

    def test_public_firmware_and_deployed_bytes(self):
        fw = self.root / 'firmware'
        wuji.install_firmware(fw)
        self.assertEqual(sum(p.is_file() for p in fw.rglob('*')), 141)
        for name in ('amss.bin', 'board-2.bin', 'm3.bin', 'aux_ucode.bin', 'regdb.bin'):
            path = fw / 'ath12k/WCN7860/hw2.0' / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b'fixture')
        for model in ('TB323FU', 'TB324ZC'):
            (fw / f'qcom/kaanapali/LENOVO-{model}-tplg.bin').write_bytes(b'topology')
        wuji.verify_firmware(fw)
        for name in (f'{wuji.FIRMWARE}/modem.mdt', f'{wuji.FIRMWARE}/ipa_fws.mdt',
                     f'{wuji.FIRMWARE}/gen80200_zap.mbn', f'{wuji.AUDIO}/adsp.mdt',
                     f'{wuji.AUDIO}/aw882xx_acf.bin'):
            path = fw / name
            data = path.read_bytes()
            with self.subTest(name=name):
                path.write_bytes(b'corrupt')
                with self.assertRaisesRegex(ValueError, 'SHA-256 mismatch'):
                    wuji.verify_firmware(fw)
                path.write_bytes(data)
        (fw / wuji.FIRMWARE / 'modem_dtb.mdt').unlink()
        with self.assertRaises(FileNotFoundError):
            wuji.verify_firmware(fw)

    def test_wrong_archive_entries_and_checksums_stop_installation(self):
        def digest(data):
            return hashlib.sha256(data).hexdigest()

        bundle = self.root / 'bundle'
        bundle.mkdir()
        (bundle / 'wuji-audio-firmware.manifest').write_text(f'{digest(b"a")} 1 adsp.mdt\n')
        (bundle / 'modem.sha256').write_text(f'{digest(b"m")}  modem.mdt\n')
        (bundle / 'gen80200_zap.mbn').write_bytes(b'z')

        def archive(name, members):
            with tarfile.open(bundle / name, 'w:xz', preset=0) as out:
                for member, data in members:
                    item = tarfile.TarInfo(member)
                    if data is None:
                        item.type = tarfile.SYMTYPE
                        item.linkname = '../other'
                        out.addfile(item)
                    else:
                        item.size = len(data)
                        out.addfile(item, io.BytesIO(data))

        archive('modem.tar.xz', [('modem.mdt', b'm')])
        valid = ('adsp.mdt', b'a')
        with mock.patch.object(wuji, 'BUNDLE', bundle), mock.patch.object(wuji, 'HERE', bundle):
            for index, (members, error) in enumerate((
                    ([], 'incomplete'), ([valid, valid], 'unexpected'),
                    ([valid, ('../other', b'')], 'unexpected'), ([('adsp.mdt', None)], 'unexpected'),
                    ([('adsp.mdt', b'aa')], 'size'), ([('adsp.mdt', b'b')], 'SHA-256 mismatch'))):
                archive('audio.tar.xz', members)
                inputs = ('audio.tar.xz', 'modem.tar.xz', 'gen80200_zap.mbn')
                (bundle / 'SHA256SUMS').write_text(''.join(
                    f'{digest((bundle / name).read_bytes())}  {name}\n' for name in inputs))
                with self.subTest(members=members), self.assertRaisesRegex(ValueError, error):
                    wuji.install_firmware(self.root / str(index))
            (bundle / 'modem.tar.xz').write_bytes(b'bad archive')
            with self.assertRaisesRegex(ValueError, 'SHA-256 mismatch.*modem.tar.xz'):
                wuji.install_firmware(self.root / 'corrupt')
            (bundle / 'modem.tar.xz').unlink()
            with self.assertRaises(FileNotFoundError):
                wuji.install_firmware(self.root / 'missing')

    def test_legacy_conversion_preserves_all_profiles(self):
        helper = ROOT / 'devices/lenovo-tb324zc/boot/dvt2-edl-config.py'
        current = json.loads((BUILD / 'edl-devices.json').read_text())
        source = self.root / 'base.json'
        for legacy in (False, True):
            config = json.loads(json.dumps(current))
            profile = config['profiles']['TB324ZC']
            if legacy:
                profile['dtb'] = 'qcom/kaanapali-lenovo-wuji-storage.dtb'
                profile['extraArgs'].append('systemd.unit=multi-user.target')
                profile['bootRequirements'] = {}
            source.write_text(json.dumps(config))
            out = self.root / f'converted-{legacy}.json'
            subprocess.run([sys.executable, '-B', helper, source, out], check=True)
            self.assertEqual(json.loads(out.read_text()), current)
        current['profiles']['TB324ZC']['dtb'] = current['profiles']['TB323FU']['dtb']
        source.write_text(json.dumps(current))
        result = subprocess.run([sys.executable, '-B', helper, source, self.root / 'bad.json'],
                                capture_output=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse((self.root / 'bad.json').exists())

    def test_profile_must_not_revert_to_storage_or_text_mode(self):
        config = json.loads((BUILD / 'edl-devices.json').read_text())
        profile = config['profiles']['TB324ZC']
        path = self.root / 'usr/share/armada/update-boot/edl-devices.json'
        path.parent.mkdir(parents=True)
        for change in ({'dtb': 'qcom/kaanapali-lenovo-wuji-storage.dtb'},
                       {'extraArgs': ['systemd.unit=multi-user.target']}):
            with self.subTest(change=change), mock.patch.dict(profile, change):
                path.write_text(json.dumps(config))
                with self.assertRaisesRegex(ValueError, 'graphical DVT2'):
                    wuji.verify_deployment(self.root)

    def test_disabled_bus_or_leaf_fails_even_with_compatible_children(self):
        def fdtget(command, text):
            node, prop = command[-2:]
            if prop == 'compatible':
                return 'lenovo,wuji qcom,kaanapali' if node == '/' else wuji.NODES[node]
            if prop == 'bootargs':
                return 'quiet'
            return 'disabled' if node == disabled else 'okay'

        for disabled in (*wuji.NODES, wuji.TOUCH.rpartition('/')[0], '/soc@0/pcie@1c00000'):
            with self.subTest(node=disabled), mock.patch.object(wuji.subprocess, 'check_output', fdtget), \
                    self.assertRaisesRegex(ValueError, 'disabled Wuji node'):
                wuji.verify_dtb(self.root / 'board.dtb')

    def test_native_module_lookup_and_ipa_ordering(self):
        req = {'TB324ZC': {'earlyDrivers': ['wuji_gt9976n']}}
        rel = Path('usr/lib/modules/test/extra/wuji/wuji-gt9976n.ko')
        module = self.root / rel
        module.parent.mkdir(parents=True)
        module.write_bytes(b'module')
        requirements.verify_tree(self.root, 'test', req)
        module.unlink()
        with self.assertRaisesRegex(ValueError, 'driver .* missing'):
            requirements.verify_tree(self.root, 'test', req)

        def unpack(command, *, cwd, **kwargs):
            target = Path(cwd) / rel
            target.parent.mkdir(parents=True)
            target.write_bytes(b'module')
            (target.parent / 'ipa.ko.xz').write_bytes(b'early')

        image = self.root / 'initramfs.img'
        image.write_bytes(b'fixture')
        with mock.patch.object(requirements.subprocess, 'run', unpack), \
                self.assertRaisesRegex(ValueError, 'IPA must load after'):
            requirements.verify_initramfs(image, 'test', req)

    def test_graphical_target_is_required(self):
        system = self.root / 'etc/systemd/system'
        system.mkdir(parents=True)
        (system / 'default.target').symlink_to('/usr/lib/systemd/system/multi-user.target')
        with self.assertRaisesRegex(ValueError, 'default.target'):
            wuji.verify_services(self.root)


if __name__ == '__main__':
    unittest.main()
