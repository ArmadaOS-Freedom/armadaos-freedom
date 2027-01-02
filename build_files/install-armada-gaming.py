#!/usr/bin/env python3
"""Install pinned Store payloads in the image, using the Store's archive checks."""
import hashlib
import os
from pathlib import Path
import sys
import tempfile
import threading

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'decky/shared/armada-apps/py_modules'))
from armada_apps import installers


def install(archive, dest, app_id, tag, digest):
    with archive.open('rb') as stream:
        if hashlib.file_digest(stream, 'sha256').hexdigest() != digest:
            raise RuntimeError(f'SHA256 mismatch: {archive.name}')
    dest.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=dest) as tree:
        names = installers._extract_archive(archive, tree, archive.name, threading.Event(), lambda *_: None)
        if app_id == 'armada-proton':
            folder = installers._compat_tool_payload(tree, names, app_id, {'path': app_id, 'from': 'windows'},
                                                     'Armada Proton')
            files = Path(folder) / 'files'
            if not (files / 'share/default_pfx_arm64/system.reg').is_file():
                raise RuntimeError('Missing default ARM64 prefix for read-only Proton')
            for binary in ('wine', 'wineserver'):
                with (files / 'bin-arm64' / binary).open('rb') as stream:
                    header = stream.read(20)
                if header[:5] != b'\x7fELF\x02' or header[18:20] != b'\xb7\x00':
                    raise RuntimeError(f'Expected ARM64 {binary}')
            component = b'armada-proton'
        elif app_id == 'armada-turnip':
            folder = installers._turnip_payload(tree, {'path': app_id})
            component = b'turnip'
        else:
            raise ValueError(app_id)
        payload = Path(folder)
        with (payload / '.armada-version').open('x', encoding='ascii') as version:
            version.write(tag + '\n')
        os.setxattr(payload, 'user.component', component)
        payload.rename(dest / app_id)


if __name__ == '__main__':
    install(Path(sys.argv[1]), Path('/usr/share/armada/gaming'), *sys.argv[2:])
