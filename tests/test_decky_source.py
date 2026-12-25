import dataclasses
import http.client
import io
import json
import sys
import tempfile
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "system_files" / "usr" / "lib" / "armada"))

import test_update_channel_release as signing_fixture
from updates import decky_index, decky_source, decky_ui
from updates.catalog import CatalogError
from updates.decky_index import load_index
from updates.decky_release import DeckyReleaseError
from test_decky_payload import URL, make_elf, make_rel


class FakeResponse(io.BytesIO):
    def __init__(self, data=b"", status=200, headers=None):
        super().__init__(data)
        self.status = status
        self.headers = {} if headers is None else headers
        self.fp = Mock()
        self.length = None

    def getcode(self):
        return self.status

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()


def mock_opener(response=None, error=None):
    opener = Mock()
    if error is not None:
        opener.open.side_effect = error
    else:
        opener.open.return_value = response
    return opener


def release_document(tag, release_id, *, prerelease=False):
    return {
        "id": release_id,
        "tag_name": tag,
        "published_at": "2024-01-01T00:00:00Z",
        "draft": False,
        "prerelease": prerelease,
        "assets": [{
            "name": "PluginLoader-arm64",
            "id": release_id * 10,
            "size": 80,
            "browser_download_url": URL.replace("/v1/", f"/{tag}/"),
            "digest": "sha256:" + "a" * 64,
        }],
    }


