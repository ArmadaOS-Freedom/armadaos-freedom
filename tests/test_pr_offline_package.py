"""Exercise the keyless handoff and consumer-compatible signing with a fixture key."""

import base64
import hashlib
import importlib.util
import json
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
import zipfile

import test_update_package_builder as fixture
from updates.package_contract import PackageError, load_package, require_operation
from updates.package_media import verify_parts
from updates.signature import verify_document

SCRIPT = fixture.ROOT / "build_files/sign-pr-offline.py"
sys.path.insert(0, str(SCRIPT.parent))
VERSION = "20261219.aaaaaaa"
SHIPPED_MODELS = ("TB322FC", "TB323FU", "TB710FU", "TB324ZC")


def load_signer():
    spec = importlib.util.spec_from_file_location("sign_pr_offline", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class PreviewPackageTests(unittest.TestCase):
    def make_candidate(self, root, *, commit=fixture.COMMIT, dtb_commit=fixture.COMMIT):
        # A raw ARM64 Image header and a small real FDT with /chosen/release-commit.
        kernel = bytearray(128)
        kernel[56:60] = b"ARM\x64"
        dtb = subprocess.run(["dtc", "-q", "-I", "dts", "-O", "dtb"], check=True,
                             input=f'/dts-v1/; / {{ chosen {{ armada,release-commit = "{dtb_commit}"; }}; }};'.encode(),
                             stdout=subprocess.PIPE).stdout

        def candidate(bundle, models, members):
            bundle.update(version=VERSION, offlineUpgrade=True, prOfflineCandidate=True)
            for doc in models.values():
                doc.update(version=VERSION, testOnly=True,
                           bootRecipe={"linuxBootSource": "armada-boot-v1"})
                doc["deployment"]["commit"] = commit
                doc["artifacts"][2] = fixture._artifact_entry("kernel", "boot/Image", kernel)
            members.pop("common/boot/Image")
            members["common/boot/kernel.img"] = bytes(kernel)
            members["common/boot/initramfs.img"] = members.pop("common/boot/initramfs.cpio.gz")
            for package in bundle["packages"]:
                for shared in package["sharedFiles"]:
                    if shared["source"] == "common/boot/Image":
                        shared["source"] = "common/boot/kernel.img"
                    elif shared["source"] == "common/boot/initramfs.cpio.gz":
                        shared["source"] = "common/boot/initramfs.img"
            for model in models:
                members[f"pr-offline-boot/{model}.dtb"] = dtb

        return fixture.UpdatePackageBuilderTests()._make_bundle(
            root, models=SHIPPED_MODELS, mutate=candidate,
            archive_name=f"ArmadaOS-Freedom-{VERSION}.zip")

    @unittest.skipUnless(shutil.which("dtc") and shutil.which("fdtget"), "device tree tools are required")
    def test_prepares_then_signs_a_two_layer_package_for_the_current_updater(self):
        signer = load_signer()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "asset").mkdir()
            (root / "prepared").mkdir()
            (root / "out").mkdir()
            archive = self.make_candidate(root / "asset")
            prepared = root / "prepared"
            out = root / "out"
            plan = signer.prepare_candidate(archive, prepared, source=fixture.REV, run=900,
                                            attempt=2, part_bytes=4096)
            self.assertEqual("pr-900.2", plan["releaseId"])
            self.assertEqual(["offline-upgrade"], plan["operations"])
            self.assertEqual(VERSION, plan["version"])
            self.assertEqual(fixture.REV, plan["sourceRevision"])
            self.assertEqual(set(SHIPPED_MODELS), set(plan["supportedModels"]))

            key, pub = root / "test.key", root / "test.pub"
            subprocess.run(["openssl", "genpkey", "-algorithm", "EC", "-pkeyopt",
                            "ec_paramgen_curve:P-256", "-out", key], check=True)
            subprocess.run(["openssl", "pkey", "-in", key, "-pubout", "-out", pub], check=True)
            signed = []
            def sign(data):
                signed.append(data)
                return subprocess.run(["openssl", "dgst", "-sha256", "-sign", key],
                                      input=data, stdout=subprocess.PIPE, check=True).stdout

            volume = prepared / plan["parts"][0]["fileName"]
            original = volume.read_bytes()
            volume.write_bytes(b"!" + original[1:])
            with self.assertRaises(ValueError):
                signer.sign_candidate(prepared, out, signer=sign, public_key=pub)
            self.assertEqual([], signed)
            self.assertEqual([], list(out.iterdir()))
            volume.write_bytes(original)
            signer.sign_candidate(prepared, out, signer=sign, public_key=pub)
            self.assertEqual(len(SHIPPED_MODELS) + 1, len(signed))
            doc = out / f"{archive.name}.update.json"
            sig = out / f"{archive.name}.update.json.sig"
            # GitHub wraps the split files and descriptor in a single downloadable ZIP.
            outer = root / "armada-offline-test-pr45.zip"
            with zipfile.ZipFile(outer, "w", compression=zipfile.ZIP_STORED) as wrapper:
                for path in out.iterdir():
                    wrapper.write(path, arcname=path.name)
            with zipfile.ZipFile(outer) as wrapper:
                candidate_package = {doc.name, sig.name, *[part["fileName"] for part in plan["parts"]]}
                self.assertLessEqual(candidate_package, set(wrapper.namelist()))
                package = load_package(wrapper.read(doc.name), wrapper.read(sig.name), trusted_key=pub)
            self.assertEqual(["offline-upgrade"], package["operations"])
            self.assertEqual(hashlib.sha256(archive.read_bytes()).hexdigest(), package["archive"]["sha256"])
            verify_parts(out, package)
            with zipfile.ZipFile(archive) as inner:
                self.assertTrue(json.loads(inner.read("packages/TB323FU/package.json"))["testOnly"])
                expected_dtb = inner.read("pr-offline-boot/TB323FU.dtb")
            for model in ("TB322FC", "TB323FU", "TB710FU"):
                require_operation(package, model, "offline-upgrade", installer_version="1.2.1",
                                  updater_version="0.8.2")
            with self.assertRaisesRegex(PackageError, "restricted to models with dual-slot support"):
                require_operation(package, "TB324ZC", "offline-upgrade", updater_version="0.8.2")
            for model in SHIPPED_MODELS:
                capsule = package["armadaBootCapsules"][model]
                verify_document(base64.b64decode(capsule["manifest.bin"]),
                                capsule["manifest.sig"].encode(), trusted_key=pub)
                self.assertEqual(expected_dtb, base64.b64decode(capsule["board.dtb"]))
            self.assertEqual(2, struct.unpack_from("<I", base64.b64decode(
                package["armadaBootCapsules"]["TB323FU"]["manifest.bin"]), 12)[0])

    def test_restores_all_oci_volumes_in_order_and_rejects_a_changed_volume(self):
        restore = fixture._load_module("restore_pr_container", "build_files/restore-pr-container.py")
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            name = "armada-container-pr-45-attempt2.tar"
            source, restored = root / name, root / "restored.tar"
            source.write_bytes(b"example-oci-archive")
            fixture._SPLITTER.split_archive(source, root, part_bytes=5)
            restore.restore(root, name, restored)
            self.assertEqual(b"example-oci-archive", restored.read_bytes())
            (root / (name + ".002")).write_bytes(b"wrong")
            with self.assertRaisesRegex(ValueError, "part size or digest mismatch"):
                restore.restore(root, name, root / "rejected.tar")

    def test_changed_artifact_bytes_are_rejected(self):
        signer = load_signer()
        with tempfile.TemporaryDirectory() as tmp:
            archive = Path(tmp) / "candidate.zip"
            archive.write_bytes(b"approved")
            digest = "sha256:" + hashlib.sha256(b"approved").hexdigest()
            signer._verify_artifact(archive, 8, digest)
            archive.write_bytes(b"replaced")
            with self.assertRaisesRegex(ValueError, "artifact digest"):
                signer._verify_artifact(archive, 8, digest)

    @unittest.skipUnless(shutil.which("dtc") and shutil.which("fdtget"), "device tree tools are required")
    def test_different_revision_or_boot_binding_fails_before_signing(self):
        signer = load_signer()
        for source, dtb_commit in ((fixture.ALT_REV, fixture.COMMIT),
                                   (fixture.REV, fixture.ALT_COMMIT)):
            with self.subTest(source=source, dtb_commit=dtb_commit), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                prepared = root / "prepared"
                prepared.mkdir()
                archive = self.make_candidate(root, dtb_commit=dtb_commit)
                with self.assertRaisesRegex(ValueError, "candidate version|source revision|deployment commit"):
                    signer.prepare_candidate(archive, prepared, source=source, run=900,
                                             attempt=2, part_bytes=4096)
                self.assertFalse((prepared / "descriptor.json").exists())
