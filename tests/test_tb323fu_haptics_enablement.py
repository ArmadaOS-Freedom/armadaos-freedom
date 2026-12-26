"""Package wiring checks for the TB323FU AW86937 enablement series.

These tests only verify that the reviewed patches and DT properties are wired
into the package.  Behavioral proof comes from applying the patches to Linux
7.2.6 and executing the extracted driver functions in the V100 C fixtures.
"""
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
KERNEL = ROOT / "packages/kernel"
PATCHES = (
    "0208i-Input-aw86927-fix-AW8693x-AUTO_BST-bit-and-VBAT-mode.patch",
    "0208j-Input-aw86927-add-AW86937-analog-init-and-DT-boost-v.patch",
    "0208k-Input-aw86927-add-170-Hz-waveform-bank-optional-RAM-.patch",
    "0208l-Input-aw86927-stop-a-rumble-replaced-by-a-delayed-cl.patch",
    "0208m-Input-aw86927-expire-standalone-AW86937-clicks.patch",
)


class HapticsEnablementTest(unittest.TestCase):
    def patch_text(self, index):
        path = KERNEL / "patches" / PATCHES[index]
        self.assertTrue(path.is_file(), f"missing follow-up patch: {path}")
        return path.read_text(encoding="utf-8")

    def test_followups_are_ordered_after_stop_guard(self):
        guard = "0208h-Input-aw86927-stop-queuing-after-close.patch"
        for path in ("patches/series", "patches/7.4/tb323fu/series"):
            with self.subTest(path=path):
                series = (KERNEL / path).read_text(encoding="utf-8").splitlines()
                self.assertIn(guard, series)
                start = series.index(guard)
                self.assertEqual(tuple(series[start + 1:start + 6]), PATCHES)

    @staticmethod
    def added_lines(text):
        return "\n".join(line for line in text.splitlines()
                         if line.startswith("+") and not line.startswith("+++"))

    def test_aw8693x_followup_is_the_reviewed_bit_correction(self):
        text = self.patch_text(0)
        added = self.added_lines(text)
        self.assertRegex(added, r"AW8693X_PLAYCFG3_BRK_BST_MD_MASK\s+BIT\(2\)")
        self.assertNotRegex(added, r"AW8693X_PLAYCFG3_AUTO_BST_MASK\s+BIT\(2\)")
        self.assertIn("AW86927_VBATCTRL_VBAT_MODE_SW));", added)

    def test_both_baldur_dts_include_the_haptics_nodes(self):
        for name in ('kaanapali-lenovo-baldur.dts', 'kaanapali-lenovo-baldur-display.dts'):
            text = (ROOT / 'packages/kernel/dts' / name).read_text()
            self.assertIn('#include "baldur-haptics-flash.dtsi"', text, name)
            if name == 'kaanapali-lenovo-baldur.dts':
                self.assertLess(text.index('#include "pmh0101.dtsi"'),
                                text.index('#include "baldur-haptics-flash.dtsi"'))

    def test_builtin_170hz_wave_bank_is_deterministic(self):
        text = self.patch_text(2)

        def samples(name):
            match = re.search(rf'^\+static const u8 {name}\[\] = \{{\n(.*?)^\+\}};',
                              text, re.MULTILINE | re.DOTALL)
            self.assertIsNotNone(match, name)
            return bytes(int(value, 16) for value in re.findall(r'0x([0-9a-fA-F]{2})', match.group(1)))

        rumble = samples('aw86937_wave_170hz_rumble')
        click = samples('aw86937_wave_170hz_click')
        self.assertEqual((len(rumble), len(click)), (141, 273))
        self.assertAlmostEqual(24000 / len(rumble), 170.21276595, places=6)
        click_ns = (len(click) * 1_000_000_000 + 23999) // 24000 + 1_000_000
        self.assertEqual(click_ns, 12_375_000)
        signed = lambda values: [value - 256 if value >= 128 else value for value in values]
        self.assertEqual((max(signed(rumble)), min(signed(rumble))), (56, -56))
        self.assertEqual((max(signed(click)), min(signed(click))), (127, -127))

    def test_aw86937_analog_init_and_boost_parser_are_present(self):
        text = self.patch_text(1)
        self.assertRegex(text, r"#define\s+AW86937_TMCFG_REG\s+0x5e")
        self.assertIn("awinic,boost-voltage-microvolt", text)
        self.assertIn("AW86937_ANACFG24_INIT_VAL", text)

    def test_native_ff_patch_has_the_reviewed_public_contract(self):
        text = self.patch_text(2)
        self.assertRegex(text, r"#define\s+AW86937_CLICK_MAX_MS\s+20")
        self.assertRegex(text, r"#define\s+AW86937_WAVE_CLICK\s+2")
        self.assertIn("input_ff_create(haptics->input_dev, AW86937_MAX_EFFECTS)", text)

    def test_delayed_click_patch_targets_replaced_playing_loop(self):
        text = self.patch_text(3)
        self.assertIn("bool was_playing = haptics->loop_playing", text)
        self.assertIn("if (was_playing && eff->replay.delay > 0)", text)
        self.assertIn("aw86937_queue_cmd_locked(haptics, AW_CMD_STOP, 0);", text)

    def test_standalone_click_patch_always_arms_completion(self):
        text = self.patch_text(4)
        added = self.added_lines(text)
        self.assertIn("if (!has_next || ktime_before(haptics->click_end_at, next_at))", added)
        removed = "\n".join(line for line in text.splitlines() if line.startswith("-") and not line.startswith("---"))
        self.assertIn("if (haptics->loop_id >= 0 &&", removed)

    def test_baldur_has_two_boost_and_frequency_pairs(self):
        text = (KERNEL / "dts/baldur-haptics-flash.dtsi").read_text(encoding="utf-8")
        self.assertEqual(text.count("awinic,boost-voltage-microvolt = <8500000>;"), 2)
        self.assertEqual(text.count("awinic,lra-resonant-frequency-hz = <170>;"), 2)
        self.assertEqual(len(re.findall(r"haptics_[lr]:\s*haptics@5[ab]", text)), 2)


if __name__ == "__main__":
    unittest.main()
