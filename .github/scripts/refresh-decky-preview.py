#!/usr/bin/env python3
"""Refresh a pinned Decky Loader ARM64 release tag from GitHub releases JSON.

Reads the current pin, selects the newest eligible release for the requested track from the
release list, compares it against the pinned release fetched directly by tag,
and rewrites the pin only when the new release advances (newer published_at, or
equal date with larger release id). Prints the resulting tag on stdout only when
the pin advances; otherwise the script is a strict no-op that prints nothing.
"""

from __future__ import annotations

import argparse
from datetime import datetime
import json
from pathlib import Path
import sys

from updates.decky_release import DeckyRelease, DeckyReleaseError, select_release

REPO_ROOT = Path(__file__).resolve().parents[2]


def _read_pin(pin_path: Path) -> str:
    raw = pin_path.read_text(encoding="utf-8")
    tag = raw.rstrip("\n")
    if not tag or "\n" in tag or "\r" in tag or tag != raw.split("\n", 1)[0]:
        raise SystemExit("Pin file must contain exactly one non-empty line")
    return tag


def _compare(a: DeckyRelease, b: DeckyRelease) -> int:
    ta = datetime.fromisoformat(a.published_at.replace("Z", "+00:00"))
    tb = datetime.fromisoformat(b.published_at.replace("Z", "+00:00"))
    if ta != tb:
        return -1 if ta < tb else 1
    if a.release_id != b.release_id:
        return -1 if a.release_id < b.release_id else 1
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("releases_json", type=Path, help="GitHub releases JSON list")
    parser.add_argument("pinned_json", type=Path, help="GitHub pinned release JSON object")
    parser.add_argument("--track", choices=("stable", "preview"), default="preview")
    args = parser.parse_args()
    pin_path = REPO_ROOT / "build_files" / f"decky-{args.track}-version"

    try:
        data = json.loads(args.releases_json.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        print(f"error: cannot read releases JSON: {exc}", file=sys.stderr)
        return 1

    try:
        pinned_doc = json.loads(args.pinned_json.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        print(f"error: cannot read pinned release JSON: {exc}", file=sys.stderr)
        return 1
    if not isinstance(pinned_doc, dict):
        print("error: pinned release JSON must be an object", file=sys.stderr)
        return 1

    try:
        pin = _read_pin(pin_path)
    except OSError as exc:
        print(f"error: cannot read pin: {exc}", file=sys.stderr)
        return 1

    try:
        latest = select_release(data, track=args.track, require_arm64=True)
        current = select_release([pinned_doc], track=args.track, pinned_tag=pin)
    except DeckyReleaseError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1

    if current.tag != pin:
        print(
            f"error: pinned tag {pin!r} resolved to {current.tag!r}",
            file=sys.stderr,
        )
        return 1

    if latest.tag == pin:
        # Identical release: strict no-op, no rewrite, no stdout.
        return 0

    cmp = _compare(latest, current)
    if cmp > 0:
        pin_path.write_text(latest.tag + "\n", encoding="utf-8")
        print(latest.tag)
        return 0
    if cmp == 0:
        print(
            f"error: candidate {latest.tag!r} equal to pin {pin!r}",
            file=sys.stderr,
        )
        return 1

    print(
        f"error: refusing downgrade from {pin!r} to {latest.tag!r}",
        file=sys.stderr,
    )
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
