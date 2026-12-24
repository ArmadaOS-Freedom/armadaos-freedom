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


class BrightnessCurveTests(unittest.TestCase):
    def test_elden_dark_room_indoor_and_sunlight(self):
        target = brightness.elden_brightness
        self.assertAlmostEqual(target(0), 0.2268)
        self.assertEqual(target(5), target(0))
        self.assertAlmostEqual(target(100), 0.45885 * 1.05)
        self.assertAlmostEqual(target(65), 0.444675 * 1.025)
        self.assertAlmostEqual(target(4000), 0.705 * 1.05 * 1.025)
        for lux, baseline in brightness.ELDEN_CURVE:
            if 100 <= lux <= 3000:
                self.assertAlmostEqual(target(lux), baseline * 1.05 ** 2)
            elif lux <= 30 or lux >= 5000:
                self.assertAlmostEqual(target(lux), baseline * 1.05)
        self.assertLess(target(3000), target(8000))
        self.assertEqual(target(10000), target(100000))
        values = [target(lux) for lux in range(10001)]
        self.assertEqual(values, sorted(values))
        self.assertAlmostEqual(max(values), 0.945)

    def test_board_selection_and_filtered_updates(self):
        curve = brightness.curve_for_board(b"lenovo,elden\0qcom,sm8750\0")
        write = Mock()
        light = brightness.AdaptiveBrightness(Mock(), write, curve)
        for lux in (None, -1, math.nan, 100, 100):
            light.update(":1.1", True, True, "lux", lux)
        write.assert_called_once_with(0.4818)
        light.update(":1.1", True, True, "lux", 101)
        write.assert_called_with(0.482)
        light.update(":1.1", True, False, "lux", 8000)
        self.assertEqual(write.call_count, 2)
        for board in (b"lenovo,baldur\0", b"lenovo,elden-other\0", b""):
            other = brightness.curve_for_board(board)
            self.assertAlmostEqual(other(100), 0.5984, places=4)
            self.assertAlmostEqual(other(5000), 0.95)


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
