#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Verify and install the stock TB324ZC firmware used by the sound card."""
import hashlib
import sys
import tarfile
from pathlib import Path


def main():
    archive, checksum, target = sys.argv[1:]
    manifest = Path(__file__).with_name("wuji-audio-firmware.manifest")
    expected = {}
    for line in manifest.read_text().splitlines():
        digest, length, name = line.split()
        expected[name] = (digest, int(length))

    verified = {}
    with open(archive, "rb") as bundle:
        if hashlib.file_digest(bundle, "sha256").hexdigest() != checksum:
            raise SystemExit("Wuji firmware archive SHA-256 mismatch")
        bundle.seek(0)
        with tarfile.open(fileobj=bundle, mode="r:") as tar:
            for member in tar:
                name = member.name
                if not member.isfile() or name not in expected or name in verified:
                    raise SystemExit(f"Unexpected Wuji firmware entry: {name}")
                digest, length = expected[name]
                if member.size != length:
                    raise SystemExit(f"Wuji firmware size mismatch: {name}")
                with tar.extractfile(member) as source:
                    data = source.read()
                if hashlib.sha256(data).hexdigest() != digest:
                    raise SystemExit(f"Wuji firmware SHA-256 mismatch: {name}")
                verified[name] = data

    if expected.keys() != verified.keys():
        raise SystemExit("Incomplete Wuji firmware archive")
    directory = Path(target)
    directory.mkdir(parents=True, exist_ok=True)
    for name, data in verified.items():
        (directory / name).write_bytes(data)


if __name__ == "__main__":
    main()
