#!/usr/bin/env python3
"""RED tests for the configuration-driven EDL device profiles.

These tests describe the contract of build_files/edl_device_config.py and of
the declarative build_files/edl-devices.json document before any production
behaviour exists. They use the standard library only, never touch GI, OSTree or
a real device, and keep every temporary document synthetic (TMPDIR is honoured
through tempfile).

The two real records are pinned to the data the hardcoded production table in
build_files/make-edl-raw-package.py carries today; a third, purely synthetic
profile proves that future models are configuration, not code.
"""

from __future__ import annotations

import contextlib
import copy
import importlib.util
import io
import json
import re
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
CONFIG_PATH = REPO_ROOT / "build_files" / "edl-devices.json"
HELPER_PATH = REPO_ROOT / "build_files" / "edl_device_config.py"

SCHEMA_VERSION = 1
RUNTIME_SOURCE = "devices/lenovo-tb323fu/boot/kshim-success-source"
BOOT_PARTITION_BYTES = 100663296

TB322FC_PROFILE = {
    "displayName": "Lenovo Legion Y700 Gen 4",
    "compatible": {"soc": "SM8750", "device": "elden"},
    "dtb": "qcom/sm8750-lenovo-elden.dtb",
    "required": ["lenovo,elden", "qcom,sm8750"],
    "forbidden": [
        "lenovo,baldur",
        "lenovo,tb323fu",
        "qcom,sm8850",
        "qcom,canoe",
        "qcom,canoep",
        "qcom,kaanapali",
    ],
    "extraArgs": [],
    "runtimeConfig": "configs/tb322fc_android_defconfig",
    "runtimeCmakeArgs": ["-DKSHIM_TB323FU_ANDROID_TOUCH_4M8_TRIAL=OFF"],
    "bootPartitionBytes": BOOT_PARTITION_BYTES,
    "diagnosticMode": "rd-break",
    "bootRequirements": {
        "earlyFirmware": [
            "qcom/gen80000_sqe.fw",
            "qcom/gen80000_gmu.bin",
            "qcom/gen80000_aqe.fw",
            "qcom/sm8750/lenovo/elden/gen80000_zap.mbn",
            "novatek_ts_csot_3k_fw.bin",
            "qca/brhbtfw20.tlv",
            "qca/lenovo/tb322fc/brhbtnv20.bin",
            "qca/brhperifw20.tlv",
            "qca/brhperinv20.bin",
            "qca/tmel_peach_20.elf",
            "qcom/sm8750/adsp_dtb.b00",
            "qcom/sm8750/adsp_dtb.b01",
            "qcom/sm8750/adsp_dtb.b02",
            "qcom/sm8750/adsp_dtb.mdt",
            "qcom/sm8750/adsp.b00",
            "qcom/sm8750/adsp.b01",
            "qcom/sm8750/adsp.b02",
            "qcom/sm8750/adsp.b03",
            "qcom/sm8750/adsp.b04",
            "qcom/sm8750/adsp.b05",
            "qcom/sm8750/adsp.b06",
            "qcom/sm8750/adsp.b07",
            "qcom/sm8750/adsp.b08",
            "qcom/sm8750/adsp.b09",
            "qcom/sm8750/adsp.b10",
            "qcom/sm8750/adsp.b11",
            "qcom/sm8750/adsp.b12",
            "qcom/sm8750/adsp.b13",
            "qcom/sm8750/adsp.b14",
            "qcom/sm8750/adsp.b15",
            "qcom/sm8750/adsp.b16",
            "qcom/sm8750/adsp.b17",
            "qcom/sm8750/adsp.b18",
            "qcom/sm8750/adsp.b19",
            "qcom/sm8750/adsp.b20",
            "qcom/sm8750/adsp.b21",
            "qcom/sm8750/adsp.b22",
            "qcom/sm8750/adsp.b23",
            "qcom/sm8750/adsp.b24",
            "qcom/sm8750/adsp.b25",
            "qcom/sm8750/adsp.b26",
            "qcom/sm8750/adsp.b27",
            "qcom/sm8750/adsp.b28",
            "qcom/sm8750/adsp.b30",
            "qcom/sm8750/adsp.b31",
            "qcom/sm8750/adsp.b32",
            "qcom/sm8750/adsp.b33",
            "qcom/sm8750/adsp.b34",
            "qcom/sm8750/adsp.b35",
            "qcom/sm8750/adsp.b36",
            "qcom/sm8750/adsp.b37",
            "qcom/sm8750/adsp.b38",
            "qcom/sm8750/adsp.b39",
            "qcom/sm8750/adsp.b40",
            "qcom/sm8750/adsp.b41",
            "qcom/sm8750/adsp.b42",
            "qcom/sm8750/adsp.b43",
            "qcom/sm8750/adsp.b44",
            "qcom/sm8750/adsp.b45",
            "qcom/sm8750/adsp.b46",
            "qcom/sm8750/adsp.b47",
            "qcom/sm8750/adsp.b48",
            "qcom/sm8750/adsp.b49",
            "qcom/sm8750/adsp.b50",
            "qcom/sm8750/adsp.b51",
            "qcom/sm8750/adsp.b52",
            "qcom/sm8750/adsp.b53",
            "qcom/sm8750/adsp.b54",
            "qcom/sm8750/adsp.b56",
            "qcom/sm8750/adsp.mdt",
        ],
        "earlyDrivers": [
            "qcom_pil_info",
            "qcom_common",
            "qcom_sysmon",
            "qcom_q6v5",
            "qcom_q6v5_pas",
            "novatek-nvt36xxx-spi",
            "hci_uart",
            "btqca",
        ],
        "firmwareSha256": {
            "qca/brhbtfw20.tlv": "837aea39d33e95a4ba272ef2a2306e5ecf9848853332d2f7b8002901d6af771d",
            "qca/lenovo/tb322fc/brhbtnv20.bin": "f91354b0872f1f7680142df6852b2c8e67e3151ee2ad406b3d183a2fb539702e",
            "qca/brhperifw20.tlv": "9a8de09a127a5943f8c23d4ee6005531b900f085740a292c9ab5a20e76db6cb5",
            "qca/brhperinv20.bin": "3c73215352ba6422a9f2639124d27f64ec83a4d2aa91b388439ca88ea31098d0",
            "qca/tmel_peach_20.elf": "a175c8d9d0e6b38b5ae23ff0175da795b14b8268919463d2b6e1cb2bfeebc9f8",
        },
        "moduleAliases": {
            "hci_uart": [
                "of:N*T*Cqcom,wcn7861-bt",
            ],
        },
    },
}

