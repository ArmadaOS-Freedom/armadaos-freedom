import dataclasses
import http.client
import io
import json
import socket
import sys
import tempfile
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "system_files" / "usr" / "lib" / "armada"))

from updates import decky_source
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
    def test_metadata_request_and_selected_identity(self):
        raw = json.dumps([{
            "id": 1,
            "tag_name": "v1",
            "published_at": "2024-01-01T00:00:00Z",
            "draft": False,
            "prerelease": True,
            "assets": [{
                "name": "PluginLoader-arm64",
                "id": 10,
                "size": 80,
                "browser_download_url": URL,
                "digest": "sha256:" + "a" * 64,
            }],
        }]).encode()
        opener = mock_opener(FakeResponse(raw))
        with patch.object(decky_source.urllib.request, "build_opener", return_value=opener):
            release = decky_source.fetch_release("preview", timeout=7)
        request = opener.open.call_args.args[0]
        self.assertEqual(request.full_url, "https://api.github.com/repos/SteamDeckHomebrew/decky-loader/releases?per_page=100")
        self.assertEqual(request.get_header("Accept"), "application/vnd.github+json")
        self.assertEqual(opener.open.call_args.kwargs["timeout"], 7.0)
        self.assertEqual((release.release_id, release.asset_id, release.url), (1, 10, URL))

    def test_metadata_reads_a_real_http_response(self):
        payload = json.dumps([release_document("v3.3.1", 1)]).encode()
        headers = f"HTTP/1.1 200 OK\r\nContent-Length: {len(payload)}\r\n\r\n"
        client, server = socket.socketpair()
        with client, server:
            server.sendall(headers.encode("ascii") + payload)
            response = http.client.HTTPResponse(client)
            response.begin()
            with patch.object(decky_source, "_open_https", return_value=response):
                release = decky_source.fetch_release("stable")
        self.assertEqual(release.tag, "v3.3.1")

    def test_metadata_deadline_stops_slow_page_before_selection(self):
        response = FakeResponse(b"")
        response.read1 = Mock(side_effect=[b"[", b"]"])
        with (
            patch.object(decky_source.urllib.request, "build_opener", return_value=mock_opener(response)),
            patch.object(decky_source.time, "monotonic", side_effect=[10, 10.1, 10.7, 10.8, 11.1]),
            patch.object(decky_source, "select_release") as select_release,
        ):
            with self.assertRaisesRegex(DeckyReleaseError, "Timed out"):
                decky_source.fetch_release("stable", timeout=1)
        select_release.assert_not_called()
        self.assertEqual(response.read1.call_count, 2)
        socket = response.fp.raw._sock
        self.assertAlmostEqual(socket.settimeout.call_args_list[0].args[0], 0.9)
        self.assertAlmostEqual(socket.settimeout.call_args_list[1].args[0], 0.2)

    def test_fetch_release_keeps_stable_promotions_out_of_preview(self):
        stable_url = (
            "https://github.com/SteamDeckHomebrew/decky-loader/releases/download/"
            "v3.3.1/PluginLoader-arm64"
        )
        pre_url = (
            "https://github.com/SteamDeckHomebrew/decky-loader/releases/download/"
            "v3.3.1-pre1/PluginLoader-arm64"
        )
        raw = json.dumps([
            {
                "id": 100,
                "tag_name": "v3.3.1-pre1",
                "published_at": "2024-05-01T00:00:00Z",
                "draft": False,
                "prerelease": True,
                "assets": [{
                    "name": "PluginLoader-arm64",
                    "id": 900,
                    "size": 200,
                    "browser_download_url": pre_url,
                    "digest": "sha256:" + "b" * 64,
                }],
            },
            {
                "id": 200,
                "tag_name": "v3.3.1",
                "published_at": "2024-06-01T00:00:00Z",
                "draft": False,
                "prerelease": False,
                "assets": [{
                    "name": "PluginLoader-arm64",
                    "id": 1000,
                    "size": 300,
                    "browser_download_url": stable_url,
                    "digest": "sha256:" + "c" * 64,
                }],
            },
        ]).encode()
        with patch.object(decky_source.urllib.request, "build_opener",
                          return_value=mock_opener(FakeResponse(raw))):
            preview = decky_source.fetch_release("preview")
        self.assertEqual((preview.tag, preview.asset_id), ("v3.3.1-pre1", 900))
        with patch.object(decky_source.urllib.request, "build_opener",
                          return_value=mock_opener(FakeResponse(raw))):
            release = decky_source.fetch_release("stable")
        self.assertEqual(release.tag, "v3.3.1")
        self.assertEqual(release.release_id, 200)
        self.assertEqual(release.asset_id, 1000)
        self.assertEqual(release.url, stable_url)
        self.assertEqual(release.size, 300)
        self.assertEqual(release.sha256, "c" * 64)

    def test_stable_release_can_be_selected_from_second_page(self):
        first_url = "https://api.github.com/repos/SteamDeckHomebrew/decky-loader/releases?per_page=100"
        second_url = first_url + "&page=2"
        previews = [release_document(f"v2-pre{i}", i + 1, prerelease=True) for i in range(100)]
        first = FakeResponse(json.dumps(previews).encode(), headers={"Link": f'<{second_url}>; rel="next"'})
        second = FakeResponse(json.dumps([release_document("v1", 101)]).encode())
        opener = Mock()
        opener.open.side_effect = [first, second]

        with patch.object(decky_source.urllib.request, "build_opener", return_value=opener):
            release = decky_source.fetch_release("stable")

        self.assertEqual((release.tag, release.asset_id), ("v1", 1010))
        self.assertEqual([call.args[0].full_url for call in opener.open.call_args_list],
                         [first_url, second_url])

    def test_later_page_failure_does_not_select_partial_metadata(self):
        url = "https://api.github.com/repos/SteamDeckHomebrew/decky-loader/releases?per_page=100&page=2"
        first = FakeResponse(
            json.dumps([release_document("v1", 1)]).encode(),
            headers={"Link": f'<{url}>; rel="next"'},
        )
        opener = Mock()
        opener.open.side_effect = [first, FakeResponse(status=503)]

        with patch.object(decky_source.urllib.request, "build_opener", return_value=opener):
            with self.assertRaisesRegex(DeckyReleaseError, "Unexpected HTTP status: 503"):
                decky_source.fetch_release("stable")

        self.assertEqual(opener.open.call_count, 2)

    def test_metadata_failures_and_nonfinite_timeouts(self):
        cases = [
            ("json", FakeResponse(b"{"), None, None),
            ("utf8", FakeResponse(b"\xff"), None, None),
            ("status", FakeResponse(b"[]", status=503), None, None),
            ("url", None, urllib.error.URLError("down"), None),
            ("timeout", None, TimeoutError("slow"), None),
            ("incomplete", FakeResponse(b"[]"), None, http.client.IncompleteRead(b"")),
        ]
        for name, response, open_error, read_error in cases:
            with self.subTest(name=name):
                if read_error is not None:
                    response.read1 = Mock(side_effect=read_error)
                opener = mock_opener(response, open_error)
                with patch.object(decky_source.urllib.request, "build_opener", return_value=opener):
                    with self.assertRaises(DeckyReleaseError):
                        decky_source.fetch_release("preview")
        opener = mock_opener(FakeResponse(b"123456789"))
        with patch.object(decky_source, "MAX_METADATA_BYTES", 8):
            with patch.object(decky_source.urllib.request, "build_opener", return_value=opener):
                with self.assertRaises(DeckyReleaseError):
                    decky_source.fetch_release("preview")
        for timeout in (float("nan"), float("inf"), float("-inf")):
            with self.subTest(timeout=timeout), self.assertRaises(DeckyReleaseError):
                decky_source.fetch_release("preview", timeout=timeout)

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
