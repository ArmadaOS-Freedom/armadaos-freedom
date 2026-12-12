from __future__ import annotations

import hashlib
import io
import json
import os
import struct
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "system_files" / "usr" / "lib" / "armada"))

from updates import decky_channel, decky_manager, decky_source
from updates.decky_manager import DeckyManager
from updates.decky_release import DeckyRelease
from updates.decky_transaction import DeckyTransaction

URL_V2 = "https://github.com/SteamDeckHomebrew/decky-loader/releases/download/v2.0.0/PluginLoader-arm64"
RELEASE_MARKER_NAME = "managed.json"
PENDING_JOURNAL_NAME = "pending.json"


def make_elf(payload: bytes = b"armada-loader-v2", total_len: int = 96) -> bytes:
    buf = bytearray(max(total_len, 64))
    buf[:4] = b"\x7fELF"
    buf[4] = 2
    buf[5] = 1
    struct.pack_into("<H", buf, 18, 183)
    buf[64:] = payload[: total_len - 64].ljust(total_len - 64, b"Z")
    return bytes(buf)


def make_release(data: bytes, tag: str = "v2.0.0", url: str = URL_V2) -> DeckyRelease:
    return DeckyRelease(
        release_id=200,
        tag=tag,
        published_at="2025-01-01T00:00:00Z",
        asset_id=2000,
        url=url,
        size=len(data),
        sha256=hashlib.sha256(data).hexdigest(),
    )


class FakeDeckyService:
    def __init__(self, active: bool = False, new_healthy: bool = True, rollback_healthy: bool = True) -> None:
        self.active = active
        self.new_healthy = new_healthy
        self.rollback_healthy = rollback_healthy
        self.calls: list[tuple[str, str | None]] = []

    def is_active(self) -> bool:
        self.calls.append(("is_active", None))
        return self.active

    def stop(self) -> None:
        self.calls.append(("stop", None))
        self.active = False

    def start(self) -> None:
        self.calls.append(("start", None))
        self.active = True

    def healthy(self, release: DeckyRelease | None = None) -> bool:
        self.calls.append(("healthy", None if release is None else release.tag))
        if not self.active:
            return False
        return self.rollback_healthy if release is None else self.new_healthy


