#!/usr/bin/env python3
"""Prepare or sign an offline-only test package from an approved PR artifact."""

import argparse
import base64
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile

from universal_package import _members, _member_json, _read_metadata, build_descriptor
from updates.models import DISK_BOOT_MODELS
from updates.package_contract import load_package, validate_package
from updates.package_media import verify_parts
from updates.signature import MAX_DOCUMENT_BYTES, verify_document

ROOT = Path(__file__).resolve().parents[1]
PUBLIC_KEY = ROOT / "system_files/etc/pki/containers/armadaos-freedom.pub"
MODELS = frozenset(DISK_BOOT_MODELS)
VERSION = re.compile(r"[0-9]{8}\.[0-9a-f]{7,40}")
CHUNK = 1024**2


def _copy_member(zf, members, path, dest, limit):
    info = members.get(path)
    if info is None or not 0 < info.file_size <= limit:
        raise ValueError(f"missing or oversized member: {path}")
    digest = hashlib.sha256()
    with zf.open(info) as reader, dest.open("xb") as writer:
        while block := reader.read(CHUNK):
            digest.update(block)
            writer.write(block)
    return info.file_size, digest.hexdigest()


def _candidate_documents(zf, source):
    members = _members(zf)
    bundle = _member_json(zf, members, "bundle.json")
    version = bundle.get("version")
    if (bundle.get("prOfflineCandidate") is not True or bundle.get("offlineUpgrade") is not True
            or not isinstance(version, str) or not VERSION.fullmatch(version)
            or not re.fullmatch(r"[0-9a-f]{40}", source) or not source.startswith(version.split(".")[1])):
        raise ValueError("candidate version or offline capability does not match the PR build")
    packages = bundle.get("packages")
    if not isinstance(packages, list) or len(packages) != len(MODELS):
        raise ValueError("candidate must contain all shipped ARMADA_BOOT models")
    docs = {}
    for item in packages:
        model = item.get("deviceModel")
        if model not in MODELS or model in docs:
            raise ValueError("candidate contains an unexpected or duplicate model")
        doc = _member_json(zf, members, f"{item['directory']}/package.json")
        if doc.get("sourceCommit") != source:
            raise ValueError("candidate source revision does not match the approved merge commit")
        docs[model] = doc
    return version, members, docs


def _boot_capsules(zf, members, docs, directory):
    common = {}
    for field, member in (("kernel", "common/boot/kernel.img"),
                          ("initramfs", "common/boot/initramfs.img")):
        dest = directory / field
        sha = _copy_member(zf, members, member, dest, 128 * CHUNK)
        common[field] = (dest, sha)

    def b64(value):
        return base64.b64encode(value).decode("ascii")

    capsules = {}
    for model, doc in sorted(docs.items()):
        dtb = directory / f"{model}.dtb"
        _copy_member(zf, members, f"pr-offline-boot/{model}.dtb", dtb, 256 * 1024)
        actual_commit = subprocess.check_output(
            ["fdtget", "-t", "s", str(dtb), "/chosen", "armada,release-commit"],
            text=True, timeout=15).strip()
        if actual_commit != doc["deployment"]["commit"]:
            raise ValueError(f"{model} device tree does not match the deployment commit")
        manifest = directory / f"{model}.bin"
        subprocess.run([sys.executable, "-B", ROOT / "build_files/boot-disk-manifest.py",
                        "--model", model, "--kernel", common["kernel"][0],
                        "--initramfs", common["initramfs"][0], "--dtb", dtb,
                        "--output", manifest], check=True, timeout=30)
        # Structural placeholder used only before a maintainer opens the signing job.
        capsules[model] = {"board.dtb": b64(dtb.read_bytes()),
                           "manifest.bin": b64(manifest.read_bytes()),
                           "manifest.sig": b64(b"\0" * 8)}
    return capsules, {field: value[1] for field, value in common.items()}


def prepare_candidate(archive, prepared, *, source, run, attempt, part_bytes=None):
    if not prepared.is_dir() or any(prepared.iterdir()):
        raise ValueError("preview preparation directory must be empty")
    with zipfile.ZipFile(archive) as zf:
        version, members, docs = _candidate_documents(zf, source)
        with tempfile.TemporaryDirectory(dir=prepared) as work:
            capsules, boot_files = _boot_capsules(zf, members, docs, Path(work))
    name = f"ArmadaOS-Freedom-{version}.zip"
    canonical = archive.with_name(name)
    if archive != canonical:
        if canonical.exists():
            raise ValueError("canonical candidate filename already exists")
        archive.rename(canonical)

    # Use the same split archive format as normal offline packages.
    args = [sys.executable, "-B", ROOT / "build_files/split-package-archive.py",
            "--input", canonical, "--output", prepared]
    if part_bytes is not None:
        args.extend(["--part-bytes", str(part_bytes)])
    subprocess.run(args, check=True, stdout=subprocess.DEVNULL)
    descriptor = build_descriptor(
        canonical, release_id=f"pr-{run}.{attempt}", minimum_installer_version="0.9.19",
        minimum_updater_version="0.8.2", parts_manifest=prepared / f"{name}.parts.json",
        enable_offline_upgrade=True, pr_boot_capsules=capsules,
    )
    if descriptor["sourceRevision"] != source or set(descriptor["supportedModels"]) != MODELS:
        raise ValueError("candidate descriptor does not match the selected source or models")
    for role, file_identity in boot_files.items():
        records = [entry for entry in descriptor["files"] if entry["role"] == role]
        if len(records) != 1 or (records[0]["bytes"], records[0]["sha256"]) != file_identity:
            raise ValueError(f"boot manifest is not bound to the package {role}")
    _write_document(prepared / "descriptor.json", descriptor)
    return descriptor


