#!/usr/bin/env python3
import hashlib
import importlib.util
from pathlib import Path
import runpy
import tempfile
import unittest
import zipfile

ROOT = Path(__file__).resolve().parents[1]
BUILD = ROOT / 'build_files/install-armada-gaming.py'
SYSTEM = ROOT / 'system_files/usr'
BOOT = SYSTEM / 'libexec/armada/register-armada-gaming.py'


class GamingTest(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.work = Path(work.name)

    def test_registration(self):
        self.assertTrue(BOOT.is_file())
        import sys
        sys.path.insert(0, str(ROOT / 'decky/shared/armada-apps/py_modules'))
        register = runpy.run_path(str(BOOT))['register']
        home, root = self.work / 'home', self.work / 'image'
        tool = home / '.local/share/Steam/compatibilitytools.d/armada-proton'
        driver = home / '.local/share/armada/turnip/armada-turnip'
        for path in (tool, driver):
            (root / path.name).mkdir(parents=True)
        register(home, root)
        register(home, root)
        for path in (tool, driver):
            self.assertEqual(path.readlink(), root / path.name)
        tool.unlink()
        tool.mkdir()
        (tool / 'keep').touch()
        driver.unlink()
        driver.symlink_to('custom-target')
        register(home, root)
        self.assertTrue((tool / 'keep').is_file())
        self.assertEqual(driver.readlink(), Path('custom-target'))

    def test_build_validates_before_install(self):
        self.assertTrue(BUILD.is_file())
        spec = importlib.util.spec_from_file_location('gaming', BUILD)
        build = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(build)
        archive = self.work / 'armada-turnip.zip'
        with zipfile.ZipFile(archive, 'w') as content:
            content.writestr('armada-turnip/libvulkan_freedreno.so', b'Android')
        dest = self.work / 'output'
        dest.mkdir()
        with self.assertRaisesRegex(RuntimeError, 'SHA256'):
            build.install(archive, dest, 'armada-turnip', 'v1', '0' * 64)
        with self.assertRaisesRegex(RuntimeError, 'ARM64 Linux'):
            build.install(archive, dest, 'armada-turnip', 'v1', hashlib.sha256(archive.read_bytes()).hexdigest())
        self.assertFalse((dest / 'armada-turnip').exists())

    def test_image_hooks(self):
        self.assertIn('install-armada-gaming.py', (ROOT / 'build_files/30-install-steam-session.sh').read_text())
        for workflow in ('pr', 'build'):
            self.assertIn('steam fex-rootfs armada-proton', (ROOT / f'.github/workflows/{workflow}.yml').read_text())
        service = (SYSTEM / 'lib/systemd/system/armada-fixups.service').read_text()
        self.assertIn('runuser -u armada -- /usr/bin/python3 /usr/libexec/armada/register-armada-gaming.py', service)
        self.assertIn('After=run-armada-gaming.mount', service)
        self.assertIn('Options=bind,ro', (SYSTEM / 'lib/systemd/system/run-armada-gaming.mount').read_text())
        self.assertIn('/run/armada/gaming', (SYSTEM / 'libexec/armada/launch-steam').read_text())


if __name__ == '__main__':
    unittest.main()
