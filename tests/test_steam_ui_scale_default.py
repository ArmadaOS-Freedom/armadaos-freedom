# SPDX-License-Identifier: GPL-2.0-or-later
import importlib.machinery
import importlib.util
from pathlib import Path
import shutil
import sys
import subprocess
import unittest
from unittest.mock import Mock, patch


ROOT = Path(__file__).resolve().parents[1]
SYSTEM = ROOT / "system_files"
LOADER = importlib.machinery.SourceFileLoader(
    "steam_ui_scale_default", str(SYSTEM / "usr/libexec/armada/steam-ui-scale-default"),
)
SPEC = importlib.util.spec_from_loader(LOADER.name, LOADER)
scale = importlib.util.module_from_spec(SPEC)
LOADER.exec_module(scale)


class SteamUIScaleDefaultTests(unittest.TestCase):
    def test_three_y700_models_share_one_policy(self):
        self.assertEqual(scale.BOARDS, {b"lenovo,elden", b"lenovo,baldur", b"lenovo,tb323fu", b"lenovo,wuji"})
        self.assertEqual(scale.DEFAULT_SCALE, 1.5)
        units = SYSTEM / "usr/lib/systemd/user"
        unit = (units / "armada-y700-steam-ui-default.service").read_text()
        hook = (units / "gamescope-session-plus@steam.service.d/57-armada-y700-steam-ui-default.conf").read_text()
        self.assertIn("BindsTo=gamescope-session-plus@steam.service", unit)
        self.assertIn("Wants=armada-y700-steam-ui-default.service", hook)
        self.assertIn("ConditionPathExists=/run/armada-steam-guard/ready", unit)

    def test_only_uses_the_guarded_shared_steam_context(self):
        bridge = Mock()
        page = {"type": "page", "title": "SharedJSContext", "url": "steam", "webSocketDebuggerUrl": "ws"}
        bridge._http_get_discovery.return_value = [dict(page, title="Other"), page]
        bridge._valid_target_url.return_value = False
        self.assertIsNone(scale.evaluate(bridge, "test"))
        bridge._verify_guard.assert_called_once()
        bridge._valid_target_url.assert_called_once_with("steam")
        bridge._default_ws_factory.assert_not_called()
        bridge._valid_target_url.return_value = True
        bridge._valid_ws_url.return_value = False
        self.assertIsNone(scale.evaluate(bridge, "test"))
        bridge._default_ws_factory.assert_not_called()

    def test_accepts_the_shared_page_and_closes_the_connection(self):
        bridge = Mock()
        bridge._http_get_discovery.return_value = [
            {"type": "page", "title": "SharedJSContext", "url": "steam", "webSocketDebuggerUrl": "ws"},
        ]
        ws = bridge._default_ws_factory.return_value.return_value
        ws.recv.side_effect = ['{"method":"Page.event"}', '{"id":1,"result":{"result":{"value":true}}}']
        self.assertIs(scale.evaluate(bridge, "install()"), True)
        ws.close.assert_called_once()

    def test_skip_root_and_other_devices(self):
        with patch.object(scale.os, "geteuid", return_value=0), patch.object(scale, "evaluate") as evaluate:
            scale.main()
            evaluate.assert_not_called()
        with patch.object(scale.os, "geteuid", return_value=1000), \
                patch.object(scale.Path, "is_file", return_value=True), \
                patch.object(scale.Path, "read_bytes", return_value=b"lenovo,tb710fu\0qcom,sm8650\0"), \
                patch.object(scale, "evaluate") as evaluate:
            scale.main()
            evaluate.assert_not_called()

    def test_retries_during_startup_on_all_three_boards(self):
        for board in scale.BOARDS:
            with self.subTest(board=board), patch.object(scale.os, "geteuid", return_value=1000), \
                    patch.object(scale.Path, "is_file", return_value=True), \
                    patch.object(scale.Path, "read_bytes", return_value=board + b"\0qcom,soc\0"), \
                    patch.dict(sys.modules, {"updates": Mock(), "websocket": Mock(WebSocketException=OSError)}), \
                    patch.object(sys, "path", sys.path.copy()), patch.object(scale.time, "sleep"), \
                    patch.object(scale, "evaluate", side_effect=[False, True]) as evaluate:
                scale.main()
                self.assertEqual(evaluate.call_count, 2)
                self.assertTrue(evaluate.call_args.args[1].endswith(")(1.5)"))

    @unittest.skipUnless(shutil.which("node"), "Node is needed for the Steam page fixture")
    def test_steam_scale_changes(self):
        subprocess.run(["node", str(ROOT / "tests/steam-ui-scale-default-test.cjs")], check=True)
