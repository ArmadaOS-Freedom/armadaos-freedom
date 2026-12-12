import dataclasses
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "system_files/usr/lib/armada"))

from updates import decky_channel, decky_manager, decky_source, decky_ui
from test_decky_payload import make_elf, make_rel
from test_decky_source import release_document
from test_decky_transaction import Service


class SteamUiTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def test_ui_signals_have_to_agree(self):
        index = self.root / "index.html"
        library = self.root / "library.js"
        index.write_text('<script type="module">')
        self.assertIsNone(decky_ui.detect_ui(self.root))
        library.write_text("import main")
        self.assertEqual(decky_ui.detect_ui(self.root), "vite")
        library.write_text("webpackChunksteamui")
        self.assertIsNone(decky_ui.detect_ui(self.root))
        index.write_text("<html>")
        self.assertEqual(decky_ui.detect_ui(self.root), "webpack")
        library.write_text("pending")
        self.assertIsNone(decky_ui.detect_ui(self.root))

    def test_unterminated_script_does_not_consume_the_next_tag(self):
        (self.root / "library.js").write_text("import main")
        index = self.root / "index.html"
        index.write_text('<script src="broken" <div type="module">')
        self.assertIsNone(decky_ui.detect_ui(self.root))
        index.write_text('<script ' * 1000 + '<SCRIPT TYPE = "module">')
        self.assertEqual(decky_ui.detect_ui(self.root), "vite")

    def test_changes_queue_a_recheck_even_during_migration_or_recovery(self):
        units = Path(__file__).resolve().parents[1] / "system_files/usr/lib/systemd/system"
        watch = (units / "armada-decky-ui.path").read_text().splitlines()
        self.assertIn("PathChanged=/var/lib/armada/updates/decky/pending.json", watch)
        self.assertIn("Unit=armada-decky-ui-request.service", watch)
        request = (units / "armada-decky-ui-request.service").read_text().splitlines()
        pending = (units / "armada-decky-ui-pending.path").read_text().splitlines()
        worker = (units / "armada-decky-ui.service").read_text().splitlines()
        marker = "/run/armada-decky-ui.pending"
        self.assertIn("Wants=armada-decky-ui-pending.path", request)
        self.assertIn(f"ExecStart=/usr/bin/touch {marker}", request)
        self.assertIn(f"PathExists={marker}", pending)
        self.assertIn("Unit=armada-decky-ui.service", pending)
        self.assertIn(f"ExecStartPre=/usr/bin/rm -f {marker}", worker)

    def test_update_matches_ui_before_channel_and_date(self):
        releases = [
            release_document("v3.3.1", 1),
            release_document("v3.3.1-pre1", 2, prerelease=True),
            release_document("v4.0.0-pre2", 3, prerelease=True),
            release_document("v4.0.0-pre3", 4, prerelease=True),
        ]
        for ui, track, expected in [
            ("webpack", "stable", "v3.3.1"),
            ("webpack", "preview", "v3.3.1-pre1"),
            ("vite", "stable", "v4.0.0-pre2"),
            ("vite", "preview", "v4.0.0-pre3"),
        ]:
            with (
                self.subTest(ui=ui, track=track),
                patch.object(decky_ui, "compatible_pin", return_value="v4.0.0-pre2"),
                patch.object(decky_ui, "detect_ui", return_value=ui),
                patch.object(decky_source, "_fetch_release_page", return_value=(releases, False, 100)),
            ):
                self.assertEqual(decky_source.fetch_release(track).tag, expected)

    def test_new_stable_wins_over_preview_compatibility_pin(self):
        releases = [
            release_document("v4.0.0", 1),
            release_document("v4.0.0-pre2", 3, prerelease=True),
        ]
        with (
            patch.object(decky_ui, "detect_ui", return_value="vite"),
            patch.object(decky_ui, "compatible_pin", return_value="v4.0.0-pre2"),
            patch.object(decky_source, "_fetch_release_page", return_value=(releases, False, 100)),
        ):
            self.assertEqual(decky_source.fetch_release("stable").tag, "v4.0.0")

    def test_managed_loader_uses_verified_transaction_for_both_ui_changes(self):
        services = self.root / "services"
        services.mkdir()
        state = self.root / "state"
        state.mkdir()
        bundles = self.root / "bundles"
        service = Service()
        manager = decky_manager.DeckyManager(services, state, self.root / "lock", service)
        manager.binary_path.write_bytes(b"old")
        manager.binary_path.chmod(0o755)
        manager.version_path.write_text("v3.3.1")
        (state / "managed.json").write_text("{}")
        for ui, folder, tag, track in [
            ("vite", bundles / "compat-vite", "v4.0.0-pre2", "stable"),
            ("webpack", bundles, "v3.3.1", "preview"),
        ]:
            folder.mkdir(parents=True, exist_ok=True)
            data = make_elf() + ui.encode()
            rel = make_rel(data)
            rel = dataclasses.replace(rel, tag=tag, url=rel.url.replace("/v1/", f"/{tag}/"))
            (folder / "PluginLoader").write_bytes(data)
            (folder / "PluginLoader").chmod(0o755)
            (folder / ".loader.version").write_text(tag)
            (folder / "release.json").write_text(json.dumps(dataclasses.asdict(rel)))
            with (
                patch.object(decky_ui, "detect_ui", return_value=ui),
                patch.object(decky_ui, "BUNDLES", bundles),
                patch.object(decky_ui.time, "sleep"),
                patch.object(decky_manager, "DeckyManager", return_value=manager),
                patch.object(decky_channel, "current_track", return_value=track),
            ):
                journal = state / "pending.json"
                journal.write_text("busy")
                decky_ui.migrate()
                self.assertEqual(service.calls, [])
                self.assertEqual(journal.read_text(), "busy")
                journal.unlink()
                decky_ui.migrate()
                self.assertEqual(manager.binary_path.read_bytes(), data)
                self.assertEqual(manager.version_path.read_text().strip(), tag)
                self.assertEqual(json.loads((state / "managed.json").read_text())["tag"], tag)
                service.calls.clear()
                decky_ui.migrate()
                self.assertEqual(service.calls, [])

    def test_steam_switch_during_download_preserves_installed_loader(self):
        with (
            patch.object(decky_ui, "detect_ui", return_value="webpack"),
            patch.object(decky_channel, "current_track", return_value="stable"),
        ):
            tx = decky_manager.DeckyTransaction(self.root / "services", self.root / "state",
                                                 self.root / "lock", Service())
            data = make_elf()
            rel = make_rel(data)
            rel = dataclasses.replace(rel, tag="v4.0.0", url=rel.url.replace("/v1/", "/v4.0.0/"))
            payload = self.root / "download"
            payload.write_bytes(data)
            result = tx.install(rel, payload, expected_track="stable")
            self.assertEqual(result["state"], "failed")
            self.assertIn("Steam UI", result["error"])
            self.assertEqual(tx.service.calls, [])
