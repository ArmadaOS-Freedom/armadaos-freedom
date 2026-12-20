#!/usr/bin/env python3
"""Restore the current PR attempt's split OCI archive before keyless packaging."""

import argparse
import hashlib
from pathlib import Path
import re
import sys

from universal_package import _read_metadata


def restore(directory, name, output):
    if not re.fullmatch(r"armada-container-pr-[1-9][0-9]*-attempt[1-9][0-9]*\.tar", name):
        raise ValueError("invalid PR container archive name")
    with (directory / (name + ".parts.json")).open("rb") as stream:
        manifest = _read_metadata(stream, name + ".parts.json")
    archive, parts = manifest["archive"], manifest["parts"]
    if (manifest.get("format") != "raw-split" or archive.get("fileName") != name
            or not isinstance(parts, list) or not 1 <= len(parts) <= 4):
        raise ValueError("unexpected PR container split manifest")

    whole = hashlib.sha256()
    written = 0
    with output.open("xb") as destination:
        for index, part in enumerate(parts, 1):
            entry = f"{name}.{index:03d}"
            size = part["bytes"]
            if (part.get("fileName") != entry or type(size) is not int
                    or not 0 < size <= 1900 * 1024**2):
                raise ValueError("invalid PR container part")
            digest = hashlib.sha256()
            count = 0
            with (directory / entry).open("rb") as stream:
                while block := stream.read(min(1024**2, size + 1 - count)):
                    count += len(block)
                    if count > size:
                        raise ValueError(f"part exceeds recorded size: {entry}")
                    digest.update(block)
                    whole.update(block)
                    destination.write(block)
            if count != size or digest.hexdigest() != part.get("sha256"):
                raise ValueError(f"part size or digest mismatch: {entry}")
            written += count
    if written != archive.get("bytes") or whole.hexdigest() != archive.get("sha256"):
        raise ValueError("restored container archive differs from the split manifest")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--directory", type=Path, required=True)
    parser.add_argument("--name", required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    try:
        restore(args.directory, args.name, args.output)
    except (KeyError, ValueError, OSError) as error:
        print(error, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