class TestDeckySource(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        directory = tempfile.TemporaryDirectory()
        cls.addClassCleanup(directory.cleanup)
        cls.private_key, cls.public_key = signing_fixture._generate_keypair(
            Path(directory.name), "decky")
        releases = [
            release_document("v3.3.1", 1),
            release_document("v3.3.1-pre1", 2, prerelease=True),
            release_document("v4.0.0", 3),
            release_document("v4.0.1-pre1", 4, prerelease=True),
        ]
        cls.document = json.dumps(decky_index.build_index(releases)).encode("utf-8")
        cls.signature = signing_fixture._sign_bytes(cls.document, cls.private_key)
        cls.envelope = decky_index.pack_index(cls.document, cls.signature)

    def test_reads_only_the_signed_index_and_selects_for_each_ui(self):
        for ui, track, expected in (
            ("webpack", "stable", "v3.3.1"),
            ("webpack", "preview", "v3.3.1-pre1"),
            ("vite", "stable", "v4.0.0"),
            ("vite", "preview", "v4.0.1-pre1"),
        ):
            with (
                self.subTest(ui=ui, track=track),
                patch.object(decky_source, "_fetch_bytes", return_value=self.envelope) as fetch,
                patch.object(decky_index, "load_index",
                             side_effect=lambda data: load_index(data, trusted_key=self.public_key)),
                patch.object(decky_ui, "detect_ui", return_value=ui),
            ):
                release = decky_source.fetch_release(track, timeout=7)
                self.assertEqual(release.tag, expected)
                self.assertEqual(release.sha256, "a" * 64)
                fetch.assert_called_once_with(
                    "https://raw.githubusercontent.com/ArmadaOS-Freedom/armadaos-freedom/"
                    "update-channels/decky-index.json", decky_index.MAX_INDEX_BYTES, 7.0)

    def test_bad_signature_and_unavailable_index_do_not_try_another_source(self):
        tampered = self.document.replace(b"v3.3.1", b"v3.3.2")
        response = decky_index.pack_index(tampered, self.signature)
        with (
            patch.object(decky_source, "_fetch_bytes", return_value=response) as fetch,
            patch.object(decky_index, "load_index",
                         side_effect=lambda data: load_index(data, trusted_key=self.public_key)),
        ):
            with self.assertRaisesRegex(DeckyReleaseError, "signature verification failed"):
                decky_source.fetch_release("stable")
            fetch.assert_called_once()
        with patch.object(decky_source, "_fetch_bytes", side_effect=CatalogError("HTTP 404")) as fetch:
            with self.assertRaisesRegex(DeckyReleaseError, "Could not fetch Decky index.*404"):
                decky_source.fetch_release("stable")
            fetch.assert_called_once()

    def test_builder_keeps_only_official_arm64_releases_and_rejects_bad_metadata(self):
        release = release_document("v3.3.1", 1)
        extra_asset = {"name": "PluginLoader", "id": 99}
        release["assets"].append(extra_asset)
        invalid = release_document("v3.3.2", 2)
        invalid["assets"][0].pop("digest")
        index = decky_index.build_index([
            dict(release_document("v4.0.0", 3), draft=True),
            dict(release_document("v3.3.0", 4), assets=[extra_asset]),
            release,
        ])
        self.assertEqual([item["tag_name"] for item in index["releases"]], ["v3.3.1"])
        self.assertEqual(len(index["releases"][0]["assets"]), 1)
        with self.assertRaisesRegex(DeckyReleaseError, "digest"):
            decky_index.build_index([release, invalid])
        with self.assertRaisesRegex(DeckyReleaseError, "Duplicate"):
            decky_index.build_index([release, release])

    def test_index_rejects_wrong_schema_and_invalid_timeouts(self):
        invalid = json.dumps({"kind": "freedom-channel", "schemaVersion": 1, "releases": []}).encode()
        payload = decky_index.pack_index(
            invalid, signing_fixture._sign_bytes(invalid, self.private_key))
        with self.assertRaisesRegex(DeckyReleaseError, "schema"):
            decky_index.load_index(payload, trusted_key=self.public_key)
        with patch.object(decky_source, "_fetch_bytes") as fetch:
            for timeout in (float("nan"), float("inf"), -1, True):
                with self.subTest(timeout=timeout), self.assertRaises(DeckyReleaseError):
                    decky_source.fetch_release("preview", timeout=timeout)
            fetch.assert_not_called()

    def test_good_download_replaces_only_destination(self):
        data = make_elf()
        with tempfile.TemporaryDirectory() as td:
            destination = Path(td) / "dest"
            other = Path(td) / "other"
            destination.write_bytes(b"old")
            other.write_bytes(b"keep")
            opener = mock_opener(FakeResponse(data))
            with patch.object(decky_source.urllib.request, "build_opener", return_value=opener):
                result = decky_source.download_payload(make_rel(data), destination, timeout=9)
            request = opener.open.call_args.args[0]
            self.assertEqual(result, destination)
            self.assertEqual(destination.read_bytes(), data)
            self.assertEqual(other.read_bytes(), b"keep")
            self.assertEqual(request.full_url, URL)
            self.assertEqual(request.get_header("Accept"), "application/octet-stream")
            self.assertEqual(opener.open.call_args.kwargs["timeout"], 9.0)
            self.assertEqual({p.name for p in Path(td).iterdir()}, {"dest", "other"})

    def test_failed_downloads_preserve_destination_and_remove_temps(self):
        data = make_elf()
        bad_arch = make_elf(machine=62)
        wrong_hash = "0" * 64
        cases = [
            ("wrong-sha", data, make_rel(data, sha256=wrong_hash), None),
            ("truncated", data[:-1], make_rel(data), None),
            ("oversize", data + b"x", make_rel(data), None),
            ("wrong-arch", bad_arch, make_rel(bad_arch), None),
            ("disconnect", data, make_rel(data), http.client.IncompleteRead(b"x")),
        ]
        for name, response_data, release, read_error in cases:
            with self.subTest(name=name), tempfile.TemporaryDirectory() as td:
                destination = Path(td) / "dest"
                destination.write_bytes(b"original\x00bytes")
                response = FakeResponse(response_data)
                if read_error is not None:
                    response.read = Mock(side_effect=[response_data[:32], read_error])
                opener = mock_opener(response)
                with patch.object(decky_source.urllib.request, "build_opener", return_value=opener):
                    with self.assertRaises(DeckyReleaseError):
                        decky_source.download_payload(release, destination)
                self.assertEqual(destination.read_bytes(), b"original\x00bytes")
                self.assertEqual([p.name for p in Path(td).iterdir()], ["dest"])

    def test_invalid_frozen_metadata_precedes_network_and_files(self):
        release = make_rel(make_elf())
        invalid = [
            dataclasses.replace(release, url="https://example.com/wrong"),
            dataclasses.replace(release, asset_id=0),
            dataclasses.replace(release, sha256="A" * 64),
        ]
        with tempfile.TemporaryDirectory() as td:
            destination = Path(td) / "dest"
            with patch.object(decky_source.urllib.request, "build_opener") as build:
                for candidate in invalid:
                    with self.subTest(candidate=candidate), self.assertRaises(DeckyReleaseError):
                        decky_source.download_payload(candidate, destination)
                build.assert_not_called()
            self.assertFalse(destination.exists())
            self.assertEqual(list(Path(td).iterdir()), [])

    def test_redirect_policy(self):
        handler = decky_source._HTTPSOnlyRedirectHandler()
        request = urllib.request.Request(URL)
        cdn = "https://objects.githubusercontent.com/asset"
        redirected = handler.redirect_request(request, None, 302, "Found", {}, cdn)
        self.assertEqual(redirected.full_url, cdn)
        for target in ("http://objects.githubusercontent.com/asset", "file:///tmp/asset"):
            with self.subTest(target=target), self.assertRaises(DeckyReleaseError):
                handler.redirect_request(request, None, 302, "Found", {}, target)


if __name__ == "__main__":
    unittest.main()
