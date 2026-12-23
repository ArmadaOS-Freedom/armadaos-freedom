# SPDX-License-Identifier: GPL-3.0-or-later
"""Print an optional refresh-rate hint for the current fullscreen mpv window."""

import argparse
import math
import os
from pathlib import Path
import re
import stat
import subprocess


def playback_rate(report, pid):
    try:
        fd = os.open(report, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, "rb") as stream:
            info = os.fstat(stream.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid():
                return None
            data = stream.read(513)
        if len(data) > 512 or not data.endswith(b"\n"):
            return None
        fields = {}
        for line in data.splitlines():
            key, value = line.split(b"=", 1)
            if key in fields:
                return None
            fields[key] = value
        if fields[b"pid"] != pid.encode("ascii"):
            return None
        if any(fields[key] != b"1" for key in (b"playing", b"fullscreen", b"focused")):
            return None
        if any(fields[key] != b"0" for key in (b"osd", b"danmaku")):
            return None
        fps = float(fields[b"fps"])
        if not math.isfinite(fps) or fps < 1:
            return None

        process = Path("/proc") / pid
        if process.stat().st_uid != info.st_uid:
            return None
        # State is field 3 and start time is field 22. The name can contain ")".
        _, _, tail = (process / "stat").read_bytes().rpartition(b") ")
        proc_fields = tail.split()
        if proc_fields[0] in (b"T", b"t", b"X", b"x", b"Z"):
            return None
        if fields[b"starttime_ticks"] == proc_fields[19]:
            return fps
    except (OSError, ValueError, KeyError, IndexError):
        return None
    return None


def refresh_hint(runtime, ceiling, modes):
    if not runtime or ceiling <= 0:
        return 0
    try:
        active = []
        for report in (Path(runtime) / "y700-video").iterdir():
            match = re.fullmatch(r"mpv-([1-9][0-9]{0,9})", report.name)
            if match:
                fps = playback_rate(report, match[1])
                if fps is not None:
                    active.append(fps)
        if len(active) != 1:
            return 0
    except OSError:
        return 0

    fps, = active
    return select_refresh_rate(fps, ceiling, modes)


def select_refresh_rate(fps, ceiling, modes):
    for mode in sorted(mode for mode in modes if 0 < mode <= ceiling):
        # Allow the fractional broadcast rates (e.g. 23.976 fps on 120 Hz).
        frames = max(1, round(mode / fps))
        if abs(mode - frames * fps) > mode * 0.0015:
            continue
        return mode
    return 0


def play_in_plasma(mpv_args):
    runtime = os.environ.get("XDG_RUNTIME_DIR")
    desktop = os.environ.get("XDG_CURRENT_DESKTOP", "").split(":")
    mpv = ["mpv", *mpv_args]
    if not runtime or "KDE" not in desktop or not os.environ.get("WAYLAND_DISPLAY"):
        return subprocess.call(mpv)
    try:
        compatible = Path("/sys/firmware/devicetree/base/compatible").read_bytes()
    except OSError:
        return subprocess.call(mpv)
    if b"lenovo,baldur" not in compatible.split(b"\0"):
        return subprocess.call(mpv)

    return play_with_refresh(runtime, mpv)


def play_with_refresh(runtime, mpv):
    import signal
    from gi.repository import Gio, GLib

    # A private connection ties the suggestion's lifetime to this wrapper.
    # It can be closed even if the player is still running.
    bus = None
    try:
        address = Gio.dbus_address_get_for_bus_sync(Gio.BusType.SESSION, None)
        bus = Gio.DBusConnection.new_for_address_sync(
            address, Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT
            | Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION, None, None
        )
        bus.set_exit_on_close(False)
        owner, = bus.call_sync(
            "org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus",
            "GetNameOwner", GLib.Variant("(s)", ("org.kde.KWin",)),
            GLib.VariantType.new("(s)"), Gio.DBusCallFlags.NONE, 1000, None
        ).unpack()
        directory = Path(runtime) / "y700-video"
        directory.mkdir(mode=0o700, exist_ok=True)
        monitor = Gio.File.new_for_path(str(directory)).monitor_directory(Gio.FileMonitorFlags.WATCH_MOVES, None)
    except (OSError, GLib.Error):
        if bus and not bus.is_closed():
            bus.close_sync(None)
        return subprocess.call(mpv)

    script = Path(__file__).with_name("y700-video-state.lua")
    process = Gio.Subprocess.new([mpv[0], f"--script={script}", *mpv[1:]], Gio.SubprocessFlags.STDIN_INHERIT)
    pid = int(process.get_identifier())
    report = directory / f"mpv-{pid}"
    loop = GLib.MainLoop()
    owned = False
    previous = None

    def ask(hz):
        return bus.call_sync(owner, "/KWin", "org.kde.KWin", "setVideoRefreshRate",
                             GLib.Variant("(ii)", (pid, hz)), GLib.VariantType.new("(b)"),
                             Gio.DBusCallFlags.NO_AUTO_START, 2000, None).unpack()[0]

    def changed(_monitor=None, file=None, other=None, _event=None):
        nonlocal previous, owned
        if file and all(item is None or item.get_basename() != report.name for item in (file, other)):
            return
        if bus.is_closed():
            return
        fps = playback_rate(report, str(pid))
        hint = select_refresh_rate(fps, 120, (60, 120)) if fps is not None else 0
        if hint == previous:
            return
        previous = hint
        try:
            if hint and ask(hint):
                owned = True
            elif owned:
                ask(0)
        except GLib.Error:
            bus.close_sync(None)

    def forward(sig):
        process.send_signal(sig)
        return True

    signals = [GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, sig, forward, sig)
               for sig in (signal.SIGINT, signal.SIGTERM)]
    monitor.connect("changed", changed)
    process.wait_async(None, lambda *_args: loop.quit())
    try:
        changed()
        loop.run()
    finally:
        for source in signals:
            GLib.source_remove(source)
        monitor.cancel()
        if not bus.is_closed():
            bus.close_sync(None)
    if process.get_if_signaled():
        return 128 + process.get_term_sig()
    return process.get_exit_status()



def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--auto-max-hz", type=int, default=0, metavar="HZ",
                        help="enable hints up to this automatic refresh ceiling")
    parser.add_argument("--mode-hz", type=int, action="append", default=[], metavar="HZ",
                        help="refresh rate eligible on the active internal output (repeatable)")
    parser.add_argument("--play", nargs=argparse.REMAINDER, metavar="MPV_ARG",
                        help="enable temporary refresh matching for this mpv invocation")
    args = parser.parse_args()
    if args.play is not None:
        if not args.play:
            parser.error("--play requires mpv arguments")
        raise SystemExit(play_in_plasma(args.play))
    print(refresh_hint(os.environ.get("XDG_RUNTIME_DIR"), args.auto_max_hz, args.mode_hz))


if __name__ == "__main__":
    main()
