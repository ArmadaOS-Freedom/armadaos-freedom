"""Decky launch-wrapper declarations and unprivileged game dispatch."""

import json
import os
import pathlib
import stat
import sys
from contextlib import contextmanager

MAX_METADATA_BYTES = 256 * 1024
WRAPPED_ENV = "ARMADA_LAUNCH_WRAPPED"


@contextmanager
def _directory(name, parent=None):
    fd = os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=parent)
    try:
        yield fd
    finally:
        os.close(fd)


def _read_object(name, parent):
    # Control reads this metadata too. Read only bounded, regular files in the
    # Decky tree; never follow symlinks within that tree or open a wrapper here.
    fd = os.open(name, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW, dir_fd=parent)
    with os.fdopen(fd, "rb") as f:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise ValueError("not a regular metadata file")
        raw = f.read(MAX_METADATA_BYTES + 1)
    if len(raw) > MAX_METADATA_BYTES:
        raise ValueError("metadata too large")
    data = json.loads(raw.decode("utf-8"))
    if not isinstance(data, dict):
        raise ValueError("metadata must be an object")
    return data


def _disabled_plugins(decky):
    try:
        with _directory("settings", decky) as settings:
            disabled = _read_object("loader.json", settings).get("disabled_plugins", [])
    except FileNotFoundError:
        return set()
    except (OSError, ValueError, RecursionError):
        return None
    if not isinstance(disabled, list):
        return None
    return {name for name in disabled if isinstance(name, str)}


def _member(data, key):
    value = data.get(key)
    return value if isinstance(value, dict) else {}


def _declared(home, *, dispatch=False):
    home = pathlib.Path(home)
    plugins = []
    try:
        with _directory(home) as user, _directory("homebrew", user) as decky:
            disabled = _disabled_plugins(decky)
            if dispatch and disabled is None:
                return []
            with _directory("plugins", decky) as directory:
                for folder in sorted(os.listdir(directory)):
                    try:
                        with _directory(folder, directory) as plugin:
                            data = _read_object("plugin.json", plugin)
                    except (OSError, ValueError, RecursionError):
                        continue
                    wrapper = _member(_member(data, "armada"), "launch").get("wrapper")
                    if not isinstance(wrapper, str) or not wrapper or "\0" in wrapper:
                        continue
                    name = data.get("name")
                    if not isinstance(name, str) or not name:
                        name = folder
                    base = home if wrapper.startswith("~/") else home / "homebrew/plugins" / folder
                    plugins.append({
                        "name": name,
                        "wrapper": wrapper,
                        "path": str(base / wrapper.removeprefix("~/")),
                        "disabled": disabled is not None and name in disabled,
                    })
    except OSError:
        pass
    return plugins


def declared(home):
    """Return metadata, even for disabled plugins and unavailable wrappers."""
    return _declared(home)


def launch_option_tokens(plugin):
    """Exact old Steam launch-option tokens Control can remove."""
    path = plugin["path"]
    tokens = {path}
    if plugin["wrapper"].startswith("~/"):
        tokens.add(plugin["wrapper"])
    # /home is a symlink to /var/home, and plugins write either one.
    if path.startswith("/var/home/"):
        tokens.add(path.removeprefix("/var"))
    elif path.startswith("/home/"):
        tokens.add("/var" + path)
    if plugin["wrapper"] == "~/.lsfg":
        tokens |= {str(pathlib.Path(token).with_name("lsfg")) for token in tokens}
    return sorted(tokens)


def exec_wrappers(launcher, args):
    """Exec the wrapper chain before the launcher's per-game settings pass."""
    if os.getuid() == 0 or os.geteuid() != os.getuid():
        return
    if os.environ.pop(WRAPPED_ENV, None) is not None:
        return

    launcher = os.path.abspath(launcher)
    wrappers = []
    for plugin in _declared(pathlib.Path.home(), dispatch=True):
        if plugin["disabled"]:
            continue
        path = plugin["path"]
        try:
            if os.access(path, os.X_OK) and os.path.isfile(path) and not os.path.samefile(path, launcher):
                wrappers.append(path)
        except (OSError, ValueError):
            continue

    # Only the chain sees the marker; re-entry removes it before applying settings.
    env = {**os.environ, WRAPPED_ENV: "1"}
    for index, wrapper in enumerate(wrappers):
        try:
            os.execve(wrapper, [*wrappers[index:], launcher, *args], env)
        except OSError as exc:
            print(f"armada-game-launch: skipping wrapper {wrapper!r}: {exc}", file=sys.stderr)
