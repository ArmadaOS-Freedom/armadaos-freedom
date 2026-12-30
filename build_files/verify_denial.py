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

RPM = 'armada-denial-wuji-0.7.14-2.aarch64.rpm'
RPM_SHA = '0ddb7d0e52d38f6bedea3551770693a62ca854e8e0c941089cfe15b41e4b8fe7'
# denial-protect-session checks the compositor's process name.
COMPOSITOR_REL = 'libexec/armada/deniald'
COMPOSITOR = '/usr/' + COMPOSITOR_REL
LAUNCHER = 'bin/armada-denial-wuji-session'
OUTPUT_CONFIG = '/usr/share/armada/denial/outputs.conf'
SESSION = 'armada-denial-mobile.desktop'
CONTROL = 'share/decky-plugins/armada-control/py_modules'
DIGESTS = {
    COMPOSITOR_REL: '46247e4e47f81afac20fcf285f1010aaa7f4a8fa8a3ac15bb2ec84f28dc558fb',
    'lib/denial/flutter/lib/libflutter_engine.so': '6dff996a8a78365c8e77270e555d80f7720e9e808d69a46f9177f72a43f6fe2e',
    'lib/denial/flutter/lib/libapp.so': '0bac054a88034e6ea9869b21f567318d0e79c5df5c67a84553f4888275826437',
    'bin/denial-session': '6377995ff92fd1d76a06f2ac52a4e60deab2dc4691c3acf559cd726b242418db',
}
PACKAGES = {'denial': '0.7.14-1.aarch64', 'denial-flutter-engine': '1:0.7.14-1.aarch64',
            'armada-denial-wuji': '0.7.14-2.aarch64'}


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
    # 0.7.14 execs $DENIALD, not $DENIAL_COMPOSITOR_BINARY. Keep the sibling
    # layout ($launcher_bin, denialctl and Flutter) without modifying the RPM.
    assignment = 'readonly DENIALD="$launcher_bin/deniald"'
    if original.count(assignment) != 1 or '"$DENIALD" "${denial_args[@]}"' not in original:
        raise ValueError('unexpected Denial launcher; check the compositor invocation')
    # Upstream replaces the whole display state when the system profile changes.
    # Keep customized state while letting it advance the default-profile snapshot.
    copy = 'install -m 600 -- "$source" "$state_temp"'
    if original.count(copy) != 1:
        raise ValueError('unexpected Denial display state initialization')
    seed = f'''if [[ "$source" == "{OUTPUT_CONFIG}" && -f "$target" && -s "$target" &&
            -f "$snapshot" && -s "$snapshot" ]] && ! cmp -s -- "$target" "$snapshot"; then
        install -m 600 -- "$target" "$state_temp"
      else
        {copy}
      fi'''
    # Only Denial's explicit in-session restart reaches this point. The login
    # flags no longer describe the lock state after a user locks or unlocks.
    restart = '[[ "$denial_status" == "$DENIAL_RESTART_STATUS" ]] || break'
    if original.count(restart) != 1:
        raise ValueError('unexpected Denial restart loop')
    recheck = restart + '''
  if [[ "${1:-}" == --start-locked ]]; then shift; fi
  if ! "$package_prefix/libexec/armada/armada-denial-session" --check-restart; then
    set -- --start-locked "$@"
  fi'''
    launcher = original.replace(assignment, f'readonly DENIALD="{COMPOSITOR}"')
    return launcher.replace(copy, seed).replace(restart, recheck)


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
    for relative in (LAUNCHER, COMPOSITOR_REL, 'libexec/armada/armada-denial-session',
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
                   DENIAL_SYSTEM_OUTPUT_CONFIG=OUTPUT_CONFIG)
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
        print(RPM)
    elif args.control:
        verify_control(args.control)
    elif args.install_launcher:
        install_launcher(Path('/usr'))
    else:
        verify_runtime()
