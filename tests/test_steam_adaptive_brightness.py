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


if __name__ == "__main__":
    unittest.main()
