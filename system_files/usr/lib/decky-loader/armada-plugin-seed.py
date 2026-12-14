#!/usr/bin/env python3
"""Seed image plugins without discarding updates or edits made by the user."""

import glob
import hashlib
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile

SKIP_DIRS = {"__pycache__"}
SKIP_SUFFIXES = (".pyc", ".pyo")
VERSION_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._+~-]{0,63}$")
IMAGE_PLUGINS = "/usr/share/decky-plugins"


def file_digest(path):
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 16), b""):
            digest.update(chunk)
    return digest.hexdigest()


def collect(root, relative, entries):
    with os.scandir(os.path.join(root, relative) if relative else root) as scan:
        items = sorted(scan, key=lambda item: item.name)
    for item in items:
        rel = item.name if not relative else relative + "/" + item.name
        if item.is_symlink():
            entries.append((rel, "link", os.readlink(item.path), None))
        elif item.is_dir(follow_symlinks=False):
            if item.name not in SKIP_DIRS:
                collect(root, rel, entries)
        elif item.is_file(follow_symlinks=False):
            if item.name.endswith(SKIP_SUFFIXES):
                continue
            mode = stat.S_IMODE(item.stat(follow_symlinks=False).st_mode)
            entries.append((rel, "file", file_digest(item.path), mode))


def tree_entries(root):
    entries = []
    collect(root, "", entries)
    return entries


def entries_digest(entries, executable=None):
    digest = hashlib.sha256()
    for rel, kind, value, mode in sorted(entries):
        if kind == "file":
            is_executable = mode & 0o111 if executable is None else executable
            value += "+x" if is_executable else "-x"
        digest.update(("%s\0%s\0%s\0" % (kind, rel, value)).encode("utf-8", "surrogateescape"))
    return digest.hexdigest()


def tree_digest(root):
    return entries_digest(tree_entries(root))


def decky_permissions(entries):
    return all(kind != "file" or mode == 0o755 for _, kind, _, mode in entries)


def retained_image_plugins(source):
    if os.path.normpath(source) != IMAGE_PLUGINS:
        return ()
    return glob.glob("/sysroot/ostree/deploy/*/deploy/*" + IMAGE_PLUGINS)


def plugin_version(path):
    for name in ("package.json", "plugin.json"):
        try:
            with open(os.path.join(path, name), "rb") as handle:
                data = json.load(handle)
        except (OSError, ValueError):
            continue
        if isinstance(data, dict):
            version = data.get("version")
            if isinstance(version, str) and VERSION_RE.fullmatch(version):
                return version
    return None


def compare_versions(left, right):
    if left == right:
        return 0
    # Same prerelease ordering as the loader: sort -V with '-' mapped to '~'.
    left_sort = left.replace("-", "~")
    right_sort = right.replace("-", "~")
    if left_sort == right_sort:
        return 0
    result = subprocess.run(
        ["sort", "-V"],
        input=left_sort + "\n" + right_sort + "\n",
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        universal_newlines=True,
        check=True,
    )
    lines = result.stdout.splitlines()
    if lines[1] == left_sort and lines[0] == right_sort:
        return 1
    if lines[1] == right_sort and lines[0] == left_sort:
        return -1
    return 0


def load_state(path):
    try:
        with open(path, "r", encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, ValueError):
        return {}
    if not isinstance(data, dict):
        return {}
    return {k: v for k, v in data.items() if isinstance(k, str) and isinstance(v, str)}


def save_state(path, state):
    directory = os.path.dirname(path) or "."
    os.makedirs(directory, exist_ok=True)
    handle, tmp = tempfile.mkstemp(prefix=".armada-plugin-seed-", dir=directory)
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as out:
            json.dump(state, out, indent=2, sort_keys=True)
            out.write("\n")
        os.chmod(tmp, 0o644)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def replace_plugin(source, target):
    parent = os.path.dirname(target)
    staging = tempfile.mkdtemp(prefix=".armada-seed-", dir=parent)
    staged = os.path.join(staging, "plugin")
    try:
        shutil.copytree(source, staged, symlinks=True)
        if os.path.isdir(target) and not os.path.islink(target):
            shutil.rmtree(target)
        elif os.path.lexists(target):
            os.unlink(target)
        os.replace(staged, target)
    finally:
        shutil.rmtree(staging, ignore_errors=True)


def matches_recorded(name, entries, digest, normalized, state, retained_images):
    recorded = state.get(name)
    if recorded == digest:
        return True
    if recorded is None or not normalized:
        return False
    if state.get(name + "/decky-755") == recorded + ":" + digest:
        return True
    # Legacy records only pinned the original fingerprint. The old bundle had
    # no executable files in the common case. For mixed modes, verify the
    # retained image against that same fingerprint before trusting its contents.
    if entries_digest(entries, executable=False) == recorded:
        return True
    for image in retained_images:
        previous = os.path.join(image, name)
        if os.path.isdir(previous):
            original = tree_entries(previous)
            if (entries_digest(original) == recorded
                    and entries_digest(original, executable=True) == digest):
                return True
    return False


def sync_plugin(name, source, target, state, retained_images=()):
    mirror = tree_entries(source)
    mirror_digest = entries_digest(mirror)
    decky_digest = entries_digest(mirror, executable=True)
    if not os.path.lexists(target):
        replace_plugin(source, target)
    elif os.path.islink(target):
        # A link out of the plugins tree belongs to the user.
        return
    else:
        entries = tree_entries(target)
        installed_digest = entries_digest(entries)
        normalized = decky_permissions(entries)
        if installed_digest != mirror_digest and not (normalized and installed_digest == decky_digest):
            installed = plugin_version(target)
            bundled = plugin_version(source)
            recorded = state.get(name)
            if installed and bundled and compare_versions(installed, bundled) > 0:
                return
            if matches_recorded(name, entries, installed_digest, normalized, state, retained_images):
                replace_plugin(source, target)
            elif recorded is None and installed and bundled and compare_versions(bundled, installed) > 0:
                replace_plugin(source, target)
            else:
                return
    # Keep the original receipt readable by the seeder in rollback deployments.
    state[name] = mirror_digest
    state[name + "/decky-755"] = mirror_digest + ":" + decky_digest


def main(argv):
    if len(argv) != 4:
        sys.stderr.write("usage: armada-plugin-seed.py <image-dir> <plugins-dir> <state-json>\n")
        return 2
    source, plugins_dir, state_path = argv[1:4]
    if not os.path.isdir(source):
        return 0
    state = load_state(state_path)
    before = dict(state)
    retained_images = retained_image_plugins(source)
    for name in sorted(os.listdir(source)):
        plugin_src = os.path.join(source, name)
        if not os.path.isdir(plugin_src):
            continue
        sync_plugin(name, plugin_src, os.path.join(plugins_dir, name), state, retained_images)
    if state != before:
        save_state(state_path, state)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
