#!/usr/bin/env python3
import importlib.machinery
import importlib.util
import pathlib
import stat
import tempfile
import unittest
from unittest import mock

import vdf


FIXUPS = pathlib.Path(__file__).resolve().parents[1] / "system_files/usr/libexec/armada/armada-fixups"
LOADER = importlib.machinery.SourceFileLoader("armada_fixups", str(FIXUPS))
fixups = importlib.util.module_from_spec(importlib.util.spec_from_loader(LOADER.name, LOADER))
LOADER.exec_module(fixups)

SYSTEM_ID = "proton-cachyos-11.0-arm64"
OLD_ID = "proton-cachyos-11.0-20261005-slr-arm64"
NEW_CUSTOM_ID = "proton-cachyos-11.0-20261204-slr-arm64"


def mapping(tool, priority="250"):
    return {"name": tool, "config": "", "priority": priority}


class SteamCachyOSMigrationTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = pathlib.Path(temp.name)
        self.steam = self.home / ".local/share/Steam"
        self.config = self.steam / "config/config.vdf"
        self.config.parent.mkdir(parents=True)
        self.alias = self.home / ".steam/root"
        self.alias.parent.mkdir()
        self.alias.symlink_to(self.steam, target_is_directory=True)
        self.configs = (self.config, self.alias / "config/config.vdf")

    def migrate(self):
        with mock.patch.multiple(fixups, HOME_DIR=self.home, STEAM_CONFIGS=self.configs,
                                 SYSTEM_TOOL_PATH=self.home / "system-tools"):
            fixups.main(["--migrate-bundled-proton"])

    def seed(self, mappings):
        self.document = {"InstallConfigStore": {"Software": {"Valve": {"Steam": {
            "CompatToolMapping": mappings,
            "LaunchOptions": SYSTEM_ID,
            "Prefs": {"name": OLD_ID, "text": 'braces { and a "quote"'},
        }}}}}
        self.config.write_text(vdf.dumps(self.document, pretty=True), encoding="utf-8")
        self.config.chmod(0o640)

    def read_steam(self):
        return vdf.loads(self.config.read_text(encoding="utf-8"))["InstallConfigStore"]["Software"]["Valve"]["Steam"]

    def install_custom(self, directory, tool_id):
        target = self.steam / "compatibilitytools.d" / directory
        target.mkdir(parents=True)
        manifest = {"compatibilitytools": {"compat_tools": {tool_id: {"install_path": "."}}}}
        (target / "compatibilitytool.vdf").write_text(vdf.dumps(manifest, pretty=True), encoding="utf-8")
        return target

    def test_upgrade_releases_only_stale_pins_to_steam(self):
        self.install_custom("my-cachyos", NEW_CUSTOM_ID)
        self.seed({"0": mapping(SYSTEM_ID, "75"), "10": mapping(SYSTEM_ID), "11": mapping(OLD_ID),
                   "12": mapping("armada-proton"), "13": mapping("proton_11-arm64"),
                   "14": mapping("SteamLinuxRuntime_sniper"), "15": mapping(NEW_CUSTOM_ID)})
        before = self.config.stat()
        self.migrate()

        steam = self.read_steam()
        self.assertEqual(steam["CompatToolMapping"], {
            "12": mapping("armada-proton"), "13": mapping("proton_11-arm64"),
            "14": mapping("SteamLinuxRuntime_sniper"), "15": mapping(NEW_CUSTOM_ID),
        })
        original = self.document["InstallConfigStore"]["Software"]["Valve"]["Steam"]
        self.assertEqual(steam["LaunchOptions"], original["LaunchOptions"])
        self.assertEqual(steam["Prefs"], original["Prefs"])
        after = self.config.stat()
        self.assertEqual((after.st_uid, after.st_gid), (before.st_uid, before.st_gid))
        self.assertEqual(stat.S_IMODE(after.st_mode), 0o640)
        self.assertTrue(self.alias.is_symlink())

        payload = self.install_custom("from-store", SYSTEM_ID)
        steam["CompatToolMapping"]["20"] = mapping(SYSTEM_ID)
        self.seed(steam["CompatToolMapping"])
        before = self.config.read_bytes()
        self.migrate()
        self.assertEqual(self.config.read_bytes(), before)
        self.assertTrue(payload.is_dir())

    def test_preserves_locally_installed_cachyos_and_other_global_default(self):
        self.install_custom("custom-stable", SYSTEM_ID)
        self.install_custom("custom-dated", OLD_ID)
        self.seed({"0": mapping("proton_11-arm64", "75"), "10": mapping(SYSTEM_ID), "11": mapping(OLD_ID)})
        before = self.config.read_bytes()
        self.migrate()
        self.assertEqual(self.config.read_bytes(), before)

    def test_missing_config_does_not_prevent_later_cleanup(self):
        self.migrate()
        self.assertFalse(self.config.exists())
        self.seed({"10": mapping(SYSTEM_ID)})
        self.migrate()
        self.assertEqual(self.read_steam()["CompatToolMapping"], {})

    def test_malformed_config_is_left_intact(self):
        text = f'"InstallConfigStore"\n{{\n"pin" "{OLD_ID}"\n'
        self.config.write_text(text, encoding="utf-8")
        self.migrate()
        self.assertEqual(self.config.read_text(encoding="utf-8"), text)


if __name__ == "__main__":
    unittest.main()
