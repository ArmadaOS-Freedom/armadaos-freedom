import importlib.machinery
import importlib.util
import math
import unittest
from pathlib import Path
from unittest.mock import Mock


HELPER = (Path(__file__).resolve().parents[1]
          / "system_files/usr/libexec/armada/armada-steam-adaptive-brightness")
loader = importlib.machinery.SourceFileLoader("adaptive_brightness", str(HELPER))
spec = importlib.util.spec_from_loader(loader.name, loader)
brightness = importlib.util.module_from_spec(spec)
loader.exec_module(brightness)


class AdaptiveBrightnessTests(unittest.TestCase):
    def setUp(self):
        self.sensor = Mock()
        self.write = Mock()
        self.light = brightness.AdaptiveBrightness(self.sensor, self.write)

    def update(self, enabled=True, present=True, owner=":1.2", unit="lux", lux=100):
        self.light.update(owner, present, enabled, unit, lux)

    def test_absent_or_disabled_does_not_claim(self):
        self.update(present=False)
        self.update(enabled=False)
        self.sensor.assert_not_called()
        self.write.assert_not_called()

    def test_toggle_claims_and_releases_without_losing_manual_brightness(self):
        self.update(lux=5)
        self.update(lux=400)
        self.assertLess(self.write.call_args_list[0].args[0], self.write.call_args.args[0])
        self.sensor.assert_called_once_with("ClaimLight")
        self.update(enabled=False)
        self.update(enabled=False, lux=2000)
        self.assertEqual(self.sensor.call_args.args, ("ReleaseLight",))
        self.assertEqual(self.sensor.call_count, 2)
        self.assertEqual(self.write.call_count, 2)
        self.update(lux=400)
        self.assertEqual(self.sensor.call_count, 3)
        self.assertEqual(self.write.call_count, 3)

    def test_invalid_units_samples_and_minor_fluctuations(self):
        for lux in (None, -1, math.nan, math.inf):
            self.update(lux=lux)
        self.update(unit="vendor")
        self.write.assert_not_called()
        self.update(lux=100)
        self.update(lux=101)
        self.write.assert_called_once()

    def test_sensor_proxy_replacement_reclaims_and_reapplies(self):
        self.update()
        self.update(owner=None, present=False)
        self.update(owner=":1.3")
        self.assertEqual([call.args for call in self.sensor.call_args_list],
                         [("ClaimLight",), ("ClaimLight",)])
        self.assertEqual(self.write.call_count, 2)


class ProbeError(Exception):
    message = "GetAll timed out"


class SensorStartupTests(unittest.TestCase):
    def setUp(self):
        self.owner = ":1.2"
        self.cache = {"HasAmbientLight": True}
        self.live = {}
        self.pending = {}
        self.signals = {}
        self.states = []
        proxy = Mock()
        proxy.connect.side_effect = self.signals.__setitem__
        proxy.get_name_owner.side_effect = lambda: self.owner
        proxy.get_cached_property.side_effect = self.cache.get
        proxy.set_cached_property.side_effect = self.cache.__setitem__
        self.proxy = proxy
        self.read = proxy.call
        gio = Mock()
        gio.Cancellable.side_effect = Mock
        glib = Mock()
        glib.Error = ProbeError
        glib.Variant.side_effect = lambda _signature, value: value
        glib.timeout_add.side_effect = self.schedule
        glib.source_remove.side_effect = self.pending.pop
        brightness.watch_sensor(proxy, lambda: self.states.append(self.cache.copy()), gio, glib)

    def reply(self, index=-1, error=None):
        callback, request = self.read.call_args_list[index].args[-2:]
        self.proxy.call_finish.side_effect = error
        self.proxy.call_finish.return_value.unpack.return_value = (self.live.copy(),)
        callback(self.proxy, Mock(), request)

    def schedule(self, delay, callback):
        self.assertFalse(self.pending)
        self.pending[1] = callback
        return 1

    def replace(self, owner):
        self.owner = owner
        self.cache.clear()
        if owner:
            self.cache["HasAmbientLight"] = False
        self.signals["notify::g-name-owner"](None, None)

    def test_resume_without_properties_changed(self):
        self.assertFalse(self.pending)
        self.replace(None)
        self.assertFalse(self.pending)
        self.replace(":1.3")
        self.pending.pop(1)()
        self.reply()
        self.live.update(HasAmbientLight=True, LightLevelUnit="lux", LightLevel=42.0)
        self.pending.pop(1)()
        self.reply()
        self.assertEqual(self.states[-1], self.live)
        self.assertFalse(self.pending)

    def test_timeout_retries_without_overlapping_probes(self):
        self.replace(":1.3")
        self.pending.pop(1)()
        self.proxy.call_sync.assert_not_called()
        self.assertEqual(self.read.call_args.args[3], 1000)
        self.signals["g-properties-changed"](None, None, [])
        self.assertFalse(self.pending)
        self.reply(error=ProbeError())
        self.assertTrue(self.pending)

    def test_old_reply_cannot_replace_new_owner_or_ready_signal(self):
        self.replace(":1.3")
        self.pending.pop(1)()
        first = self.read.call_args.args[4]
        self.replace(":1.4")
        first.cancel.assert_called_once()
        self.pending.pop(1)()
        self.live.update(HasAmbientLight=True, LightLevel=1.0)
        self.reply(index=0)
        self.assertFalse(self.cache["HasAmbientLight"])
        self.cache.update(HasAmbientLight=True, LightLevel=42.0)
        self.signals["g-properties-changed"](None, None, [])
        self.read.call_args.args[4].cancel.assert_called_once()
        self.reply()
        self.assertEqual(self.cache["LightLevel"], 42.0)
        self.assertFalse(self.pending)

    def test_stop_probing_when_owner_disappears_or_signal_arrives(self):
        self.replace(":1.3")
        self.replace(None)
        self.assertFalse(self.pending)
        self.replace(":1.4")
        self.cache["HasAmbientLight"] = True
        self.signals["g-properties-changed"](None, None, [])
        self.assertTrue(self.states[-1]["HasAmbientLight"])
        self.assertFalse(self.pending)
        self.read.assert_not_called()

    def test_missing_sensor_does_not_poll_forever(self):
        self.replace(":1.3")
        for _ in range(10):
            if not self.pending:
                break
            self.pending.pop(1)()
            self.reply()
        self.assertEqual(self.read.call_count, len(brightness.DISCOVERY_DELAYS_MS))
        self.assertFalse(self.pending)
        self.assertFalse(self.states[-1]["HasAmbientLight"])


if __name__ == "__main__":
    unittest.main()
