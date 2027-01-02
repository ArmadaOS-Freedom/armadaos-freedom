"""Catalogue checks for the kernel and gamescope-session patch packages.

The tests are intentionally limited to the documented contract in each
package's PATCHES.md: an active series entry must have one catalogue record
with a source, every patch file that is not in the series must have a
catalogue record that says so, and the gamescope-session records must name
the files that actually exist.
"""

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

RECORD_START = re.compile(r"^- `(?P<path>[^`]+)`\s*$")
UPSTREAM_PREFIXES = ("http", "local", "unknown", "not submitted")


def parse_catalogue(path):
    """Return {repo-relative path: {source, upstream, notes}} in file order."""
    records = {}
    current = None
    for raw in path.read_text(encoding="utf-8").splitlines():
        match = RECORD_START.match(raw)
        if match:
            name = match.group("path")
            if name in records:
                raise AssertionError(f"duplicate catalogue record for {name}")
            current = {"source": "", "upstream": "", "notes": ""}
            records[name] = current
            continue
        if current is None or not raw.startswith("  "):
            continue
        key, separator, value = raw.strip().partition(":")
        if separator and key in current:
            current[key] = value.strip()
    return records


def parse_series(path):
    entries = []
    for raw in path.read_text(encoding="utf-8").splitlines():
        entry = raw.split("#", 1)[0].strip()
        if entry:
            entries.append(entry)
    return entries


