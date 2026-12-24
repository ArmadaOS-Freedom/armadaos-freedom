"""Board, window and recovery boundaries of the Wuji Settings fade."""
import importlib.util
import json
from pathlib import Path
import shlex
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import Mock, patch

from websocket import WebSocketException

ROOT = Path(__file__).resolve().parent.parent / "system_files/usr"
sys.path.insert(0, str(ROOT / "lib/armada"))
spec = importlib.util.spec_from_file_location("wuji_settings", ROOT / "libexec/armada/steam-settings-quick-fade.py")
fade = importlib.util.module_from_spec(spec)
spec.loader.exec_module(fade)

URL = "ws://127.0.0.1:8080/devtools/page/ABCD"
ABOUT = "about:blank?browserType=4&useragent=Valve%20Steam%20Gamepad"
COMMITTED = "https://steamloopback.host/index.html?IN_GAMESCOPE=true"


def target(url, title="Steam Big Picture Mode", ws_url=URL, **attrs):
    return {"type": "page", "webSocketDebuggerUrl": ws_url, "url": url, "title": title, **attrs}


class SettingsFadeTests(unittest.TestCase):
    def test_wuji_game_mode_only(self):
        units = ROOT / "lib/systemd/user"
        unit = (units / "armada-wuji-steam-settings.service").read_text()
        self.assertIn("ConditionPathExists=/run/armada-steam-guard/ready", unit)
        self.assertIn("PartOf=gamescope-session-plus@steam.service", unit)
        self.assertIn("BindsTo=gamescope-session-plus@steam.service", unit)
        self.assertIn("ExecStart=/usr/bin/python3 -B /usr/libexec/armada/steam-settings-quick-fade.py", unit)
        dropin = units / "gamescope-session-plus@steam.service.d/56-armada-wuji-steam-settings.conf"
        self.assertIn("Wants=armada-wuji-steam-settings.service", dropin.read_text())
        condition = next(s.split("=", 1)[1] for s in unit.splitlines() if s.startswith("ExecCondition="))
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "compatible"
            for value, expected in ((b"lenovo,wuji\0qcom,kaanapali\0", 0),
                                    (b"lenovo,baldur\0qcom,kaanapali\0", 1),
                                    (b"lenovo,wuji-old\0", 1)):
                path.write_bytes(value)
                args = shlex.split(condition)
                self.assertEqual(subprocess.run([*args[:-1], str(path)], check=False).returncode, expected)

    def test_selects_gamepad_popup_or_committed_document(self):
        self.assertEqual(fade.select_target([target(ABOUT, "Steam 大屏幕模式")]), URL)
        self.assertEqual(fade.select_target([target(COMMITTED)]), URL)
        self.assertEqual(fade.select_target([target(COMMITTED, "Steam 大屏幕模式")]), URL)
        self.assertEqual(fade.select_target([{"type": "worker"}, target(ABOUT)]), URL)

    def test_skips_other_popups_desktop_remote_and_false_peers(self):
        for candidate in ({}, target("about:blank?browserType=3"), target(ABOUT + "&browserType=9"),
                          target(COMMITTED.replace("true", "false")), target(COMMITTED, "Steam"),
                          target(COMMITTED.replace("steamloopback.host", "example.test")),
                          target(ABOUT, ws_url=URL.replace("127.0.0.1", "example.test")),
                          target("http://[invalid"), target(123), target(COMMITTED, None)):
            self.assertIsNone(fade.select_target([None, candidate]), candidate)

    def test_reconnect_and_remove_style_on_stop(self):
        stop = threading.Event()
        first, second = Mock(), Mock()
        first.recv.side_effect = WebSocketException("WebHelper restarted")

        def reply_after_reload():
            stop.set()
            return json.dumps({"id": 3, "result": {"result": {"value": True}}})

        replies = iter([lambda: json.dumps({"id": 1, "result": {}}),
                        lambda: json.dumps({"id": 2, "result": {"result": {"value": False}}}),
                        lambda: json.dumps({"method": "Page.domContentEventFired"}),
                        reply_after_reload,
                        lambda: json.dumps({"id": 4, "result": {"result": {"value": True}}})])
        second.recv.side_effect = lambda: next(replies)()
        with (patch.object(fade, "RETRY_SECONDS", 0), patch.object(fade.bridge, "_verify_guard") as guard,
              patch.object(fade.bridge, "_http_get_discovery", return_value=[target(ABOUT)]),
              patch.object(fade.bridge, "_default_ws_factory", return_value=Mock(side_effect=[first, second]))):
            fade.watch("fixed Settings source", stop)
        self.assertGreaterEqual(guard.call_count, 3)
        first.close.assert_called_once()
        second.close.assert_called_once()
        messages = [json.loads(call.args[0]) for call in second.send.call_args_list]
        self.assertEqual([m["method"] for m in messages], ["Page.enable"] + ["Runtime.evaluate"] * 3)
        self.assertEqual([m["params"]["expression"] for m in messages[1:]],
                         ["fixed Settings source", "fixed Settings source", fade.DISPOSE])


if __name__ == "__main__":
    unittest.main()
