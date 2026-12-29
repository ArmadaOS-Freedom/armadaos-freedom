#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
# Copyright 2026 danyi and the armadaos-freedom contributors
"""Check the Wuji input, the native image and the deployed universal root."""
import argparse
import hashlib
import os
from pathlib import Path
import subprocess
import sys
import tempfile

RPM = 'armada-denial-wuji-0.7.10-1.aarch64.rpm'
RPM_SHA = 'd8f277532bbf4063776d13fca28a769676ef598830d8f1fa4109515219f11ae8'
COMPOSITOR = '/usr/libexec/armada/deniald-wuji'
LAUNCHER = 'bin/armada-denial-wuji-session'
SESSION = 'armada-denial-mobile.desktop'
CONTROL = 'share/decky-plugins/armada-control/py_modules'
DIGESTS = {
    'libexec/armada/deniald-wuji': 'ee041ddd69e5115f80b81c291d64b8ac973e79f32f39455b05303c6305e9e212',
    'lib/denial/flutter/lib/libflutter_engine.so': '96fe27887cf6a00fc32262e4a53315f25ac5fe9063c3c01a8399310851ae9595',
    'lib/denial/flutter/lib/libapp.so': 'b224247daca19159ecce8843c22286992123ddb332a14c1e161eb2c261edb7a2',
    'bin/denial-session': '6377995ff92fd1d76a06f2ac52a4e60deab2dc4691c3acf559cd726b242418db',
}
PACKAGES = {'denial': '0.7.10-1.aarch64', 'denial-flutter-engine': '1:0.7.10-1.aarch64',
            'armada-denial-wuji': '0.7.10-1.aarch64'}


def require(path, digest=None):
    if path.is_symlink() or not path.is_file() or not path.stat().st_size:
        raise ValueError(f'missing or invalid Denial file: {path}')
    if digest:
        checksum = hashlib.sha256()
        with path.open('rb') as stream:
            for chunk in iter(lambda: stream.read(1024 * 1024), b''):
                checksum.update(chunk)
        if checksum.hexdigest() != digest:
            raise ValueError(f'Denial SHA-256 mismatch: {path}')


def verify_input(directory):
    require(directory / RPM, RPM_SHA)


def verify_control(path):
    sys.path.insert(0, str(path))
    from armada_control.system import desktop_modes
    for advertised in (['desktop', 'mobile'], ['desktop', 'mobile', 'denial']):
        if [item['data'] for item in desktop_modes({'modes': advertised})] != advertised:
            raise ValueError('Freedom Control must honor the advertised desktop options')


def launcher_text(original):
    # 0.7.10 execs $DENIALD, not $DENIAL_COMPOSITOR_BINARY. Keep the sibling
    # layout ($launcher_bin, denialctl and Flutter) without modifying the RPM.
    assignment = 'readonly DENIALD="$launcher_bin/deniald"'
    if original.count(assignment) != 1 or '"$DENIALD" "${denial_args[@]}"' not in original:
        raise ValueError('unexpected Denial launcher; check the compositor invocation')
    return original.replace(assignment, f'readonly DENIALD="{COMPOSITOR}"')


def install_launcher(usr):
    original = usr / 'bin/denial-session'
    require(original, DIGESTS['bin/denial-session'])
    dest = usr / LAUNCHER
    with dest.open('x') as output:
        output.write(launcher_text(original.read_text()))
    dest.chmod(0o755)