TB323FU_PROFILE = {
    "displayName": "Lenovo Legion Y700 Gen 5",
    "compatible": {"soc": "SM8850", "device": "baldur"},
    "dtb": "qcom/kaanapali-lenovo-baldur-display.dtb",
    "required": ["lenovo,baldur", "qcom,kaanapali"],
    "forbidden": ["lenovo,elden", "lenovo,tb322fc", "qcom,sm8750", "qcom,sm8550"],
    "extraArgs": [
        "baldur.end=hold",
        "cpuidle_psci_domain.allow_cluster_off=0",
        "msm.dpu_use_virtual_planes=0",
    ],
    "runtimeConfig": "configs/tb323fu_unified_defconfig",
    "runtimeCmakeArgs": ["-DKSHIM_TB323FU_ANDROID_TOUCH_4M8_TRIAL=ON"],
    "bootPartitionBytes": BOOT_PARTITION_BYTES,
    "diagnosticMode": "verbose",
    "bootRequirements": {
        "earlyFirmware": [
            "qcom/gen80200_sqe.fw",
            "qcom/gen80200_gmu.bin",
            "qcom/gen80200_aqe.fw",
            "qcom/kaanapali/Lenovo/baldur/gen80200_zap.mbn",
            "novatek/novatek_ts_fw.bin",
        ],
        "earlyDrivers": [
            "qcom_pil_info",
            "qcom_common",
            "qcom_sysmon",
            "qcom_q6v5",
            "qcom_q6v5_pas",
            "nt36536_ts",
        ],
        "firmwareSha256": {
            "qcom/kaanapali/Lenovo/baldur/gen80200_zap.mbn": "2d56c203d49492363c5458812d8da41a3e6a8949f62b72f090653b4897f1013a",
            "novatek/novatek_ts_fw.bin": "a374ce0856f9e61bd62de955e93d2585963a0636ff7390de2248386e896c114f",
        },
    },
}

TB710FU_PROFILE = {
    "displayName": "Lenovo Xiaoxin Pad Pro GT",
    "compatible": {"soc": "SM8650", "device": "tb710fu"},
    "dtb": "qcom/sm8650-lenovo-tb710fu.dtb",
    "required": ["lenovo,tb710fu", "qcom,sm8650"],
    "forbidden": [
        "lenovo,elden",
        "lenovo,tb322fc",
        "lenovo,baldur",
        "lenovo,tb323fu",
        "qcom,sm8750",
        "qcom,sm8850",
        "qcom,kaanapali",
    ],
    "extraArgs": ["clk_ignore_unused", "pd_ignore_unused", "regulator_ignore_unused"],
    "runtimeConfig": "configs/tb710fu_android_defconfig",
    "runtimeCmakeArgs": ["-DKSHIM_TB323FU_ANDROID_TOUCH_4M8_TRIAL=OFF"],
    "bootPartitionBytes": BOOT_PARTITION_BYTES,
    "diagnosticMode": "rd-break",
    "bootRequirements": {
        "earlyFirmware": [
            "qcom/sm8650/xiaoxin/gt/adsp.mbn",
            "qcom/sm8650/xiaoxin/gt/adsp_dtb.mbn",
            "qcom/sm8650/xiaoxin/gt/cdsp.mbn",
            "qcom/sm8650/xiaoxin/gt/cdsp_dtb.mbn",
            "qca/hmtbtfw20.tlv",
            "qca/hmtnv20.bin",
        ],
        "earlyDrivers": [
            "qcom_pil_info",
            "qcom_common",
            "qcom_sysmon",
            "qcom_q6v5",
            "qcom_q6v5_pas",
            "hci_uart",
            "btqca",
        ],
        "firmwareSha256": {
            "qcom/sm8650/xiaoxin/gt/adsp.mbn": "cc8b25cc2216b276dba53fec5ca0f50440f725f9fc83a531dec4ffbab02c3c88",
            "qcom/sm8650/xiaoxin/gt/adsp_dtb.mbn": "6eef7a5884cecb80830f9bdbb5806b86cf2e6ac1339d4891149614687aa2ed78",
            "qcom/sm8650/xiaoxin/gt/cdsp.mbn": "4c88e5dcc3abe8fb4f359bebdea5426baa20a3bc8373a71f61a8c02ffda37d07",
            "qcom/sm8650/xiaoxin/gt/cdsp_dtb.mbn": "ce7e069492f88573229894d01db4b32048e37feff9a9eb8f55bf8d3689f4da84",
        },
    },
}

