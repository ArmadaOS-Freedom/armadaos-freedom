#!/usr/bin/python3
"""Follow Denial's language until the user picks a separate Android locale."""
import json
import os
from pathlib import Path
import socket
import struct
import subprocess
import tempfile


def denial_language(preference, messages):
    if preference == "system":
        language = messages.split(".")[0].replace("-", "_").lower().split("_")[0]
        return {"zh": "zh-Hans-CN", "en": "en-US"}.get(language)
    return {"english": "en-US", "simplifiedChinese": "zh-Hans-CN"}.get(preference)


def run(*args, timeout=12):
    return subprocess.check_output(args, text=True, timeout=timeout).strip()


def transport():
    # The packaged cell has a fixed lease. Never enumerate USB or select the
    # default ADB device. A pre-existing, unrelated ADB server is not ours.
    route = run("ip", "-4", "route", "get", "10.177.0.2").split()
    if route[:3] != ["10.177.0.2", "dev", f"dlh{os.getuid()}"]:
        raise RuntimeError("DroidLoom network is not active")
    pid = run("systemctl", "--user", "show", "droidloom-adb-server.service",
              "-p", "MainPID", "--value")
    listener = run("ss", "-H", "-lntp", "sport = :5037")
    if not pid.isdigit() or pid == "0" or not any(
            "127.0.0.1:5037" in line and f'"adb",pid={pid},' in line
            for line in listener.splitlines()):
        raise RuntimeError("DroidLoom does not own the loopback ADB server")
    return ("adb", "-H", "127.0.0.1", "-P", "5037", "-s", "10.177.0.2:5555")


def android(*args):
    shell = (*transport(), "shell")
    if run(*shell, "getprop", "ro.product.name") != "droidloom_wuji":
        raise RuntimeError("Unexpected Android image")
    return run(*shell, *args)


def sync(wanted, state):
    if not wanted:
        return
    current = android("cmd", "locale", "get-device-locale")
    saved = android("settings", "get", "system", "system_locales")
    try:
        previous = state.read_text().strip()
    except FileNotFoundError:
        previous = None
    # A new image has no persisted selection. A different selection or a
    # multilingual list belongs to the Android user.
    if saved not in ("", "null") and (current != previous or saved != current):
        return
    if current != wanted:
        android("cmd", "locale", "set-device-locale", wanted)
        if android("cmd", "locale", "get-device-locale") != wanted:
            raise RuntimeError("Android did not apply the requested locale")
    if previous != wanted:
        state.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(mode="w", dir=state.parent, delete=False) as f:
            f.write(wanted + "\n")
        os.replace(f.name, state)
        print("DroidLoom language follows Denial:", wanted, flush=True)


def messages_locale(peer):
    # The Denial launcher can select LC_MESSAGES without changing Plasma,
    # Gamescope or the systemd user manager's environment.
    pid, uid, _ = struct.unpack("3i", peer.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))
    if uid != os.getuid():
        raise RuntimeError("Unexpected Denial socket owner")
    environ = (Path("/proc") / str(pid) / "environ").read_bytes().split(b"\0")
    for key in (b"LC_ALL=", b"LC_MESSAGES=", b"LANG="):
        for item in environ:
            if item.startswith(key) and len(item) > len(key):
                return item[len(key):].decode("ascii", "replace")
    return ""


def watch():
    home = Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local/state")
    marker = home / "droidloom/armada-locale"
    run("droidloomctl", "wait", timeout=150)
    # Android can finish booting before the app catalog attaches its ADB transport.
    run(*transport(), "wait-for-device", timeout=30)
    with socket.socket(socket.AF_UNIX) as peer:
        peer.connect(os.environ["DENIAL_SOCKET"])
        messages = messages_locale(peer)
        peer.sendall(b'{"version":1,"id":1,"method":"settings.document.subscribe"}\n')
        preference = None
        with peer.makefile("rb") as stream:
            for line in stream:
                event = json.loads(line)
                if event.get("ok") is not True:
                    raise RuntimeError("Denial settings subscription failed")
                settings = json.loads(event["result"]["document"])
                choice = settings.get("localization", {}).get("locale", "system")
                if choice != preference:
                    sync(denial_language(choice, messages), marker)
                    preference = choice
        raise ConnectionError("Denial closed the language subscription")


if __name__ == "__main__":
    watch()
