import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

from test_decky_release import rel

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ".github/scripts/refresh-decky-preview.py"


class TestDeckyRefresh(unittest.TestCase):
    def setUp(self):
        workspace = tempfile.TemporaryDirectory()
        self.addCleanup(workspace.cleanup)
        self.root = Path(workspace.name)
        self.script = self.root / SCRIPT
        self.script.parent.mkdir(parents=True)
        shutil.copyfile(ROOT / SCRIPT, self.script)
        (self.root / "build_files").mkdir()
        self.stable = rel(1, "v3.3.1", "2026-10-20T00:00:00Z", prerelease=False)
        self.preview = rel(2, "v3.3.1-pre1", "2026-10-18T00:00:00Z")
        self.pin("stable").write_text(self.stable["tag_name"] + "\n")
        self.pin("preview").write_text(self.preview["tag_name"] + "\n")

    def pin(self, track):
        return self.root / "build_files" / f"decky-{track}-version"

    def refresh(self, releases, pinned, *options):
        latest = self.root / "releases.json"
        current = self.root / "pinned.json"
        latest.write_text(json.dumps(releases))
        current.write_text(json.dumps(pinned))
        return subprocess.run(
            [sys.executable, str(self.script), str(latest), str(current), *options],
            capture_output=True, text=True,
            env={**os.environ, "PYTHONPATH": str(ROOT / "system_files/usr/lib/armada")},
        )

    def test_tracks_advance_independently_and_preview_is_default(self):
        stable = rel(4, "v3.4.0", "2026-11-19T00:00:00Z", prerelease=False)
        preview = rel(5, "v3.5.0-pre1", "2026-11-20T00:00:00Z")
        releases = [self.stable, self.preview, preview, stable]
        result = self.refresh(releases, self.stable, "--track", "stable")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, "v3.4.0\n")
        self.assertEqual(self.pin("stable").read_text(), "v3.4.0\n")
        self.assertEqual(self.pin("preview").read_text(), "v3.3.1-pre1\n")
        newer_stable = rel(6, "v3.5.0", "2026-11-21T00:00:00Z", prerelease=False)
        result = self.refresh([*releases, newer_stable], self.preview)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, "v3.5.0-pre1\n")
        self.assertEqual(self.pin("preview").read_text(), "v3.5.0-pre1\n")
        self.assertEqual(self.pin("stable").read_text(), "v3.4.0\n")

    def test_current_stable_is_no_op(self):
        pin = self.pin("stable")
        os.utime(pin, (1, 1))
        before = pin.stat().st_mtime_ns
        result = self.refresh([self.stable, self.preview], self.stable, "--track", "stable")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, "")
        self.assertEqual(pin.stat().st_mtime_ns, before)

    def test_stable_refuses_wrong_class_and_downgrades(self):
        older = rel(3, "v3.3.0", "2026-10-01T00:00:00Z", prerelease=False)
        with self.subTest("wrong pinned class"):
            result = self.refresh([self.stable], {**self.stable, "prerelease": True}, "--track", "stable")
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("No pinned release found for tag v3.3.1", result.stderr)
            self.assertEqual(self.pin("stable").read_text(), "v3.3.1\n")
        with self.subTest("older available stable"):
            result = self.refresh([older, self.preview], self.stable, "--track", "stable")
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("refusing downgrade", result.stderr)
            self.assertEqual(self.pin("stable").read_text(), "v3.3.1\n")


if __name__ == "__main__":
    unittest.main()