class TestDeckyManager(unittest.TestCase):
    def setUp(self) -> None:
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        self.root = Path(td.name)
        self.homebrew = self.root / "var" / "home" / "armada" / "homebrew"
        self.services_dir = self.homebrew / "services"
        self.state_dir = self.root / "var" / "lib" / "armada" / "updates" / "decky"
        self.lock_path = self.root / "run" / "lock" / "armada-update.lock"
        self.lock_path.parent.mkdir(parents=True, exist_ok=True)
        self.v2_bytes = make_elf(b"loader-v2-payload")
        self.v2_rel = make_release(self.v2_bytes, tag="v2.0.0")
        self.old_bytes = make_elf(b"loader-v1-legacy")

    def _make_manager(self, service: FakeDeckyService) -> DeckyManager:
        mgr = DeckyManager(
            services_dir=self.services_dir,
            state_dir=self.state_dir,
            lock_path=self.lock_path,
            service=service,
        )
        track = mock.patch.object(decky_channel, "current_track", return_value="stable")
        track.start()
        self.addCleanup(track.stop)
        # Only this fixture manager bypasses the root gate; ownership checks
        # elsewhere still rely on the real effective uid.
        root_guard = mock.patch.object(mgr, "_require_root", return_value=None)
        root_guard.start()
        self.addCleanup(root_guard.stop)
        return mgr

    def _seed_installed(self, version: str, data: bytes, mode: int = 0o755) -> None:
        self.services_dir.mkdir(parents=True, exist_ok=True)
        bin_path = self.services_dir / "PluginLoader"
        bin_path.write_bytes(data)
        os.chmod(bin_path, mode)
        (self.services_dir / ".loader.version").write_text(version + "\n", encoding="utf-8")

    def _open_https_bytes(self, payload: bytes):
        def _opener(url: str, headers: dict[str, str] | None = None, timeout: float = 30.0):
            return io.BytesIO(payload)

        return _opener

    def test_missing_dirs_status_and_apply_creates_install_and_preserves_siblings(self) -> None:
        svc = FakeDeckyService(active=False, new_healthy=True)
        mgr = self._make_manager(svc)
        self.assertFalse(self.homebrew.exists())
        st = mgr.status()
        self.assertEqual(st["state"], "repair_required")
        self.assertFalse(st["binaryPresent"])

        (self.homebrew / "plugins").mkdir(parents=True, exist_ok=True)
        (self.homebrew / "settings").mkdir(parents=True, exist_ok=True)
        plugin_sentinel = self.homebrew / "plugins" / "keep.txt"
        settings_sentinel = self.homebrew / "settings" / "cfg.json"
        plugin_sentinel.write_text("plugin-ok", encoding="utf-8")
        settings_sentinel.write_text("{\"ok\":true}", encoding="utf-8")
        os.rmdir(self.homebrew / "services") if self.services_dir.exists() else None

        with (
            mock.patch.object(decky_manager, "fetch_release", return_value=self.v2_rel) as fetch_mock,
            mock.patch.object(decky_source, "_open_https", side_effect=self._open_https_bytes(self.v2_bytes)),
        ):
            res = mgr.apply()

        self.assertEqual(res["state"], "completed")
        self.assertEqual(res["currentVersion"], "v2.0.0")
        self.assertEqual(fetch_mock.call_count, 1)
        self.assertEqual((self.services_dir / "PluginLoader").read_bytes(), self.v2_bytes)
        self.assertEqual((self.services_dir / ".loader.version").read_text(encoding="utf-8").strip(), "v2.0.0")
        self.assertTrue((self.state_dir / RELEASE_MARKER_NAME).is_file())
        self.assertTrue(svc.active)
        self.assertIn(("start", None), svc.calls)
        self.assertFalse((self.state_dir / PENDING_JOURNAL_NAME).exists())
        self.assertEqual([p.name for p in self.state_dir.iterdir() if p.name.startswith("download-")], [])
        self.assertEqual(plugin_sentinel.read_text(encoding="utf-8"), "plugin-ok")
        self.assertEqual(settings_sentinel.read_text(encoding="utf-8"), "{\"ok\":true}")

    def test_version_file_symlink_fifo_and_oversize_fail_without_following_or_blocking(self) -> None:
        self._seed_installed("v1.0.0", self.old_bytes)
        version_path = self.services_dir / ".loader.version"
        outside = self.root / "outside-version"
        outside.write_text("v9.9.9\n", encoding="utf-8")

        version_path.unlink()
        version_path.symlink_to(outside)
        res = self._make_manager(FakeDeckyService(active=True)).status()
        self.assertEqual(res["state"], "failed")
        self.assertIsNone(res["currentVersion"])
        self.assertIn("Invalid version file type", res["error"])

        version_path.unlink()
        os.mkfifo(version_path)
        res = self._make_manager(FakeDeckyService(active=True)).status()
        self.assertEqual(res["state"], "failed")
        self.assertIn("Invalid version file type", res["error"])

        version_path.unlink()
        version_path.write_bytes(b"v" * (decky_manager.MAX_VERSION_BYTES + 1))
        res = self._make_manager(FakeDeckyService(active=True)).status()
        self.assertEqual(res["state"], "failed")
        self.assertIn("exceeds", res["error"])

    def test_version_is_validated_and_read_through_one_descriptor(self) -> None:
        self._seed_installed("v1.0.0", self.old_bytes)
        version_path = self.services_dir / ".loader.version"
        replacement = self.root / "replacement-version"
        replacement.write_text("v9.9.9\n", encoding="utf-8")
        real_open = os.open
        swapped: list[bool] = []

        def open_then_swap(path, flags, *args, **kwargs):
            fd = real_open(path, flags, *args, **kwargs)
            # Swap the name after the descriptor is open: the value reported
            # must come from the descriptor that was validated, not the name.
            if not swapped and os.fspath(path) == os.fspath(version_path):
                swapped.append(True)
                os.replace(replacement, version_path)
            return fd

        with mock.patch("os.open", side_effect=open_then_swap):
            res = self._make_manager(FakeDeckyService(active=True)).status()

        self.assertTrue(swapped)
        self.assertEqual(res["currentVersion"], "v1.0.0")
        self.assertEqual(res["state"], "installed")

    def test_check_matrix_restores_clean_state_between_cases(self) -> None:
        with mock.patch.object(decky_manager, "fetch_release", return_value=self.v2_rel):
            self._seed_installed("v2.0.0", self.v2_bytes)
            svc_ok = FakeDeckyService(active=True, new_healthy=True)
            self.assertEqual(self._make_manager(svc_ok).check()["state"], "up_to_date")

            self._seed_installed("v2.0.0", self.old_bytes)
            svc_corrupt = FakeDeckyService(active=True, new_healthy=True)
            res_corrupt = self._make_manager(svc_corrupt).check()
            self.assertEqual(res_corrupt["state"], "repair_required")
            self.assertNotIn(("stop", None), svc_corrupt.calls)

            self._seed_installed("v2.0.0", self.v2_bytes)
            svc_inactive = FakeDeckyService(active=False, new_healthy=False)
            res_inactive = self._make_manager(svc_inactive).check()
            self.assertEqual(res_inactive["state"], "repair_required")
            self.assertFalse(res_inactive["serviceActive"])

            self._seed_installed("v1.5.0", self.old_bytes)
            svc_old = FakeDeckyService(active=True, new_healthy=True)
            res_old = self._make_manager(svc_old).check()
            self.assertEqual(res_old["state"], "update_available")
            self.assertEqual(res_old["currentVersion"], "v1.5.0")
            self.assertEqual(res_old["targetVersion"], "v2.0.0")

    def test_preview_preserves_newer_installed_loader_before_downloading(self) -> None:
        self._seed_installed("v3.3.1", self.old_bytes)
        service = FakeDeckyService(active=True)
        mgr = self._make_manager(service)
        release = make_release(
            self.v2_bytes, tag="v3.3.1-pre1", url=URL_V2.replace("v2.0.0", "v3.3.1-pre1"),
        )
        with (
            mock.patch.object(decky_channel, "current_track", return_value="preview"),
            mock.patch.object(decky_manager, "fetch_release", return_value=release),
            mock.patch.object(decky_manager, "download_payload") as download,
        ):
            check = mgr.check()
            service.active = False
            inactive = mgr.check()
            service.active = True
            apply = mgr.apply()

        self.assertEqual(inactive["state"], "inactive")
        self.assertIsNone(inactive["targetVersion"])
        original = {"state": "up_to_date", "currentVersion": "v3.3.1", "targetVersion": None}
        for result in (check, apply):
            self.assertEqual({key: result[key] for key in original}, original)
        download.assert_not_called()
        self.assertEqual(mgr.binary_path.read_bytes(), self.old_bytes)
        self.assertNotIn(("stop", None), service.calls)

    def test_preview_noop_repair_requires_an_active_service(self) -> None:
        self._seed_installed("v3.3.1", self.old_bytes)
        service = FakeDeckyService(active=False)
        mgr = self._make_manager(service)
        release = make_release(
            self.v2_bytes, tag="v3.3.1-pre1", url=URL_V2.replace("v2.0.0", "v3.3.1-pre1"),
        )
        for expected_active, query_error, error_text in (
            (False, None, "service is inactive"),
            (None, RuntimeError("systemctl query failed"), "Failed to query Decky service state"),
        ):
            with (
                self.subTest(serviceActive=expected_active),
                mock.patch.object(decky_channel, "current_track", return_value="preview"),
                mock.patch.object(decky_manager, "fetch_release", return_value=release),
                mock.patch.object(service, "is_active", return_value=False, side_effect=query_error),
                mock.patch.object(decky_manager, "download_payload") as download,
            ):
                result = mgr.repair()

                self.assertEqual(result["state"], "failed")
                self.assertEqual(result["phase"], "prepare")
                self.assertEqual(result["currentVersion"], "v3.3.1")
                self.assertIsNone(result["targetVersion"])
                self.assertIs(result["serviceActive"], expected_active)
                self.assertIn(error_text, result["error"])
                download.assert_not_called()

        self.assertEqual(mgr.binary_path.read_bytes(), self.old_bytes)
        self.assertNotIn(("stop", None), service.calls)
        self.assertNotIn(("start", None), service.calls)

    def test_preview_noop_requires_an_active_service_after_concurrent_promotion(self) -> None:
        self._seed_installed("v3.3.0-pre1", self.old_bytes)
        service = FakeDeckyService(active=True)
        mgr = self._make_manager(service)
        release = make_release(
            self.v2_bytes, tag="v3.3.1-pre1", url=URL_V2.replace("v2.0.0", "v3.3.1-pre1"),
        )
        promoted = make_elf(b"loader-v3-3-1-stable")

        def upgrade_during_download(candidate, path):
            self.assertEqual(candidate, release)
            path.write_bytes(self.v2_bytes)
            self._seed_installed("v3.3.1", promoted)
            service.active = False
            return path

        with (
            mock.patch.object(decky_channel, "current_track", return_value="preview"),
            mock.patch.object(decky_manager, "fetch_release", return_value=release),
            mock.patch.object(decky_manager, "download_payload", side_effect=upgrade_during_download),
        ):
            result = mgr.apply()

        self.assertEqual(result["state"], "failed")
        self.assertEqual(result["phase"], "prepare")
        self.assertEqual(result["currentVersion"], "v3.3.1")
        self.assertIsNone(result["targetVersion"])
        self.assertIs(result["serviceActive"], False)
        self.assertIn("service is inactive", result["error"])
        self.assertEqual(mgr.binary_path.read_bytes(), promoted)
        self.assertNotIn(("stop", None), service.calls)
        self.assertNotIn(("start", None), service.calls)

    def test_preview_offers_genuinely_newer_prerelease(self) -> None:
        self._seed_installed("v3.9.1", self.old_bytes)
        mgr = self._make_manager(FakeDeckyService(active=True))
        release = make_release(
            self.v2_bytes, tag="v3.10.0-pre1", url=URL_V2.replace("v2.0.0", "v3.10.0-pre1"),
        )
        with (
            mock.patch.object(decky_channel, "current_track", return_value="preview"),
            mock.patch.object(decky_manager, "fetch_release", return_value=release),
        ):
            check = mgr.check()
        self.assertEqual(check["state"], "update_available")
        self.assertEqual(check["targetVersion"], "v3.10.0-pre1")

    def test_preview_repairs_nonexecutable_loader_from_older_prerelease(self) -> None:
        self._seed_installed("v3.3.1", self.old_bytes, mode=0o644)
        mgr = self._make_manager(FakeDeckyService(active=True))
        release = make_release(
            self.v2_bytes, tag="v3.3.1-pre1", url=URL_V2.replace("v2.0.0", "v3.3.1-pre1"),
        )
        with (
            mock.patch.object(decky_channel, "current_track", return_value="preview"),
            mock.patch.object(decky_manager, "fetch_release", return_value=release),
            mock.patch.object(decky_source, "_open_https", side_effect=self._open_https_bytes(self.v2_bytes)),
        ):
            check = mgr.check()
            apply = mgr.repair()

        self.assertEqual(check["state"], "repair_required")
        self.assertEqual(check["targetVersion"], release.tag)
        self.assertEqual(apply["state"], "completed")
        self.assertEqual(apply["currentVersion"], release.tag)
        self.assertEqual(mgr.binary_path.read_bytes(), self.v2_bytes)
        self.assertTrue(os.access(mgr.binary_path, os.X_OK))

    def test_preview_rechecks_installed_version_before_committing(self) -> None:
        self._seed_installed("v3.3.0-pre1", self.old_bytes)
        service = FakeDeckyService(active=True)
        mgr = self._make_manager(service)
        release = make_release(
            self.v2_bytes, tag="v3.3.1-pre1", url=URL_V2.replace("v2.0.0", "v3.3.1-pre1"),
        )
        promoted = make_elf(b"loader-v3-3-1-stable")

        def upgrade_during_download(candidate, path):
            self.assertEqual(candidate, release)
            path.write_bytes(self.v2_bytes)
            self._seed_installed("v3.3.1", promoted)
            return path

        with (
            mock.patch.object(decky_channel, "current_track", return_value="preview"),
            mock.patch.object(decky_manager, "fetch_release", return_value=release),
            mock.patch.object(decky_manager, "download_payload", side_effect=upgrade_during_download),
        ):
            result = mgr.apply()

        self.assertEqual(result["state"], "up_to_date")
        self.assertEqual(result["currentVersion"], "v3.3.1")
        self.assertIsNone(result["targetVersion"])
        self.assertEqual(mgr.binary_path.read_bytes(), promoted)
        self.assertNotIn(("stop", None), service.calls)

    def test_stable_switch_offers_replacement_of_installed_prerelease(self) -> None:
        self._seed_installed("v3.0.0-pre1", self.old_bytes)
        mgr = self._make_manager(FakeDeckyService(active=True))
        with mock.patch.object(decky_manager, "fetch_release", return_value=self.v2_rel) as fetch:
            result = mgr.check()
        fetch.assert_called_once_with("stable")
        self.assertEqual(result["state"], "update_available")
        self.assertEqual(result["channel"], "stable")
        self.assertEqual(result["targetVersion"], "v2.0.0")

    def test_apply_stops_before_mutation_if_channel_changes_while_downloading(self) -> None:
        self._seed_installed("v1.0.0", self.old_bytes)
        service = FakeDeckyService(active=True)
        mgr = self._make_manager(service)
        with (
            mock.patch.object(decky_channel, "current_track", side_effect=["preview", "stable"]),
            mock.patch.object(decky_manager, "fetch_release", return_value=self.v2_rel) as fetch,
            mock.patch.object(decky_source, "_open_https", side_effect=self._open_https_bytes(self.v2_bytes)),
        ):
            result = mgr.apply()
        fetch.assert_called_once_with("preview")
        self.assertEqual(result["state"], "failed")
        self.assertEqual(result["channel"], "stable")
        self.assertIn("channel changed", result["error"])
        self.assertEqual(mgr.binary_path.read_bytes(), self.old_bytes)
        self.assertNotIn(("stop", None), service.calls)

    def test_failed_channel_lookup_blocks_check_and_apply_before_fetch(self) -> None:
        self._seed_installed("v3.0.0-pre1", self.old_bytes)
        service = FakeDeckyService(active=True)
        mgr = self._make_manager(service)
        with (
            mock.patch.object(decky_channel, "current_track", side_effect=decky_channel.ChannelLookupError("no channel")),
            mock.patch.object(decky_manager, "fetch_release") as fetch,
        ):
            check = mgr.check()
            apply = mgr.apply()

        fetch.assert_not_called()
        self.assertEqual(check["state"], "check_failed")
        self.assertEqual(check["currentVersion"], "v3.0.0-pre1")
        self.assertTrue(check["serviceActive"])
        self.assertEqual((apply["state"], apply["phase"]), ("failed", "prepare"))
        for result in (check, apply):
            self.assertIsNone(result["channel"])
            self.assertIsNone(result["targetVersion"])
            self.assertEqual(result["error"], "no channel")
        self.assertFalse(self.state_dir.exists())
        self.assertEqual(mgr.binary_path.read_bytes(), self.old_bytes)
        self.assertNotIn(("stop", None), service.calls)

    def test_failed_locked_channel_recheck_preserves_installed_loader(self) -> None:
        self._seed_installed("v3.0.0-pre1", self.old_bytes)
        service = FakeDeckyService(active=True)
        mgr = self._make_manager(service)
        release = make_release(
            self.v2_bytes, tag="v3.0.0-pre2", url=URL_V2.replace("v2.0.0", "v3.0.0-pre2"),
        )
        with (
            mock.patch.object(
                decky_channel, "current_track",
                side_effect=["preview", decky_channel.ChannelLookupError("no channel")],
            ),
            mock.patch.object(decky_manager, "fetch_release", return_value=release) as fetch,
            mock.patch.object(decky_source, "_open_https", side_effect=self._open_https_bytes(self.v2_bytes)),
        ):
            result = mgr.apply()

        fetch.assert_called_once_with("preview")
        self.assertEqual((result["state"], result["phase"]), ("failed", "prepare"))
        self.assertIsNone(result["channel"])
        self.assertIsNone(result["targetVersion"])
        self.assertEqual(result["error"], "no channel")
        self.assertEqual(mgr.binary_path.read_bytes(), self.old_bytes)
        self.assertNotIn(("stop", None), service.calls)
        self.assertFalse((self.state_dir / "pending.json").exists())

    def test_fetch_failure_preserves_installed_facts_and_status_never_fetches(self) -> None:
        self._seed_installed("v1.9.0", self.old_bytes)
        svc = FakeDeckyService(active=True)
        mgr = self._make_manager(svc)
        with mock.patch.object(decky_manager, "fetch_release", side_effect=RuntimeError("network boom")) as fetch_mock:
            st = mgr.status()
            self.assertEqual(st["state"], "installed")
            self.assertEqual(fetch_mock.call_count, 0)
            chk = mgr.check()
            self.assertEqual(fetch_mock.call_count, 1)
        self.assertEqual(chk["state"], "check_failed")
        self.assertNotEqual(chk["state"], "up_to_date")
        self.assertIsNone(chk["targetVersion"])
        self.assertEqual(chk["currentVersion"], "v1.9.0")
        self.assertTrue(chk["binaryPresent"])
        self.assertTrue(chk["binaryExecutable"])
        self.assertTrue(chk["serviceActive"])
        self.assertNotIn(("start", None), svc.calls)

    def test_download_tampered_payload_aborts_before_stopping_service_and_cleans_temp(self) -> None:
        self._seed_installed("v1.0.0", self.old_bytes)
        svc = FakeDeckyService(active=True)
        mgr = self._make_manager(svc)
        for tampered in (self.v2_bytes[:-3], make_elf(b"wrong-hash-same-len")):
            with self.subTest(len_tampered=len(tampered)):
                with (
                    mock.patch.object(decky_manager, "fetch_release", return_value=self.v2_rel),
                    mock.patch.object(decky_source, "_open_https", side_effect=self._open_https_bytes(tampered)),
                ):
                    res = mgr.apply()
                self.assertEqual(res["state"], "failed")
                self.assertEqual(res["phase"], "download")
                self.assertEqual((self.services_dir / "PluginLoader").read_bytes(), self.old_bytes)
                self.assertEqual((self.services_dir / ".loader.version").read_text(encoding="utf-8").strip(), "v1.0.0")
                self.assertNotIn(("stop", None), svc.calls)
                self.assertEqual([p for p in self.state_dir.iterdir() if p.name.startswith("download-")], [])

    def test_unhealthy_new_loader_rolls_back_legacy_install_truthfully(self) -> None:
        self._seed_installed("v1.0.0", self.old_bytes)
        (self.homebrew / "plugins").mkdir(parents=True, exist_ok=True)
        (self.homebrew / "settings").mkdir(parents=True, exist_ok=True)
        p_file = self.homebrew / "plugins" / "p.json"
        s_file = self.homebrew / "settings" / "s.json"
        p_file.write_text("plugins-intact", encoding="utf-8")
        s_file.write_text("settings-intact", encoding="utf-8")
        svc = FakeDeckyService(active=True, new_healthy=False, rollback_healthy=True)
        mgr = self._make_manager(svc)

        with (
            mock.patch.object(decky_manager, "fetch_release", return_value=self.v2_rel),
            mock.patch.object(decky_source, "_open_https", side_effect=self._open_https_bytes(self.v2_bytes)),
        ):
            res = mgr.apply()

        self.assertEqual(res["state"], "failed")
        self.assertEqual(res["currentVersion"], "v1.0.0")
        self.assertEqual((self.services_dir / "PluginLoader").read_bytes(), self.old_bytes)
        self.assertEqual((self.services_dir / ".loader.version").read_text(encoding="utf-8").strip(), "v1.0.0")
        self.assertFalse((self.state_dir / RELEASE_MARKER_NAME).exists())
        tx = res["transaction"]
        self.assertTrue(tx["rollback_files_restored"])
        self.assertTrue(tx["rollback_service_healthy"])
        self.assertEqual(p_file.read_text(encoding="utf-8"), "plugins-intact")
        self.assertEqual(s_file.read_text(encoding="utf-8"), "settings-intact")

    def test_invalid_pending_journal_fails_recover_phase_before_fetch_or_download(self) -> None:
        self._seed_installed("v1.0.0", self.old_bytes)
        self.state_dir.mkdir(parents=True, mode=0o700, exist_ok=True)
        journal = self.state_dir / PENDING_JOURNAL_NAME
        journal.write_text("{corrupt-json", encoding="utf-8")
        svc = FakeDeckyService(active=True)
        mgr = self._make_manager(svc)

        with (
            mock.patch.object(decky_manager, "fetch_release") as fetch_mock,
            mock.patch.object(decky_source, "_open_https") as http_mock,
        ):
            res = mgr.apply()

        self.assertEqual(res["state"], "failed")
        self.assertEqual(res["phase"], "recover")
        self.assertEqual(fetch_mock.call_count, 0)
        self.assertEqual(http_mock.call_count, 0)
        self.assertTrue(journal.exists())
        self.assertEqual((self.services_dir / "PluginLoader").read_bytes(), self.old_bytes)

    def test_insufficient_disk_space_and_nonroot_permission_guards(self) -> None:
        svc = FakeDeckyService(active=True)
        mgr = self._make_manager(svc)
        zero_vfs = os.statvfs_result((4096, 4096, 100, 0, 0, 100, 0, 0, 0, 255))
        with (
            mock.patch.object(decky_manager, "fetch_release", return_value=self.v2_rel),
            mock.patch("os.statvfs", return_value=zero_vfs),
            mock.patch.object(decky_source, "_open_https") as http_mock,
        ):
            res = mgr.apply()
        self.assertEqual(res["state"], "failed")
        self.assertEqual(res["phase"], "prepare")
        self.assertEqual(http_mock.call_count, 0)
        self.assertNotIn(("stop", None), svc.calls)

        nonroot_state = self.root / "nonroot-state"
        svc2 = FakeDeckyService(active=True)
        mgr2 = DeckyManager(self.services_dir, nonroot_state, self.lock_path, service=svc2)
        with (
            mock.patch("os.geteuid", return_value=1000),
            mock.patch.object(decky_manager, "fetch_release") as fetch_mock,
        ):
            with self.assertRaises(PermissionError):
                mgr2.apply()
            with self.assertRaises(PermissionError):
                mgr2.recover()
        self.assertFalse(nonroot_state.exists())
        self.assertEqual(fetch_mock.call_count, 0)
        self.assertEqual(svc2.calls, [])

    def test_cli_main_rejects_unsupported_args_and_maps_check_failed_exit_code(self) -> None:
        with mock.patch("sys.stderr", new_callable=io.StringIO):
            with self.assertRaises(SystemExit) as ctx:
                decky_manager.main(["bogus-cmd"])
        self.assertEqual(ctx.exception.code, 2)

        fake_mgr = mock.MagicMock()
        fake_mgr.check.return_value = {
            "component": "decky",
            "schemaVersion": 1,
            "state": "check_failed",
            "phase": "check",
            "currentVersion": "v1.0.0",
            "targetVersion": None,
            "requiresReboot": False,
            "error": "offline",
        }
        out = io.StringIO()
        with (
            mock.patch.object(decky_manager, "DeckyManager", return_value=fake_mgr),
            mock.patch("sys.stdout", out),
        ):
            rc = decky_manager.main(["check"])
        self.assertEqual(rc, 1)
        parsed = json.loads(out.getvalue())
        self.assertEqual(parsed["state"], "check_failed")
        self.assertEqual(parsed["phase"], "check")

    def test_recover_maps_unhealthy_rollback_service_to_repair_required(self) -> None:
        self._seed_installed("v1.0.0", self.old_bytes)
        self.state_dir.mkdir(parents=True, mode=0o700, exist_ok=True)
        mgr = self._make_manager(FakeDeckyService(active=False))
        low_level = {
            "state": "recovered",
            "rollback_files_restored": True,
            "rollback_service_healthy": False,
        }
        with mock.patch.object(DeckyTransaction, "recover", return_value=low_level):
            res = mgr.recover()
        self.assertEqual(res["phase"], "recover")
        self.assertEqual(res["state"], "repair_required")
        self.assertEqual(res["currentVersion"], "v1.0.0")
        self.assertEqual(res["recovery"], low_level)


if __name__ == "__main__":
    unittest.main()
