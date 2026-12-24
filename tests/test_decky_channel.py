import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "system_files" / "usr" / "lib" / "armada"))

from updates import channel_selection, decky_channel


class TestDeckyChannel(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.state_path = Path(directory.name) / "update-channel"
        patcher = mock.patch.object(channel_selection, "DEFAULT_STATE_PATH", self.state_path)
        patcher.start()
        self.addCleanup(patcher.stop)

    @unittest.skipUnless(os.geteuid() == 0, "requires root-owned channel state")
    def test_saved_channel_works_without_an_ostree_origin(self):
        with mock.patch.object(decky_channel.armada_os, "update_target", return_value=("", "")) as target:
            for channel, track in (("stable", "stable"), ("beta", "preview"), ("testing", "preview")):
                with self.subTest(channel=channel):
                    self.state_path.write_text(f"{channel}\n", encoding="ascii")
                    self.assertEqual(decky_channel.current_track(), track)
            target.assert_not_called()

    @unittest.skipUnless(os.geteuid() == 0, "requires root-owned channel state")
    def test_empty_placeholder_falls_back_to_the_booted_channel(self):
        self.state_path.touch(mode=0o644)
        with mock.patch.object(decky_channel.armada_os, "update_target", return_value=("freedom", "beta")) as target:
            self.assertEqual(decky_channel.current_track(), "preview")
            target.assert_called_once_with(timeout=10)

        self.state_path.chmod(0o666)
        with mock.patch.object(decky_channel.armada_os, "update_target") as target:
            with self.assertRaises(decky_channel.ChannelLookupError):
                decky_channel.current_track()
            target.assert_not_called()

    def test_invalid_saved_channel_reports_an_error_without_using_the_origin(self):
        self.state_path.write_text("nightly\n", encoding="ascii")
        with mock.patch.object(decky_channel.armada_os, "update_target") as target:
            with self.assertRaises(decky_channel.ChannelLookupError):
                decky_channel.current_track()
            target.assert_not_called()

    def test_tracks_follow_effective_system_channel(self):
        for channel, track in (
            ("stable", "stable"),
            ("beta", "preview"),
            ("testing", "preview"),
            ("preview", "preview"),
        ):
            with self.subTest(channel=channel), mock.patch.object(
                decky_channel.armada_os, "update_target", return_value=("freedom", channel),
            ):
                self.assertEqual(decky_channel.current_track(), track)

    def test_unavailable_or_invalid_update_target_has_no_track(self):
        for target in (("", ""), ("freedom", ""), ("freedom", "unknown"), ("", "stable")):
            with self.subTest(target=target), mock.patch.object(
                decky_channel.armada_os, "update_target", return_value=target,
            ):
                with self.assertRaises(decky_channel.ChannelLookupError):
                    decky_channel.current_track()