def _write_document(path, descriptor):
    data = (json.dumps(descriptor, indent=2, sort_keys=True) + "\n").encode("utf-8")
    if len(data) > MAX_DOCUMENT_BYTES:
        raise ValueError("preview descriptor exceeds the installer size limit")
    with path.open("xb") as stream:
        stream.write(data)
    return data


def sign_candidate(prepared, output, *, signer, public_key):
    if not output.is_dir() or any(output.iterdir()):
        raise ValueError("preview output directory must be empty")
    with (prepared / "descriptor.json").open("rb") as stream:
        descriptor = validate_package(_read_metadata(stream, "preview descriptor"))
    if (descriptor["operations"] != ["offline-upgrade"] or descriptor["recoveryManifests"]
            or descriptor["deckySnapshot"] is not None
            or set(descriptor.get("armadaBootCapsules", ())) != MODELS
            or set(descriptor["supportedModels"]) != MODELS
            or not re.fullmatch(r"pr-[1-9][0-9]*\.[1-9][0-9]*", descriptor["releaseId"])):
        raise ValueError("only prepared PR offline-only descriptors may be signed")
    name = descriptor["archive"]["fileName"]
    manifest_path = prepared / f"{name}.parts.json"
    with manifest_path.open("rb") as stream:
        split = _read_metadata(stream, manifest_path.name)
    if split["archive"] != descriptor["archive"] or split["parts"] != descriptor["parts"]:
        raise ValueError("prepared volumes no longer match the descriptor")
    verify_parts(prepared, descriptor)

    for capsule in descriptor["armadaBootCapsules"].values():
        manifest = base64.b64decode(capsule["manifest.bin"], validate=True)
        signature = signer(manifest)
        encoded = base64.b64encode(signature)
        verify_document(manifest, encoded, trusted_key=public_key)
        capsule["manifest.sig"] = encoded.decode("ascii")
    validate_package(descriptor)
    document = _write_document(output / f"{name}.update.json", descriptor)
    signature = base64.b64encode(signer(document))
    load_package(document, signature, trusted_key=public_key)
    (output / f"{name}.update.json.sig").write_bytes(signature + b"\n")

    for entry in descriptor["parts"]:
        (prepared / entry["fileName"]).rename(output / entry["fileName"])
    shutil.copyfile(manifest_path, output / manifest_path.name)
    (output / "SHA256SUMS").write_text("".join(
        f"{part['sha256']}  {part['fileName']}\n" for part in descriptor["parts"]), encoding="utf-8")
    (output / "README.zh-en.txt").write_text(
        f"Freedom offline PR test package — {descriptor['releaseId']}\n"
        f"Built merge commit: {descriptor['sourceRevision']}\n\n"
        "Use Offline upgrade in the Freedom Installer on a compatible ARMADA_BOOT test device.\n"
        "Not for first installation or a release channel.\n"
        "请在匹配的 ARMADA_BOOT 测试设备上使用 Freedom 安装助手的「离线升级」。\n"
        "此包不用于首次安装，不属于正式更新渠道。\n", encoding="utf-8")
    return descriptor


def cosign(data):
    with tempfile.TemporaryDirectory(prefix="freedom-pr-sign-") as tmp:
        document = Path(tmp) / "document"
        signature = Path(tmp) / "signature"
        document.write_bytes(data)
        subprocess.run(["cosign", "sign-blob", "--yes", "--key", "env://COSIGN_PRIVATE_KEY",
                        "--tlog-upload=false", "--output-signature", signature, document],
                       check=True, capture_output=True, timeout=30)
        return base64.b64decode(signature.read_bytes().strip(), validate=True)


def _verify_artifact(archive, size, digest):
    with archive.open("rb") as stream:
        actual = "sha256:" + hashlib.file_digest(stream, "sha256").hexdigest()
        if archive.stat().st_size != size or actual != digest:
            raise ValueError("download does not match the approved GitHub artifact digest")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="mode", required=True)
    prepare = commands.add_parser("prepare")
    prepare.add_argument("--archive", type=Path, required=True)
    prepare.add_argument("--prepared", type=Path, required=True)
    prepare.add_argument("--source", required=True)
    prepare.add_argument("--run", type=int, required=True)
    prepare.add_argument("--attempt", type=int, required=True)
    prepare.add_argument("--bytes", type=int, required=True)
    prepare.add_argument("--digest", required=True)
    sign = commands.add_parser("sign")
    sign.add_argument("--prepared", type=Path, required=True)
    sign.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    try:
        if args.mode == "prepare":
            _verify_artifact(args.archive, args.bytes, args.digest)
            prepare_candidate(args.archive, args.prepared, source=args.source,
                              run=args.run, attempt=args.attempt)
        else:
            if not os.getenv("COSIGN_PRIVATE_KEY") or not os.getenv("COSIGN_PASSWORD"):
                raise ValueError("the protected signing environment is missing its signing credentials")
            sign_candidate(args.prepared, args.output, signer=cosign, public_key=PUBLIC_KEY)
    except (KeyError, OSError, ValueError, zipfile.BadZipFile, subprocess.SubprocessError) as error:
        print(f"PR offline package: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
