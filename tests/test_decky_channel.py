import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "system_files" / "usr" / "lib" / "armada"))

from updates import decky_channel


class TestDeckyChannel(unittest.TestCase):
    def test_tracks_follow_effective_system_channel(self):
        for channel, track in (
            ("stable", "stable"),
            ("beta", "preview"),
            ("testing", "preview"),
            ("preview", "preview"),
            ("", "stable"),
        ):
            with self.subTest(channel=channel), mock.patch.object(
                decky_channel.armada_os, "update_target", return_value=("freedom", channel),
            ):
                self.assertEqual(decky_channel.current_track(), track)