def verify_deployment(root):
    # The EDL builder can be x86_64. Never run a program from the deployment.
    usr = root / 'usr'
    for relative, digest in DIGESTS.items():
        require(usr / relative, digest)
    for relative in (LAUNCHER, 'libexec/armada/deniald-wuji', 'libexec/armada/armada-denial-session',
                     'libexec/armada/armada-denial-ime', 'bin/denialctl', 'bin/fcitx5'):
        path = usr / relative
        require(path)
        if not path.stat().st_mode & 0o111:
            raise ValueError(f'non-executable Denial component: {path}')
    if (usr / LAUNCHER).read_text() != launcher_text((usr / 'bin/denial-session').read_text()):
        raise ValueError('Wuji launcher does not use the verified compositor')
    for relative in ('lib64/fcitx5/libpinyin.so', 'lib/systemd/user/denial-session.target',
                     'lib/systemd/user/armada-denial-ime.service', 'lib/systemd/user/armada-denial-environment.service',
                     'lib/systemd/system/armada-denial-desktop.service', 'share/armada/denial/outputs.conf',
                     'share/armada/denial/xdg/denial/settings.json',
                     'share/applications/armada-denial-return-to-gamemode.desktop',
                     f'share/armada/denial/wayland-sessions/{SESSION}',
                     f'{CONTROL}/armada_control/system.py', f'{CONTROL}/armada_control/config.py',
                     'share/wayland-sessions/armada-plasma.desktop', 'share/wayland-sessions/armada-plasma-mobile.desktop',
                     'share/wayland-sessions/gamescope-session-steam.desktop'):
        require(usr / relative)
    for directory in (usr / 'share/wayland-sessions', usr / 'local/share/wayland-sessions'):
        if any(os.path.lexists(directory / item) for item in ('denial.desktop', SESSION)):
            raise ValueError(f'ungated Denial desktop entry in {directory}')
    if not (usr / 'local/share/wayland-sessions').is_dir():
        raise ValueError('missing mount point for the Wuji desktop')
    entry = (usr / 'share/armada/denial/wayland-sessions' / SESSION).read_text().splitlines()
    if 'Exec=/usr/libexec/armada/armada-denial-session' not in entry or f'TryExec=/usr/{LAUNCHER}' not in entry:
        raise ValueError('incorrect Wuji desktop entry')
    for wanted, unit in (('system/sddm.service', 'armada-denial-desktop'),
                         ('user/denial-session.target', 'armada-denial-ime'),
                         ('user/denial-session.target', 'armada-denial-environment')):
        link = Path(f'systemd/{wanted}.wants/{unit}.service')
        # bootc moves image /etc into /usr/etc when composing the deployment.
        if not any((base / link).is_symlink() for base in (root / 'etc', usr / 'etc', usr / 'lib')):
            raise ValueError(f'disabled Denial unit: {unit}')
    result = subprocess.run(['rpm', '--root', str(root), '--dbpath', '/usr/lib/sysimage/rpm',
                             '-q', '--qf', '%{NAME} %{EVR}.%{ARCH}\\n', *PACKAGES],
                            check=True, text=True, stdout=subprocess.PIPE, timeout=180)
    if set(result.stdout.splitlines()) != {f'{name} {version}' for name, version in PACKAGES.items()}:
        raise ValueError(f'unexpected Denial RPM set: {result.stdout.strip()}')


def verify_runtime():
    verify_deployment(Path('/'))
    verify_control(Path('/usr') / CONTROL)
    for binary in (COMPOSITOR, '/usr/lib/denial/flutter/lib/libflutter_engine.so', '/usr/lib64/fcitx5/libpinyin.so'):
        deps = subprocess.check_output(['ldd', binary], text=True, timeout=90)
        if 'not found' in deps:
            raise ValueError(f'missing dependencies for {binary}: {deps}')
    subprocess.run([COMPOSITOR, '--version'], check=True, timeout=30)
    # Use the launcher's own headless check. It resolves paths and validates
    # assets but does not open DRM or start a graphical session on the runner.
    with tempfile.TemporaryDirectory() as work:
        env = dict(HOME=work, XDG_RUNTIME_DIR=work, PATH='/usr/bin:/usr/sbin',
                   DENIAL_DRM_DEVICE='/dev/null', DENIAL_SHELL_PROFILE='mobile',
                   DENIAL_SYSTEM_OUTPUT_CONFIG='/usr/share/armada/denial/outputs.conf')
        output = subprocess.check_output(['/usr/' + LAUNCHER, '--check'], env=env, text=True, timeout=60)
        if not any(line.split() == ['ok', 'compositor', COMPOSITOR] for line in output.splitlines()):
            raise ValueError(f'unexpected Denial compositor: {output}')
    print('Verified Denial Mobile, Flutter, Freedom Control and the Wuji compositor')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument('--input', type=Path)
    group.add_argument('--control', type=Path)
    group.add_argument('--install-launcher', action='store_true')
    group.add_argument('--runtime', action='store_true')
    args = parser.parse_args()
    if args.input:
        verify_input(args.input)
    elif args.control:
        verify_control(args.control)
    elif args.install_launcher:
        install_launcher(Path('/usr'))
    else:
        verify_runtime()