TB324ZC_PROFILE = {'displayName': 'Lenovo Legion Y700 Wuji',
 'compatible': {'soc': 'SM8850', 'device': 'wuji'},
 'dtb': 'qcom/kaanapali-lenovo-wuji-storage-dvt2.dtb',
 'required': ['lenovo,wuji', 'qcom,kaanapali'],
 'forbidden': ['lenovo,elden',
               'lenovo,baldur',
               'lenovo,tb323fu',
               'lenovo,tb710fu',
               'qcom,sm8750',
               'qcom,sm8650'],
 'extraArgs': ['ufshcd_core.use_mcq_mode=0',
               'clk_ignore_unused',
               'pd_ignore_unused',
               'regulator_ignore_unused'],
 'runtimeConfig': 'configs/tb324zc_disk_defconfig',
 'runtimeCmakeArgs': [],
 'bootPartitionBytes': 100663296,
 'diagnosticMode': 'rd-break',
 'bootRequirements': {'earlyFirmware': [
                          'qcom/gen80200_sqe.fw', 'qcom/gen80200_gmu.bin', 'qcom/gen80200_aqe.fw',
                          'qcom/kaanapali/Lenovo/wuji/gen80200_zap.mbn',
                          'qcom/kaanapali/lenovo/wuji/soccp.mbn',
                          'qcom/kaanapali/lenovo/wuji/soccp_dtb.mbn',
                          'qcom/kaanapali/lenovo/wuji/adsp.mdt',
                          'qcom/kaanapali/lenovo/wuji/adsp_dtb.mdt',
                          'qcom/kaanapali/lenovo/wuji/adsp_dtb.b01',
                          *(f'qcom/kaanapali/lenovo/wuji/adsp.b{i:02}' for i in range(1, 53) if i != 29),
                      ],
                      'earlyDrivers': ['panel_lenovo_wuji', 'wuji_gt9976n', 'qcom_q6v5_pas',
                                       'btrfs',
                                       'ufshcd-core',
                                       'ufs-qcom',
                                       'phy-qcom-qmp-ufs',
                                       'phy-nxp-ptn3222',
                                       'dwc3',
                                       'dwc3-qcom',
                                       'libcomposite',
                                       'usb_f_ncm',
                                       'u_ether',
                                       'configfs'],
                      'firmwareSha256': {
                          'qcom/kaanapali/Lenovo/wuji/gen80200_zap.mbn': '218140bf234184d45a03558793c863b5d66dde7a6c20d0d0d3c067d8ab8e425b',
                          'qcom/kaanapali/lenovo/wuji/soccp.mbn': '920b380eb37d35484baf98af3d85e9e5c50d594425b0676f47e10f4021765905',
                          'qcom/kaanapali/lenovo/wuji/soccp_dtb.mbn': '809a156efaa4efb9e047bd015a0d390296bc33b9a0948d92fa6132e384ffdcb6',
                      },
                      'moduleAliases': {
                          'panel_lenovo_wuji': ['of:N*T*Clenovo,wuji-rm693a0-dvt2'],
                          'wuji_gt9976n': ['of:N*T*Clenovo,tb324zc-gt9976n'],
                      }}}

REAL_PROFILES = {
    "TB322FC": TB322FC_PROFILE,
    "TB323FU": TB323FU_PROFILE,
    "TB710FU": TB710FU_PROFILE,
    "TB324ZC": TB324ZC_PROFILE,
}

TEST_THIRD_PROFILE = {
    "displayName": "Synthetic Test Device",
    "compatible": {"soc": "TEST-SOC", "device": "synthetic"},
    "dtb": "synthetic/test-third.dtb",
    "required": ["vendor,test-third"],
    "forbidden": ["vendor,something-else"],
    "extraArgs": ["test.flag=1"],
    "runtimeConfig": "configs/test_third_defconfig",
    "runtimeCmakeArgs": ["-DTEST_THIRD=ON", "-DTEST_THIRD_LEVEL=2"],
    "bootPartitionBytes": 4096,
    "diagnosticMode": "verbose",
}

_DELETE = object()


