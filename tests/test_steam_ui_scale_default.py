import importlib.machinery
import importlib.util
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import Mock


ROOT = Path(__file__).resolve().parents[1]
SYSTEM = ROOT / "system_files"
LOADER = importlib.machinery.SourceFileLoader(
    "steam_ui_scale_default", str(SYSTEM / "usr/libexec/armada/steam-ui-scale-default"),
)
SPEC = importlib.util.spec_from_loader(LOADER.name, LOADER)
scale = importlib.util.module_from_spec(SPEC)
LOADER.exec_module(scale)


class SteamUIScaleDefaultTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.drm = Path(temp.name) / "drm"
        self.stamp = Path(temp.name) / scale.STAMP
        self.connector("card1-DSI-1", "connected")
        self.connector("card1-DP-1", "disconnected")
        self.connector("card1-Writeback-1", "unknown")

    def connector(self, name, status):
        entry = self.drm / name
        entry.mkdir(parents=True, exist_ok=True)
        (entry / "status").write_text(status + "\n")

    def test_persists_only_after_steam_applies_the_new_default(self):
        run = Mock(side_effect=[None, {"status": "applied", "auto": True, "scale": 2.1},
                                {"status": "applied", "auto": False, "scale": 2.1}])
        for _ in range(2):
            self.assertIsNone(scale.apply_once(self.stamp, self.drm, run))
            self.assertFalse(self.stamp.exists())
        self.assertEqual(scale.apply_once(self.stamp, self.drm, run), "applied")
        self.assertTrue(self.stamp.exists())
        self.assertIsNone(scale.apply_once(self.stamp, self.drm, run))
        self.assertEqual(run.call_count, 3)

    def test_marks_preserved_manual_setting_so_user_can_later_reenable_auto(self):
        run = Mock(return_value={"status": "user-setting"})
        self.assertEqual(scale.apply_once(self.stamp, self.drm, run), "user-setting")
        self.assertTrue(self.stamp.exists())
        self.assertIsNone(scale.apply_once(self.stamp, self.drm, run))
        run.assert_called_once_with()

    def test_external_display_skips_without_consuming_the_default(self):
        self.connector("card1-DP-1", "connected")
        run = Mock()
        self.assertIsNone(scale.apply_once(self.stamp, self.drm, run))
        self.connector("card1-DSI-1", "disconnected")
        self.assertIsNone(scale.apply_once(self.stamp, self.drm, run))
        run.assert_not_called()
        self.assertFalse(self.stamp.exists())

    def test_delivery_is_only_from_the_steam_gamescope_unit(self):
        units = SYSTEM / "usr/lib/systemd/user"
        unit = (units / "armada-y700-steam-ui-default.service").read_text()
        hook = (units / "gamescope-session-plus@steam.service.d/57-armada-y700-steam-ui-default.conf").read_text()
        self.assertIn("BindsTo=gamescope-session-plus@steam.service", unit)
        self.assertIn("Wants=armada-y700-steam-ui-default.service", hook)
        self.assertEqual(scale.BOARDS, {b"lenovo,elden", b"lenovo,baldur", b"lenovo,tb323fu"})
        steam = (SYSTEM / "usr/share/gamescope-session-plus/sessions.d/steam").read_text()
        self.assertIn("-set GAMESCOPE_STEAM_MAX_HEIGHT 1200", steam)

    @unittest.skipUnless(shutil.which("node"), "Node is needed for the Steam page fixture")
    def test_steam_page_sets_only_auto_scaling_on_a_supported_gamepad_page(self):
        source = scale.SCRIPT.read_text()
        harness = """
const fixture = async (origin, gamepad, auto, max) => {
  global.window = {top: null}; window.top = window;
  global.location = {origin};
  global.SteamUIStore = {IsGamepadUIWindowActive: () => gamepad};
  let settings = {bDisplayIsUsingAutoScale: auto, strDisplayName: 'internal',
                  flCurrentDisplayScaleFactor: 3.03,
                  flMinDisplayScaleFactor: .7, flMaxDisplayScaleFactor: max};
  global.settingsStore = {settings};
  const calls = [];
  global.SteamClient = {Window: {
    SetGamepadUIAutoDisplayScale: value => { calls.push(['auto', value]); settings.bDisplayIsUsingAutoScale = value; },
    SetGamepadUIManualDisplayScaleFactor: value => { calls.push(['scale', value]); settings.flCurrentDisplayScaleFactor = value; },
  }};
  return [await setY700SteamScaleDefault(2.1), calls];
};
(async () => {
  const assert = require('node:assert/strict');
  const origin = 'https://steamloopback.host';
  assert.deepEqual(await fixture(origin, true, true, 4),
      [{status: 'applied', auto: false, scale: 2.1}, [['auto', false], ['scale', 2.1]]]);
  assert.deepEqual(await fixture(origin, true, false, 4), [{status: 'user-setting'}, []]);
  assert.deepEqual(await fixture(origin, true, undefined, 4), [null, []]);
  assert.deepEqual(await fixture(origin, true, true, 2), [null, []]);
  assert.deepEqual(await fixture(origin, false, true, 4), [null, []]);
  assert.deepEqual(await fixture('https://example.invalid', true, true, 4), [null, []]);
})().catch(error => { console.error(error); process.exitCode = 1; });
"""
        result = subprocess.run(["node", "-"], input=source + "\n" + harness,
                                text=True, capture_output=True, timeout=8)
        self.assertEqual(result.returncode, 0, json.dumps(result.stderr))