class KernelCatalogueTest(unittest.TestCase):
    def setUp(self):
        self.package = ROOT / "packages" / "kernel"
        self.patch_dir = self.package / "patches"
        self.records = parse_catalogue(self.package / "PATCHES.md")
        self.active = parse_series(self.patch_dir / "series")

    def test_active_series_entries_are_documented(self):
        for entry in self.active:
            documented = f"patches/{entry}"
            self.assertIn(
                documented,
                self.records,
                f"{entry} is active in series but has no catalogue record",
            )
            self.assertTrue(
                self.records[documented]["source"],
                f"{documented} has no source",
            )
            self.assertTrue(
                (self.patch_dir / entry).is_file(),
                f"{entry} is active in series and documented but the patch "
                f"file is missing: {documented}",
            )

    def test_linux_74_series_and_sources(self):
        root = self.patch_dir / "7.4"
        queues = {p.parent.name: p for p in root.glob("*/series")}
        self.assertIn("common", queues)
        if len(queues) == 1:
            self.assertTrue((self.package / "overlays/wuji-dvt2/7.4/series").is_file())
        self.assertLessEqual(set(queues), {"common", "tb322fc", "tb323fu", "tb710fu"})
        active = set()
        for name, series in queues.items():
            records = parse_catalogue(series.parent / "PATCHES.md")
            files = {p.relative_to(self.package).as_posix()
                     for p in series.parent.glob("*.patch")}
            self.assertEqual(set(records), files, name)
            entries = parse_series(series)
            self.assertTrue(entries, name)
            local = set()
            for entry in entries:
                patch = self.patch_dir / entry
                self.assertNotIn(patch.name, active, entry)
                active.add(patch.name)
                self.assertTrue(patch.is_file(), entry)
                key = f"patches/{entry}"
                if patch.parent == self.patch_dir:
                    record = self.records[key]
                else:
                    self.assertEqual(patch.parent, series.parent, entry)
                    local.add(key)
                    record = records[key]
                self.assertTrue(record["source"], entry)
                self.assertTrue(record["upstream"].startswith(UPSTREAM_PREFIXES), entry)
            self.assertEqual(local, files, name)

    def test_wuji_74_overlay_queues_can_follow_common(self):
        entries = [
            self.patch_dir / entry
            for entry in parse_series(self.patch_dir / "7.4/common/series")
        ]
        for name, queue in (("wuji-dvt2", "sm8850.series"),
                            ("wuji-dvt2", "series"),
                            ("wuji-dvt2-cellular", "series")):
            overlay = self.package / "overlays" / name
            series = parse_series(overlay / "7.4" / queue)
            self.assertTrue(series, name)
            entries.extend(overlay / entry for entry in series)
        self.assertEqual(len(entries), len({entry.name for entry in entries}))
        self.assertTrue(all(entry.is_file() for entry in entries))

    def test_linux_74_keeps_shared_hardware_fixes(self):
        # Elden and Baldur use the same AW86937 and NT36536 drivers.
        # Both also use the range-scan path with the older QCA firmware.
        # All three boards can bind to the SM8650 LPASS pinctrl driver.
        # Elden and Baldur also use the shared MSM DisplayPort code.
        root = self.patch_dir / "7.4"
        common = parse_series(root / "common/series")
        legacy = parse_series(self.patch_dir / "series")
        groups = (
            tuple(f"0208{letter}-" for letter in "abcdefghijklm"),
            ("0166-input-nt36536-", "0167-input-nt36536-", "0167a-Input-nt36536-"),
            ("0185-iio-thermal-qcom-", "0258-power-supply-battmgr-"),
            ("0188-wifi-ath12k-", "0188a-wifi-ath12k-"),
            ("0246-clk-qcom-gdsc-",),
            ("0213-clk-qcom-branch-", "0216-phy-qcom-qmp-",
             "0218-drm-msm-dp-", "0219-drm-msm-dp-"),
            ("0565-pinctrl-qcom-",),
        )
        for prefixes in groups:
            with self.subTest(prefixes=prefixes):
                expected = [entry for entry in legacy if entry.startswith(prefixes)]
                actual = [entry for entry in common if entry.startswith(prefixes)]
                self.assertGreaterEqual(len(expected), len(prefixes))
                self.assertEqual(actual, expected)

    def test_infinity_74_series(self):
        overlay = self.package / "overlays/infinity"
        entries = parse_series(overlay / "7.4/series")
        self.assertTrue(entries)
        self.assertEqual(len(entries), len({Path(entry).name for entry in entries}))
        for entry in entries:
            self.assertTrue((overlay / entry).is_file(), entry)
        self.assertEqual({p for p in (overlay / "7.4").glob("*.patch")},
                         {overlay / e for e in entries if e.startswith("7.4/")})

    def test_upstream_values_are_recognisable(self):
        for name, record in self.records.items():
            upstream = record["upstream"]
            if not upstream:
                continue
            self.assertTrue(
                upstream.startswith(UPSTREAM_PREFIXES),
                f"{name} has an unrecognised upstream value: {upstream}",
            )

    def test_inactive_documented_patches_are_marked(self):
        active = set(self.active)
        for path in sorted(self.patch_dir.glob("*.patch")):
            if path.name in active:
                continue
            documented = f"patches/{path.name}"
            self.assertIn(
                documented,
                self.records,
                f"{path.name} is present in patches but has no catalogue record",
            )
            self.assertIn(
                "not enabled",
                self.records[documented]["notes"].lower(),
                f"{documented} is present but not in series and is not marked "
                "as not enabled",
            )


class GamescopeCatalogueTest(unittest.TestCase):
    def setUp(self):
        self.package = ROOT / "packages" / "gamescope-session"
        self.patch_dir = self.package / "patches"
        self.records = parse_catalogue(self.package / "PATCHES.md")

    def test_documented_files_match_the_patch_directory(self):
        actual = {path.name for path in self.patch_dir.glob("*.patch")}
        documented = {
            name.split("/", 1)[1]
            for name in self.records
            if name.startswith("patches/")
        }
        self.assertEqual(
            actual,
            documented,
            "gamescope-session PATCHES.md does not match the patch files",
        )
        for name in documented:
            self.assertTrue(
                self.records[f"patches/{name}"]["source"],
                f"patches/{name} has no source",
            )


if __name__ == "__main__":
    unittest.main()
