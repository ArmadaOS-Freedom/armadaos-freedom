"""Match the bundled Decky Loader to Steam's installed web UI."""

from __future__ import annotations

import json
import os
import re
import stat
import sys
import time
from pathlib import Path

from .decky_release import loader_ui, loader_version_is_newer

STEAMUI = Path("/var/home/armada/.local/share/Steam/steamui")
BUNDLES = Path("/usr/share/decky-loader")


def _read(path: Path, limit: int) -> bytes | None:
    # Steam may be replacing these user-owned files while this service runs.
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW)
        with os.fdopen(fd, "rb") as stream:
            if not stat.S_ISREG(os.fstat(fd).st_mode):
                return None
            data = stream.read(limit + 1)
            return data if len(data) <= limit else None
    except OSError:
        return None


def detect_ui(directory: Path = STEAMUI) -> str | None:
    index = _read(directory / "index.html", 4 << 20)
    library = _read(directory / "library.js", 64 << 20)
    if index is None or not library or not index.strip():
        return None
    module = any(
        re.search(rb"""\stype\s*=\s*["']?module\b""", tag.group(), re.I)
        for tag in re.finditer(rb"<script\b[^<>]*>", index, re.I)
    )
    chunks = b"webpackChunksteamui" in library
    if module == chunks:
        return None
    return "vite" if module else "webpack"


def _version(directory: Path) -> str:
    return (_read(directory / ".loader.version", 4096) or b"").decode("ascii", "replace").strip()


def choose_bundle(root: Path, track: str, ui: str) -> Path | None:
    best = None
    best_tag = ""
    best_track = False
    for directory in (root, root / "preview", root / f"compat-{ui}"):
        tag = _version(directory)
        if loader_ui(tag) != ui or not os.access(directory / "PluginLoader", os.X_OK):
            continue
        preferred = (track == "preview") == ("-" in tag)
        if best is None or preferred > best_track or (
            preferred == best_track and loader_version_is_newer(tag, best_tag)
        ):
            best, best_tag, best_track = directory, tag, preferred
    return best


def compatible_pin(ui: str | None, track: str) -> str | None:
    if ui is None:
        return None
    bundle = choose_bundle(BUNDLES, track, ui)
    return _version(bundle) if bundle else None


def seed_plan(root: Path, services: Path, track: str) -> str:
    installed = _version(services)
    current = loader_ui(installed) if os.access(services / "PluginLoader", os.X_OK) else None
    ui = detect_ui()
    if ui is None:
        preferred = root / "preview" if track == "preview" else root
        # Before Steam has bootstrapped, keep the normal first-install flow.
        # A partial Steam update must not switch the family of a working Loader.
        if not current or loader_ui(_version(preferred)) in (None, current):
            return "default"
        return "keep"
    bundle = choose_bundle(root, track, ui)
    if bundle is None:
        return "keep"
    action = "swap" if current != ui else "compare"
    return f"{action} {bundle}"


def migrate() -> None:
    from . import decky_channel
    from .decky_manager import DeckyManager
    from .decky_release import DeckyRelease
    from .decky_transaction import DeckyTransaction

    # Wait for the two files to agree across Steam's multi-file update.
    first = detect_ui()
    for _ in range(5):
        time.sleep(2)
        observed = detect_ui()
        if observed == first:
            break
        first = observed
    else:
        raise RuntimeError("Steam UI files are still changing")
    if first is None:
        return
    manager = DeckyManager()
    current = manager._executable_loader_version()
    if not current or loader_ui(current) == first:
        return
    track = decky_channel.current_track()
    bundle = choose_bundle(BUNDLES, track, first)
    if bundle is None:
        raise RuntimeError(f"No bundled Decky Loader for Steam's {first} UI")
    release = DeckyRelease(**json.loads((bundle / "release.json").read_text(encoding="utf-8")))
    if release.tag != _version(bundle):
        raise RuntimeError("Bundled Decky Loader version and release metadata disagree")
    if os.path.lexists(manager.state_dir / "pending.json"):
        # A pending journal belongs to the update service's recovery path.
        return
    manager._validate_or_create_state_dir(create=True)
    transaction = DeckyTransaction(manager.services_dir, manager.state_dir, manager.lock_path, manager.service)
    result = transaction.install(
        release, bundle / "PluginLoader", expected_track=track,
        read_executable_version=manager._executable_loader_version, only_ui_mismatch=True,
    )
    if result["state"] == "failed":
        raise RuntimeError(result["error"])


if __name__ == "__main__":
    if sys.argv[1:] == ["migrate"]:
        migrate()
    else:
        _, root, services, track = sys.argv
        print(seed_plan(Path(root), Path(services), track))
