#!/usr/bin/env python3
import importlib.machinery
import importlib.util
import os
import pathlib
import stat
import subprocess
import sys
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

    def test_first_boot_without_config_does_not_scan_new_bindings_later(self):
        self.migrate()
        self.assertFalse(self.config.exists())
        self.seed({"10": mapping(SYSTEM_ID)})
        original = self.config.read_bytes()
        self.migrate()
        self.assertEqual(self.config.read_bytes(), original)

    def test_reboot_after_uninstall_keeps_a_later_store_binding(self):
        payload = self.install_custom("from-store", SYSTEM_ID)
        self.seed({"10": mapping(SYSTEM_ID), "11": mapping(OLD_ID)})
        self.migrate()
        self.assertEqual(self.read_steam()["CompatToolMapping"], {"10": mapping(SYSTEM_ID)})
        (payload / "compatibilitytool.vdf").unlink()
        self.seed({"10": mapping(SYSTEM_ID), "12": mapping(SYSTEM_ID)})
        original = self.config.read_bytes()
        self.migrate()
        self.assertEqual(self.config.read_bytes(), original)

    def test_nonregular_steam_files_do_not_block_or_erase_bindings(self):
        self.seed({"10": mapping(SYSTEM_ID)})
        fifo = self.install_custom("unreadable", SYSTEM_ID) / "compatibilitytool.vdf"
        fifo.unlink()
        os.mkfifo(fifo)
        before = self.config.read_bytes()
        self.configs = (fifo, *self.configs)
        # Start a process so a blocking read fails this test instead of hanging the suite.
        subprocess.run([sys.executable, "-c", '''
import pathlib, runpy, sys
home = pathlib.Path(sys.argv[2])
migrate = runpy.run_path(sys.argv[1])["migrate_bundled_proton"]
migrate.__globals__.update(HOME_DIR=home, SYSTEM_TOOL_PATH=home / "system-tools",
                           STEAM_CONFIGS=tuple(map(pathlib.Path, sys.argv[3:])))
migrate()
''', str(FIXUPS), str(self.home), *(str(path) for path in self.configs)], check=True, timeout=4)
        self.assertEqual(self.config.read_bytes(), before)

    def test_oversized_manifest_is_not_evidence_that_a_tool_is_absent(self):
        self.seed({"10": mapping(SYSTEM_ID)})
        path = self.install_custom("unverified", SYSTEM_ID) / "compatibilitytool.vdf"
        with path.open("wb") as stream:
            stream.seek(1 << 20)
            stream.write(b"\n")
        before = self.config.read_bytes()
        self.migrate()
        self.assertEqual(self.config.read_bytes(), before)

    def test_lossy_vdf_parse_does_not_replace_the_config(self):
        self.seed({"10": mapping(SYSTEM_ID)})
        text = self.config.read_text(encoding="utf-8").replace(
            '"LaunchOptions" "' + SYSTEM_ID + '"',
            '"LaunchOptions" "' + SYSTEM_ID + '" "OtherPreference" "kept"',
        )
        self.assertIn('"OtherPreference"', text)
        self.config.write_text(text, encoding="utf-8")
        self.migrate()
        self.assertEqual(self.config.read_text(encoding="utf-8"), text)

    def test_duplicate_mapping_blocks_are_not_partially_migrated(self):
        self.seed({"10": mapping(SYSTEM_ID)})
        text = self.config.read_text(encoding="utf-8").replace(
            '"LaunchOptions" "' + SYSTEM_ID + '"',
            vdf.dumps({"CompatToolMapping": {"20": mapping(SYSTEM_ID)}}),
        )
        self.assertEqual(text.count('"CompatToolMapping"'), 2)
        self.config.write_text(text, encoding="utf-8")
        self.migrate()
        self.assertEqual(self.config.read_text(encoding="utf-8"), text)

    def test_duplicate_appids_or_tool_names_leave_config_intact(self):
        for duplicate in ("appid", "name"):
            with self.subTest(duplicate=duplicate):
                (self.home / ".armada-cachyos-migration-v1").unlink(missing_ok=True)
                self.seed({"10": mapping(SYSTEM_ID)})
                original = self.config.read_text(encoding="utf-8")
                if duplicate == "appid":
                    original = original.replace('"10"', vdf.dumps({"10": mapping("armada-proton")}) + '"10"')
                else:
                    original = original.replace('"config" ""', '"Name" "armada-proton"\n"config" ""')
                self.config.write_text(original, encoding="utf-8")
                self.migrate()
                self.assertEqual(self.config.read_text(encoding="utf-8"), original)

    def test_sigterm_during_dump_removes_temporary_config(self):
        self.seed({"10": mapping(SYSTEM_ID)})
        original = self.config.read_bytes()
        run = subprocess.run([sys.executable, "-c", '''
import os, pathlib, runpy, signal, sys, vdf
main = runpy.run_path(sys.argv[1])["main"]
home = pathlib.Path(sys.argv[2])
main.__globals__.update(HOME_DIR=home, SYSTEM_TOOL_PATH=home / "system-tools",
                        STEAM_CONFIGS=(pathlib.Path(sys.argv[3]),))
def interrupt(_data, stream, **_kwargs):
    stream.write("partial temporary config")
    os.kill(os.getpid(), signal.SIGTERM)
vdf.dump = interrupt
main(["--migrate-bundled-proton"])
''', str(FIXUPS), str(self.home), str(self.config)], timeout=4)
        self.assertNotEqual(run.returncode, 0)
        self.assertEqual(self.config.read_bytes(), original)
        self.assertEqual(list(self.config.parent.glob(".config.vdf.armada-*")), [])

    def test_malformed_config_is_left_intact(self):
        text = f'"InstallConfigStore"\n{{\n"pin" "{OLD_ID}"\n'
        self.config.write_text(text, encoding="utf-8")
        self.migrate()
        self.assertEqual(self.config.read_text(encoding="utf-8"), text)


if __name__ == "__main__":
    unittest.main()
