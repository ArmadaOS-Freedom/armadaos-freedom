"""Check Elden haptics and thermistors after patch application."""
from pathlib import Path
import re
import sys
import unittest


class EldenHaptics(unittest.TestCase):
    def test_aw86937_probe(self):
        driver = (tree / "drivers/input/misc/aw86927.c").read_text()
        self.assertRegex(driver, r"#define\s+AW86937_CHIPID\s+0x9370\b")
        self.assertIn('"awinic,aw86927"', driver)
        probe = driver.partition("case AW86937_CHIPID:")[2].partition("break;")[0]
        self.assertIn("haptics->model = AW86937;", probe)

    def test_both_actuators(self):
        dts = (tree / "arch/arm64/boot/dts/qcom/sm8750-lenovo-elden.dts").read_text()
        for side, address in (("left", "5a"), ("right", "5b")):
            with self.subTest(address=address):
                marker = f"haptics_{side}: haptic-controller@{address} {{"
                self.assertIn(marker, dts)
                node = dts.split(marker, 1)[1].split("};", 1)[0]
                self.assertIn('"awinic,aw86937", "awinic,aw86927"', node)
                self.assertIn('firmware-name = "awinic/y700-gen4-haptic.bin";', node)


class EldenThermistors(unittest.TestCase):
    def test_gen4_channels(self):
        dts = (tree / "arch/arm64/boot/dts/qcom/sm8750-lenovo-elden-thermistors.dtsi").read_text()
        header = (tree / "include/linux/iio/adc/qcom-adc5-gen3-common.h").read_text()
        driver = (tree / "drivers/iio/adc/qcom-spmi-adc5-gen3.c").read_text()
        self.assertIn('fwnode_property_read_bool(fwnode, "qcom,adc5-gen4")', driver)
        table = driver.partition("adc5_gen4_chans_pmic[")[2].partition("};")[0]
        channels = {
            int(value, 16)
            for name, value in re.findall(r"#define\s+(ADC5_GEN4_\w+)\s+(0x[\da-f]+)", header)
            if f"[{name}]" in table
        }
        # The upper byte selects the PMIC. An unknown channel aborts the
        # entire ADC probe, including thermistors on the other PMICs.
        gen4 = {
            int(address, 16)
            for address, node in re.findall(r"channel@([\da-f]+)\s*\{([^}]+)", dts)
            if "qcom,adc5-gen4;" in node
        }
        self.assertIn(0x75e, gen4)
        for address in gen4:
            with self.subTest(address=hex(address)):
                self.assertIn(address & 0xff, channels)


if __name__ == "__main__":
    tree = Path(sys.argv.pop(1))
    unittest.main()