def _import_helper():
    spec = importlib.util.spec_from_file_location("edl_device_config", str(HELPER_PATH))
    if spec is None or spec.loader is None:
        raise AssertionError(f"cannot import {HELPER_PATH}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


HELPER = _import_helper()


def _valid_document(profiles=None):
    if profiles is None:
        profiles = copy.deepcopy(REAL_PROFILES)
    return {
        "schemaVersion": SCHEMA_VERSION,
        "runtimeSource": RUNTIME_SOURCE,
        "profiles": profiles,
    }


def _set(keys, value=_DELETE):
    def mutate(document):
        target = document
        for key in keys[:-1]:
            target = target[key]
        if value is _DELETE:
            del target[keys[-1]]
        else:
            target[keys[-1]] = value

    return mutate


def _rename_model(name):
    def mutate(document):
        document["profiles"][name] = document["profiles"].pop("TB322FC")

    return mutate


def _invalid_cases():
    profile = ("profiles", "TB322FC")
    compatible = profile + ("compatible",)
    cases = [
        ("schemaVersion missing", _set(("schemaVersion",))),
        ("schemaVersion is a string", _set(("schemaVersion",), "1")),
        ("schemaVersion is a boolean", _set(("schemaVersion",), True)),
        ("schemaVersion is two", _set(("schemaVersion",), 2)),
        ("runtimeSource missing", _set(("runtimeSource",))),
        ("runtimeSource empty", _set(("runtimeSource",), "")),
        ("runtimeSource absolute", _set(("runtimeSource",), "/devices/x")),
        ("runtimeSource backslash", _set(("runtimeSource",), "devices\\x")),
        ("runtimeSource dot segment", _set(("runtimeSource",), "./devices/x")),
        ("runtimeSource dotdot segment", _set(("runtimeSource",), "devices/../x")),
        ("runtimeSource empty segment", _set(("runtimeSource",), "devices//x")),
        ("runtimeSource control character", _set(("runtimeSource",), "devices/\x01x")),
        ("runtimeSource not a string", _set(("runtimeSource",), 5)),
        ("profiles missing", _set(("profiles",))),
        ("profiles not a mapping", _set(("profiles",), [])),
        ("profiles empty", _set(("profiles",), {})),
        ("profile not a mapping", _set(profile, [])),
        ("model empty", _rename_model("")),
        ("model is dot", _rename_model(".")),
        ("model is dotdot", _rename_model("..")),
        ("model carries a slash", _rename_model("TB/322")),
        ("model carries a backslash", _rename_model("TB\\322")),
        ("model carries a control character", _rename_model("TB\x02322")),
        ("displayName missing", _set(profile + ("displayName",))),
        ("displayName empty", _set(profile + ("displayName",), "")),
        ("displayName not a string", _set(profile + ("displayName",), 5)),
        ("compatible missing", _set(compatible)),
        ("compatible not a mapping", _set(compatible, [])),
        ("compatible soc missing", _set(compatible + ("soc",))),
        ("compatible soc empty", _set(compatible + ("soc",), "")),
        ("compatible soc not a string", _set(compatible + ("soc",), 5)),
        ("compatible device missing", _set(compatible + ("device",))),
        ("compatible device empty", _set(compatible + ("device",), "")),
        ("compatible device not a string", _set(compatible + ("device",), 5)),
        ("dtb missing", _set(profile + ("dtb",))),
        ("dtb empty", _set(profile + ("dtb",), "")),
        ("dtb absolute", _set(profile + ("dtb",), "/qcom/board.dtb")),
        ("dtb backslash", _set(profile + ("dtb",), "qcom\\board.dtb")),
        ("dtb dot segment", _set(profile + ("dtb",), "qcom/./board.dtb")),
        ("dtb dotdot segment", _set(profile + ("dtb",), "qcom/../board.dtb")),
        ("dtb control character", _set(profile + ("dtb",), "qcom/board\x00.dtb")),
        ("dtb not a string", _set(profile + ("dtb",), 7)),
        ("required missing", _set(profile + ("required",))),
        ("required is a string", _set(profile + ("required",), "lenovo,elden")),
        ("required element not a string", _set(profile + ("required",), ["ok", 5])),
        ("required is a mapping", _set(profile + ("required",), {"a": "b"})),
        ("forbidden missing", _set(profile + ("forbidden",))),
        ("forbidden is a string", _set(profile + ("forbidden",), "lenovo,elden")),
        ("forbidden element not a string", _set(profile + ("forbidden",), [1])),
        ("forbidden is a mapping", _set(profile + ("forbidden",), {"a": "b"})),
        ("extraArgs missing", _set(profile + ("extraArgs",))),
        ("extraArgs is a string", _set(profile + ("extraArgs",), "console=tty0")),
        ("extraArgs element not a string", _set(profile + ("extraArgs",), [5])),
        ("extraArgs element with newline", _set(profile + ("extraArgs",), ["a\nb"])),
        ("extraArgs element with carriage return", _set(profile + ("extraArgs",), ["a\rb"])),
        ("extraArgs element with NUL", _set(profile + ("extraArgs",), ["a\x00b"])),
        ("runtimeConfig missing", _set(profile + ("runtimeConfig",))),
        ("runtimeConfig empty", _set(profile + ("runtimeConfig",), "")),
        ("runtimeConfig absolute", _set(profile + ("runtimeConfig",), "/configs/x")),
        ("runtimeConfig backslash", _set(profile + ("runtimeConfig",), "configs\\x")),
        ("runtimeConfig dotdot segment", _set(profile + ("runtimeConfig",), "configs/../x")),
        ("runtimeConfig not a string", _set(profile + ("runtimeConfig",), 3)),
        ("runtimeCmakeArgs missing", _set(profile + ("runtimeCmakeArgs",))),
        ("runtimeCmakeArgs is a string", _set(profile + ("runtimeCmakeArgs",), "-DX=1")),
        ("runtimeCmakeArgs element not a string", _set(profile + ("runtimeCmakeArgs",), [5])),
        (
            "runtimeCmakeArgs element with newline",
            _set(profile + ("runtimeCmakeArgs",), ["-DX=1\n-DY=2"]),
        ),
        (
            "runtimeCmakeArgs element with NUL",
            _set(profile + ("runtimeCmakeArgs",), ["-DX=1\x00"]),
        ),
        ("runtimeCmakeArgs is a mapping", _set(profile + ("runtimeCmakeArgs",), {})),
        ("bootPartitionBytes missing", _set(profile + ("bootPartitionBytes",))),
        ("bootPartitionBytes is true", _set(profile + ("bootPartitionBytes",), True)),
        ("bootPartitionBytes is false", _set(profile + ("bootPartitionBytes",), False)),
        ("bootPartitionBytes zero", _set(profile + ("bootPartitionBytes",), 0)),
        ("bootPartitionBytes negative", _set(profile + ("bootPartitionBytes",), -4096)),
        ("bootPartitionBytes is a string", _set(profile + ("bootPartitionBytes",), "100663296")),
        ("bootPartitionBytes is a float", _set(profile + ("bootPartitionBytes",), 100663296.0)),
        ("bootPartitionBytes is null", _set(profile + ("bootPartitionBytes",), None)),
        ("diagnosticMode missing", _set(profile + ("diagnosticMode",))),
        ("diagnosticMode unknown", _set(profile + ("diagnosticMode",), "debug")),
        ("diagnosticMode uppercase", _set(profile + ("diagnosticMode",), "RD-BREAK")),
        ("diagnosticMode empty", _set(profile + ("diagnosticMode",), "")),
        ("diagnosticMode not a string", _set(profile + ("diagnosticMode",), 5)),
    ]
    return cases


def _run_cli(argv):
    stdout = io.StringIO()
    stderr = io.StringIO()
    try:
        with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
            code = HELPER.main(list(argv))
    except SystemExit as exit_error:
        code = exit_error.code if isinstance(exit_error.code, int) else 1
    return code, stdout.getvalue(), stderr.getvalue()


class TempConfigMixin:
    """Temporary configuration documents; tempfile honours TMPDIR."""

    def make_directory(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        return Path(directory.name)

    def write_config(self, document, directory=None, name="edl-devices.json"):
        if directory is None:
            directory = self.make_directory()
        path = Path(directory) / name
        path.write_text(json.dumps(document), encoding="utf-8")
        return path

    def write_text(self, text, name="edl-devices.json"):
        path = self.make_directory() / name
        path.write_text(text, encoding="utf-8")
        return path


class RealConfigurationTests(TempConfigMixin, unittest.TestCase):
    def test_document_matches_the_production_profiles(self):
        document = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
        self.assertEqual(document["schemaVersion"], SCHEMA_VERSION)
        self.assertEqual(document["runtimeSource"], RUNTIME_SOURCE)
        self.assertEqual(document["profiles"], REAL_PROFILES)

    def test_document_keeps_json_lists_and_model_order(self):
        document = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
        self.assertEqual(list(document["profiles"]), ["TB322FC", "TB323FU", "TB710FU", "TB324ZC"])
        for name, profile in document["profiles"].items():
            with self.subTest(profile=name):
                for field in ("required", "forbidden", "extraArgs", "runtimeCmakeArgs"):
                    self.assertIsInstance(profile[field], list)
                self.assertEqual(profile["bootPartitionBytes"], BOOT_PARTITION_BYTES)
                self.assertIn(profile["diagnosticMode"], ("rd-break", "verbose"))

    def test_load_configuration_returns_the_document(self):
        configuration = HELPER.load_configuration(CONFIG_PATH)
        self.assertEqual(configuration["schemaVersion"], SCHEMA_VERSION)
        self.assertEqual(configuration["runtimeSource"], RUNTIME_SOURCE)
        self.assertEqual(list(configuration["profiles"]), ["TB322FC", "TB323FU", "TB710FU", "TB324ZC"])
        self.assertEqual(configuration["profiles"]["TB322FC"], TB322FC_PROFILE)
        self.assertEqual(configuration["profiles"]["TB323FU"], TB323FU_PROFILE)
        self.assertEqual(configuration["profiles"]["TB710FU"], TB710FU_PROFILE)
        self.assertEqual(configuration["profiles"]["TB324ZC"], TB324ZC_PROFILE)

    def test_load_configuration_preserves_list_order(self):
        configuration = HELPER.load_configuration(CONFIG_PATH)
        self.assertEqual(
            list(configuration["profiles"]["TB322FC"]["forbidden"]),
            TB322FC_PROFILE["forbidden"],
        )
        self.assertEqual(
            list(configuration["profiles"]["TB323FU"]["extraArgs"]),
            TB323FU_PROFILE["extraArgs"],
        )
        self.assertEqual(
            list(configuration["profiles"]["TB323FU"]["runtimeCmakeArgs"]),
            TB323FU_PROFILE["runtimeCmakeArgs"],
        )

    def test_tb322fc_declares_every_committed_adsp_firmware(self):
        configuration = HELPER.load_configuration(CONFIG_PATH)
        declared = set(configuration["profiles"]["TB322FC"]["bootRequirements"]["earlyFirmware"])
        firmware_root = REPO_ROOT / "system_files" / "usr" / "lib" / "firmware"
        adsp_dir = firmware_root / "qcom" / "sm8750"
        committed_paths = [adsp_dir / "adsp.mdt", adsp_dir / "adsp_dtb.mdt"]
        committed_paths.extend(adsp_dir.glob("adsp.b[0-9][0-9]"))
        committed_paths.extend(adsp_dir.glob("adsp_dtb.b[0-9][0-9]"))
        committed = {
            path.relative_to(firmware_root).as_posix()
            for path in committed_paths
            if path.is_file()
        }
        self.assertTrue(committed, "expected committed ADSP firmware files")
        self.assertIn("qcom/sm8750/adsp.mdt", committed)
        self.assertIn("qcom/sm8750/adsp_dtb.mdt", committed)
        self.assertEqual(sorted(committed - declared), [])

    def test_tb710fu_early_dsp_firmware_matches_committed_bundle(self):
        # remoteproc (qcom_q6v5_pas) probes in the initramfs and requests the ADSP/CDSP images once;
        # without them there the DSPs stay offline (no battery, sound or sensors) until started by hand.
        configuration = HELPER.load_configuration(CONFIG_PATH)
        boot = configuration["profiles"]["TB710FU"]["bootRequirements"]
        bundle = REPO_ROOT / "devices" / "lenovo-tb710fu" / "firmware"
        sums = {}
        for line in (bundle / "SHA256SUMS").read_text().splitlines():
            digest, name = line.split(maxsplit=1)
            sums[name] = digest
        dsp = sorted(
            name for name in sums
            if re.fullmatch(r"qcom/sm8650/xiaoxin/gt/[ac]dsp(_dtb)?\.mbn", name)
        )
        self.assertEqual(len(dsp), 4)
        self.assertEqual(sorted(set(dsp) - set(boot["earlyFirmware"])), [])
        for name in dsp:
            self.assertEqual(boot["firmwareSha256"].get(name), sums[name], name)
        self.assertIn("qcom_q6v5_pas", boot["earlyDrivers"])

    def test_tb710fu_early_bluetooth_firmware(self):
        # The shared initramfs carries hci_uart/btqca (TB322FC needs them early), so the WCN7850 is set up
        # there too and requests its patch and NVM once; without them hci0 comes up with the ROM placeholder
        # address before bluetoothd starts (#233).
        configuration = HELPER.load_configuration(CONFIG_PATH)
        boot = configuration["profiles"]["TB710FU"]["bootRequirements"]
        for name in ("qca/hmtbtfw20.tlv", "qca/hmtnv20.bin"):
            self.assertIn(name, boot["earlyFirmware"])
        for driver in ("hci_uart", "btqca"):
            self.assertIn(driver, boot["earlyDrivers"])


class SelectionTests(unittest.TestCase):
    def setUp(self):
        self.configuration = HELPER.load_configuration(CONFIG_PATH)

    def test_default_selects_every_model_in_configuration_order(self):
        self.assertEqual(
            HELPER.select_models(self.configuration), ("TB322FC", "TB323FU", "TB710FU", "TB324ZC")
        )

    def test_single_model_selection(self):
        self.assertEqual(HELPER.select_models(self.configuration, ["TB323FU"]), ("TB323FU",))

    def test_selection_follows_configuration_order(self):
        self.assertEqual(
            HELPER.select_models(self.configuration, ["TB323FU", "TB322FC"]),
            ("TB322FC", "TB323FU"),
        )

    def test_unknown_model_is_rejected(self):
        with self.assertRaises(ValueError):
            HELPER.select_models(self.configuration, ["TB9999"])

    def test_duplicate_model_is_rejected(self):
        with self.assertRaises(ValueError):
            HELPER.select_models(self.configuration, ["TB322FC", "TB322FC"])

    def test_empty_selection_is_rejected(self):
        with self.assertRaises(ValueError):
            HELPER.select_models(self.configuration, [])


class SyntheticProfileTests(TempConfigMixin, unittest.TestCase):
    def _configuration(self, profiles):
        path = self.write_config(_valid_document(profiles))
        return path, HELPER.load_configuration(path)

    def test_third_profile_loads_with_a_custom_boot_budget(self):
        profile = copy.deepcopy(TEST_THIRD_PROFILE)
        profile["bootPartitionBytes"] = 777777
        _path, configuration = self._configuration(
            {
                "TB322FC": copy.deepcopy(TB322FC_PROFILE),
                "TB323FU": copy.deepcopy(TB323FU_PROFILE),
                "TEST_THIRD": profile,
            }
        )
        self.assertEqual(configuration["profiles"]["TEST_THIRD"]["bootPartitionBytes"], 777777)
        self.assertEqual(configuration["profiles"]["TEST_THIRD"], profile)

    def test_third_profile_is_selected_by_default_after_the_real_models(self):
        _path, configuration = self._configuration(
            {
                "TB322FC": copy.deepcopy(TB322FC_PROFILE),
                "TB323FU": copy.deepcopy(TB323FU_PROFILE),
                "TEST_THIRD": copy.deepcopy(TEST_THIRD_PROFILE),
            }
        )
        self.assertEqual(
            HELPER.select_models(configuration),
            ("TB322FC", "TB323FU", "TEST_THIRD"),
        )

    def test_synthetic_document_alone_has_no_fixed_model_count(self):
        _path, configuration = self._configuration(
            {"TEST_THIRD": copy.deepcopy(TEST_THIRD_PROFILE)}
        )
        self.assertEqual(HELPER.select_models(configuration), ("TEST_THIRD",))
        self.assertEqual(
            HELPER.select_models(configuration, ["TEST_THIRD"]), ("TEST_THIRD",)
        )

    def test_synthetic_subset_keeps_configuration_order(self):
        _path, configuration = self._configuration(
            {
                "TB322FC": copy.deepcopy(TB322FC_PROFILE),
                "TEST_THIRD": copy.deepcopy(TEST_THIRD_PROFILE),
            }
        )
        self.assertEqual(
            HELPER.select_models(configuration, ["TEST_THIRD", "TB322FC"]),
            ("TB322FC", "TEST_THIRD"),
        )
        self.assertEqual(
            HELPER.select_models(configuration, ["TEST_THIRD"]), ("TEST_THIRD",)
        )


class CliTests(TempConfigMixin, unittest.TestCase):
    def _config(self):
        return str(CONFIG_PATH)

    def _synthetic_third_config(self):
        return str(
            self.write_config(
                _valid_document(
                    {
                        "TB322FC": copy.deepcopy(TB322FC_PROFILE),
                        "TEST_THIRD": copy.deepcopy(TEST_THIRD_PROFILE),
                    }
                )
            )
        )

    def test_models_lists_every_selected_id(self):
        code, stdout, _stderr = _run_cli(["--config", self._config(), "--format", "models"])
        self.assertEqual(code, 0)
        self.assertEqual(stdout.splitlines(), ["TB322FC", "TB323FU", "TB710FU", "TB324ZC"])

    def test_models_lists_a_synthetic_third_profile(self):
        config = self._synthetic_third_config()
        code, stdout, _stderr = _run_cli(["--config", config, "--format", "models"])
        self.assertEqual(code, 0)
        self.assertEqual(stdout.splitlines(), ["TB322FC", "TEST_THIRD"])
        code, stdout, _stderr = _run_cli(
            ["--config", config, "--format", "models", "--model", "TEST_THIRD"]
        )
        self.assertEqual(code, 0)
        self.assertEqual(stdout.splitlines(), ["TEST_THIRD"])

    def test_models_honours_a_single_model(self):
        code, stdout, _stderr = _run_cli(
            ["--config", self._config(), "--format", "models", "--model", "TB323FU"]
        )
        self.assertEqual(code, 0)
        self.assertEqual(stdout.splitlines(), ["TB323FU"])

    def test_models_keeps_configuration_order_for_reversed_selection(self):
        code, stdout, _stderr = _run_cli(
            [
                "--config",
                self._config(),
                "--format",
                "models",
                "--model",
                "TB323FU",
                "--model",
                "TB322FC",
            ]
        )
        self.assertEqual(code, 0)
        self.assertEqual(stdout.splitlines(), ["TB322FC", "TB323FU"])

    def test_runtime_source_prints_the_single_source_path(self):
        code, stdout, _stderr = _run_cli(
            ["--config", self._config(), "--format", "runtime-source"]
        )
        self.assertEqual(code, 0)
        self.assertEqual(stdout.splitlines(), [RUNTIME_SOURCE])

    def test_runtime_plan_prints_model_and_config_pairs(self):
        code, stdout, _stderr = _run_cli(
            ["--config", self._config(), "--format", "runtime-plan"]
        )
        self.assertEqual(code, 0)
        self.assertEqual(
            stdout.splitlines(),
            [
                "TB322FC\tconfigs/tb322fc_android_defconfig",
                "TB323FU\tconfigs/tb323fu_unified_defconfig",
                "TB710FU\tconfigs/tb710fu_android_defconfig",
                "TB324ZC\tconfigs/tb324zc_disk_defconfig",
            ],
        )

    def test_runtime_plan_includes_a_synthetic_third_profile(self):
        config = self._synthetic_third_config()
        code, stdout, _stderr = _run_cli(
            ["--config", config, "--format", "runtime-plan"]
        )
        self.assertEqual(code, 0)
        self.assertEqual(
            stdout.splitlines(),
            [
                "TB322FC\tconfigs/tb322fc_android_defconfig",
                "TEST_THIRD\tconfigs/test_third_defconfig",
            ],
        )
        code, stdout, _stderr = _run_cli(
            ["--config", config, "--format", "runtime-plan", "--model", "TEST_THIRD"]
        )
        self.assertEqual(code, 0)
        self.assertEqual(stdout.splitlines(), ["TEST_THIRD\tconfigs/test_third_defconfig"])

    def test_runtime_args_emits_one_argument_per_line(self):
        code, stdout, _stderr = _run_cli(
            [
                "--config",
                self._config(),
                "--format",
                "runtime-args",
                "--model",
                "TB323FU",
            ]
        )
        self.assertEqual(code, 0)
        self.assertEqual(
            stdout.splitlines(), ["-DKSHIM_TB323FU_ANDROID_TOUCH_4M8_TRIAL=ON"]
        )

    def test_runtime_args_supports_a_third_synthetic_profile(self):
        path = self.write_config(
            _valid_document(
                {
                    "TB322FC": copy.deepcopy(TB322FC_PROFILE),
                    "TEST_THIRD": copy.deepcopy(TEST_THIRD_PROFILE),
                }
            )
        )
        code, stdout, _stderr = _run_cli(
            ["--config", str(path), "--format", "runtime-args", "--model", "TEST_THIRD"]
        )
        self.assertEqual(code, 0)
        self.assertEqual(stdout.splitlines(), ["-DTEST_THIRD=ON", "-DTEST_THIRD_LEVEL=2"])

    def test_runtime_args_with_an_empty_array_emits_nothing(self):
        profile = copy.deepcopy(TEST_THIRD_PROFILE)
        profile["runtimeCmakeArgs"] = []
        path = self.write_config(_valid_document({"TEST_THIRD": profile}))
        code, stdout, _stderr = _run_cli(
            ["--config", str(path), "--format", "runtime-args", "--model", "TEST_THIRD"]
        )
        self.assertEqual(code, 0)
        self.assertEqual(stdout.strip(), "")

    def test_runtime_args_requires_exactly_one_selected_profile(self):
        code, _stdout, stderr = _run_cli(
            ["--config", self._config(), "--format", "runtime-args"]
        )
        self.assertNotEqual(code, 0)
        self.assertTrue(stderr.strip())

    def test_runtime_args_rejects_two_selected_profiles(self):
        code, _stdout, stderr = _run_cli(
            [
                "--config",
                self._config(),
                "--format",
                "runtime-args",
                "--model",
                "TB322FC",
                "--model",
                "TB323FU",
            ]
        )
        self.assertNotEqual(code, 0)
        self.assertTrue(stderr.strip())

    def test_runtime_args_rejects_an_unknown_model(self):
        code, _stdout, stderr = _run_cli(
            ["--config", self._config(), "--format", "runtime-args", "--model", "TB9999"]
        )
        self.assertNotEqual(code, 0)
        self.assertTrue(stderr.strip())

    def test_readme_lists_display_name_and_model(self):
        code, stdout, _stderr = _run_cli(
            ["--config", self._config(), "--format", "readme"]
        )
        self.assertEqual(code, 0)
        self.assertEqual(
            stdout.splitlines(),
            [
                "Lenovo Legion Y700 Gen 4 (TB322FC)",
                "Lenovo Legion Y700 Gen 5 (TB323FU)",
                "Lenovo Xiaoxin Pad Pro GT (TB710FU)",
                "Lenovo Legion Y700 Wuji (TB324ZC)",
            ],
        )

    def test_readme_includes_a_synthetic_third_profile(self):
        config = self._synthetic_third_config()
        code, stdout, _stderr = _run_cli(["--config", config, "--format", "readme"])
        self.assertEqual(code, 0)
        self.assertEqual(
            stdout.splitlines(),
            ["Lenovo Legion Y700 Gen 4 (TB322FC)", "Synthetic Test Device (TEST_THIRD)"],
        )
        code, stdout, _stderr = _run_cli(
            ["--config", config, "--format", "readme", "--model", "TEST_THIRD"]
        )
        self.assertEqual(code, 0)
        self.assertEqual(stdout.splitlines(), ["Synthetic Test Device (TEST_THIRD)"])

    def test_json_prints_the_whole_document(self):
        code, stdout, _stderr = _run_cli(
            ["--config", self._config(), "--format", "json"]
        )
        self.assertEqual(code, 0)
        self.assertEqual(
            json.loads(stdout),
            {
                "schemaVersion": SCHEMA_VERSION,
                "runtimeSource": RUNTIME_SOURCE,
                "profiles": REAL_PROFILES,
            },
        )

    def test_json_keeps_only_the_selected_profiles(self):
        code, stdout, _stderr = _run_cli(
            [
                "--config",
                self._config(),
                "--format",
                "json",
                "--model",
                "TB323FU",
            ]
        )
        self.assertEqual(code, 0)
        document = json.loads(stdout)
        self.assertEqual(document["schemaVersion"], SCHEMA_VERSION)
        self.assertEqual(document["runtimeSource"], RUNTIME_SOURCE)
        self.assertEqual(list(document["profiles"]), ["TB323FU"])
        self.assertEqual(document["profiles"]["TB323FU"], TB323FU_PROFILE)

    def test_json_keeps_a_synthetic_profile_intact(self):
        path = self.write_config(
            _valid_document({"TEST_THIRD": copy.deepcopy(TEST_THIRD_PROFILE)})
        )
        code, stdout, _stderr = _run_cli(["--config", str(path), "--format", "json"])
        self.assertEqual(code, 0)
        self.assertEqual(
            json.loads(stdout)["profiles"], {"TEST_THIRD": TEST_THIRD_PROFILE}
        )

    def test_missing_config_file_fails(self):
        missing = str(self.make_directory() / "absent.json")
        code, _stdout, stderr = _run_cli(["--config", missing, "--format", "models"])
        self.assertNotEqual(code, 0)
        self.assertTrue(stderr.strip())

    def test_malformed_config_file_fails(self):
        path = self.write_text("{ not json")
        code, _stdout, stderr = _run_cli(["--config", str(path), "--format", "models"])
        self.assertNotEqual(code, 0)
        self.assertTrue(stderr.strip())

    def test_invalid_config_document_fails(self):
        path = self.write_config(_valid_document({"TB322FC": {"displayName": ""}}))
        code, _stdout, stderr = _run_cli(["--config", str(path), "--format", "models"])
        self.assertNotEqual(code, 0)
        self.assertTrue(stderr.strip())

    def test_unknown_format_fails(self):
        code, _stdout, stderr = _run_cli(
            ["--config", self._config(), "--format", "yaml"]
        )
        self.assertNotEqual(code, 0)
        self.assertTrue(stderr.strip())

    def test_missing_config_argument_fails(self):
        code, _stdout, stderr = _run_cli(["--format", "models"])
        self.assertNotEqual(code, 0)
        self.assertTrue(stderr.strip())


class ConfigurationValidationTests(TempConfigMixin, unittest.TestCase):
    def test_root_must_be_a_mapping(self):
        for payload in ([], "text", 5, None):
            with self.subTest(payload=payload):
                path = self.write_config(payload)
                with self.assertRaises(ValueError):
                    HELPER.load_configuration(path)

    def test_malformed_documents_are_rejected(self):
        for label, mutate in _invalid_cases():
            with self.subTest(case=label):
                document = _valid_document()
                mutate(document)
                path = self.write_config(document)
                with self.assertRaises(ValueError):
                    HELPER.load_configuration(path)

    def test_empty_argument_and_compatibility_lists_are_allowed(self):
        profile = copy.deepcopy(TB322FC_PROFILE)
        profile["extraArgs"] = []
        profile["runtimeCmakeArgs"] = []
        profile["required"] = ["vendor,single"]
        profile["forbidden"] = ["vendor,other"]
        path = self.write_config(_valid_document({"TB322FC": profile}))
        configuration = HELPER.load_configuration(path)
        self.assertEqual(configuration["profiles"]["TB322FC"], profile)

    def test_any_positive_boot_budget_is_allowed(self):
        for budget in (1, 4096, BOOT_PARTITION_BYTES, 1 << 40):
            with self.subTest(budget=budget):
                profile = copy.deepcopy(TB322FC_PROFILE)
                profile["bootPartitionBytes"] = budget
                path = self.write_config(_valid_document({"TB322FC": profile}))
                configuration = HELPER.load_configuration(path)
                self.assertEqual(
                    configuration["profiles"]["TB322FC"]["bootPartitionBytes"], budget
                )

    def test_synthetic_model_identifier_is_allowed(self):
        path = self.write_config(
            _valid_document({"TEST_THIRD_2": copy.deepcopy(TEST_THIRD_PROFILE)})
        )
        configuration = HELPER.load_configuration(path)
        self.assertEqual(list(configuration["profiles"]), ["TEST_THIRD_2"])

    def test_model_identifier_with_dots_is_allowed(self):
        path = self.write_config(
            _valid_document({"TEST.THREE-2": copy.deepcopy(TEST_THIRD_PROFILE)})
        )
        configuration = HELPER.load_configuration(path)
        self.assertEqual(list(configuration["profiles"]), ["TEST.THREE-2"])
        self.assertEqual(HELPER.select_models(configuration), ("TEST.THREE-2",))
        self.assertEqual(
            HELPER.select_models(configuration, ["TEST.THREE-2"]), ("TEST.THREE-2",)
        )


if __name__ == "__main__":
    unittest.main()
