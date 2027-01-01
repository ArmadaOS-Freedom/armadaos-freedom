#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
# Copyright 2026 danyi and the armadaos-freedom contributors
"""TB324ZC DVT2 checks on the deployed files and the actual boot DTBs."""
import argparse
import hashlib
import json
import shutil
import subprocess
import tarfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
BUNDLE = HERE.parent / 'devices/lenovo-tb324zc/firmware'
DTB = 'qcom/kaanapali-lenovo-wuji-storage-dvt2.dtb'
FIRMWARE = 'qcom/kaanapali/Lenovo/wuji'
AUDIO = 'qcom/kaanapali/lenovo/wuji'
DISPLAY = '/soc@0/display-subsystem@9800000'
PANEL = DISPLAY + '/dsi@9ac0000/panel@0'
TOUCH = '/soc@0/geniqup@1ac0000/spi@1a80000/touchscreen@0'
AMP = '/soc@0/geniqup@ac0000/i2c@a90000/amplifier@'
NODES = {
    '/soc@0/gpu@3d00000': 'qcom,adreno',
    '/soc@0/gmu@3d6c000': 'qcom,adreno-gmu',
    '/soc@0/iommu@3da0000': 'qcom,adreno-smmu',
    DISPLAY: 'qcom,kaanapali-mdss',
    DISPLAY + '/display-controller@9801000': 'qcom,kaanapali-dpu',
    DISPLAY + '/dsi@9ac0000': 'qcom,kaanapali-dsi-ctrl',
    DISPLAY + '/phy@9ac1000': 'qcom,kaanapali-dsi-phy-3nm',
    PANEL: 'lenovo,wuji-rm693a0-dvt2',
    TOUCH: 'lenovo,tb324zc-gt9976n',
    '/sound': 'qcom,kaanapali-sndcard',
    AMP + '34': 'awinic,aw88480', AMP + '37': 'awinic,aw88480',
    '/soc@0/remoteproc@d00000': 'qcom,kaanapali-soccp-pas',
    '/soc@0/remoteproc@6800000': 'qcom,kaanapali-adsp-pas',
    '/soc@0/remoteproc@4080000': 'qcom,kaanapali-mpss-pas',
    '/soc@0/ipa@3f40000': 'qcom,kaanapali-ipa',
    '/soc@0/pcie@1c00000/pcie@0/wifi@0': 'pci17cb,110e',
}


def verify_dtb(path):
    def get(node, prop, kind='s', default=None):
        fallback = [] if default is None else ['-d', default]
        return subprocess.check_output(
            ['fdtget', '-t', kind, *fallback, str(path), node, prop], text=True
        ).strip()

    if get('/', 'compatible').split() != ['lenovo,wuji', 'qcom,kaanapali']:
        raise ValueError('not a Wuji device tree')
    for token in get('/chosen', 'bootargs', default='').split():
        if token.startswith('systemd.unit=') and token != 'systemd.unit=graphical.target':
            raise ValueError(f'non-graphical Wuji boot: {token}')
    enabled = set()
    for node, compatible in NODES.items():
        if compatible not in get(node, 'compatible').split():
            raise ValueError(f'expected {compatible} at {node}')
        # A present leaf under a disabled SPI, I2C or PCIe bus cannot probe.
        while node and node not in enabled:
            if get(node, 'status', default='okay') not in ('ok', 'okay'):
                raise ValueError(f'disabled Wuji node: {node}')
            enabled.add(node)
            node = node.rpartition('/')[0]
    if get(PANEL, 'rotation', 'u') != '270':
        raise ValueError('expected landscape DVT2 panel orientation')
    if get(TOUCH, 'panel', 'x') != get(PANEL, 'phandle', 'x'):
        raise ValueError('native touch is not bound to the DVT2 panel')
    for node, files in {
        '/soc@0/gpu@3d00000/zap-shader': [f'{FIRMWARE}/gen80200_zap.mbn'],
        AMP + '34': [f'{AUDIO}/aw882xx_acf.bin'],
        AMP + '37': [f'{AUDIO}/aw882xx_acf.bin'],
        '/soc@0/remoteproc@4080000': [f'{FIRMWARE}/modem.mdt', f'{FIRMWARE}/modem_dtb.mdt'],
        '/soc@0/ipa@3f40000': [f'{FIRMWARE}/ipa_fws.mdt'],
        '/soc@0/remoteproc@6800000': [f'{AUDIO}/adsp.mdt', f'{AUDIO}/adsp_dtb.mdt'],
        '/soc@0/remoteproc@d00000': [f'{AUDIO}/soccp.mbn', f'{AUDIO}/soccp_dtb.mbn'],
    }.items():
        if get(node, 'firmware-name').split() != files:
            raise ValueError(f'wrong Wuji firmware path at {node}')


def check_digest(path, digest):
    with path.open('rb') as stream:
        if hashlib.file_digest(stream, 'sha256').hexdigest() != digest:
            raise ValueError(f'Wuji SHA-256 mismatch: {path}')


def checksums(path):
    files = {}
    for line in path.read_text().splitlines():
        digest, *size, name = line.split()
        if name in files or Path(name).is_absolute() or '..' in Path(name).parts:
            raise ValueError(f'invalid Wuji firmware path: {name}')
        files[name] = (digest, int(size[0]) if size else None)
    return files


def firmware_sets():
    return [('audio.tar.xz', AUDIO, checksums(HERE / 'wuji-audio-firmware.manifest')),
            ('modem.tar.xz', FIRMWARE, checksums(BUNDLE / 'modem.sha256'))]


def install_firmware(fw):
    # The two vendor paths differ by case. Never extract paths supplied by tar
    # without first matching them to the reviewed, per-file manifest.
    inputs = checksums(BUNDLE / 'SHA256SUMS')
    if inputs.keys() != {'audio.tar.xz', 'modem.tar.xz', 'gen80200_zap.mbn'}:
        raise ValueError('incomplete Wuji firmware checksums')
    for name, (digest, _) in inputs.items():
        check_digest(BUNDLE / name, digest)
    for archive, prefix, expected in firmware_sets():
        with tarfile.open(BUNDLE / archive, 'r:xz') as tar:
            for member in tar:
                if not member.isfile() or member.name not in expected:
                    raise ValueError(f'unexpected Wuji firmware: {member.name}')
                digest, size = expected.pop(member.name)
                if size is not None and size != member.size:
                    raise ValueError(f'wrong Wuji firmware size: {member.name}')
                target = fw / prefix / member.name
                target.parent.mkdir(parents=True, exist_ok=True)
                with tar.extractfile(member) as source, target.open('xb') as out:
                    shutil.copyfileobj(source, out)
                check_digest(target, digest)
        if expected:
            raise ValueError(f'incomplete {archive}: {sorted(expected)}')
    shutil.copyfile(BUNDLE / 'gen80200_zap.mbn', fw / FIRMWARE / 'gen80200_zap.mbn')


def verify_firmware(fw):
    zap = 'gen80200_zap.mbn'
    check_digest(fw / FIRMWARE / zap, checksums(BUNDLE / 'SHA256SUMS')[zap][0])
    for _, prefix, expected in firmware_sets():
        for name, (digest, _) in expected.items():
            check_digest(fw / prefix / name, digest)
    for name in ('amss.bin', 'board-2.bin', 'm3.bin', 'aux_ucode.bin', 'regdb.bin'):
        if not (fw / 'ath12k/WCN7860/hw2.0' / name).stat().st_size:
            raise ValueError(f'empty WCN7860 firmware: {name}')
    topology = fw / 'qcom/kaanapali/LENOVO-TB324ZC-tplg.bin'
    if not topology.stat().st_size or topology.read_bytes() != topology.with_name('LENOVO-TB323FU-tplg.bin').read_bytes():
        raise ValueError('incorrect Wuji speaker topology')


def verify_modules(modules):
    if 'Overlays: wuji-dvt2 wuji-dvt2-cellular' not in (modules / '.armada-source').read_text().splitlines():
        raise ValueError('both Wuji overlays are required')
    if 'kernel/drivers/gpu/drm/msm/msm.ko' not in (modules / 'modules.builtin').read_text().splitlines():
        raise ValueError('missing built-in MSM graphics driver')
    aliases = set((modules / 'modules.alias').read_text().splitlines())
    for alias, driver in {
        'of:N*T*Clenovo,wuji-rm693a0-dvt2': 'panel_lenovo_wuji',
        'of:N*T*Clenovo,tb324zc-gt9976n': 'wuji_gt9976n',
        'of:N*T*Cawinic,aw88480': 'snd_soc_aw88480',
        'of:N*T*Cqcom,kaanapali-ipa': 'ipa',
        'of:N*T*Cqcom,sm8750-mpss-pas': 'qcom_q6v5_pas',
        'pci:v000017CBd0000110Esv*sd*bc*sc*i*': 'ath12k_wifi7',
    }.items():
        if f'alias {alias} {driver}' not in aliases:
            raise ValueError(f'missing Wuji module alias for {driver}')
    files = {p.name.split('.ko')[0].replace('-', '_') for p in modules.rglob('*.ko*')
             if p.name.endswith(('.ko', '.ko.xz', '.ko.zst')) and p.is_file() and p.stat().st_size}
    missing = {'panel_lenovo_wuji', 'wuji_gt9976n', 'snd_soc_aw88480', 'ipa',
               'qcom_q6v5_pas', 'ath12k', 'ath12k_wifi7'} - files
    if missing:
        raise ValueError(f'missing Wuji modules: {sorted(missing)}')


def verify_services(root):
    # OSTree keeps vendor defaults in usr/etc and materializes etc at deploy time.
    system = root / 'etc/systemd/system'
    if not system.is_dir():
        system = root / 'usr/etc/systemd/system'
    for link, unit in {
        'default.target': 'graphical.target',
        'display-manager.service': 'sddm.service',
        'graphical.target.wants/wuji-audio.service': 'wuji-audio.service',
        'NetworkManager.service.wants/armada-wuji-network.service': 'armada-wuji-network.service',
        'multi-user.target.wants/armada-wuji-cellular.service': 'armada-wuji-cellular.service',
        'multi-user.target.wants/ModemManager.service': 'ModemManager.service',
    }.items():
        if (system / link).readlink().name != unit or not (root / 'usr/lib/systemd/system' / unit).is_file():
            raise ValueError(f'wrong Wuji service link: {link}')
    for unit in ('rmtfs', 'rmtfs-dir', 'tqftpserv', 'tqftpserv-populate-readwrite'):
        if (system / f'{unit}.service').readlink() != Path('/dev/null'):
            raise ValueError(f'unmasked stock modem service: {unit}')


def verify_deployment(root):
    usr = root / 'usr'
    config = json.loads((usr / 'share/armada/update-boot/edl-devices.json').read_bytes())
    profile = config['profiles']['TB324ZC']
    if profile['dtb'] != DTB or any(arg.startswith('systemd.unit=') for arg in profile['extraArgs']):
        raise ValueError('expected the graphical DVT2 profile')
    modules, = (usr / 'lib/modules').iterdir()
    verify_dtb(modules / 'dtb' / DTB)
    verify_modules(modules)
    verify_firmware(usr / 'lib/firmware')
    verify_services(root)
    for name in ('bin/steam', 'bin/gamescope', 'share/decky-plugins/armada-mobile/dist/index.js',
                 'lib64/ModemManager/libmm-plugin-qcom-soc.so',
                 'lib/systemd/system/armada-wuji-rmtfs.service',
                 'lib/systemd/system/armada-wuji-tqftp.service',
                 'lib/modprobe.d/60-armada-wuji-ipa.conf',
                 'libexec/armada/wuji-cellular', 'libexec/armada/wuji-audio.py',
                 'bin/rmtfs', 'bin/tqftpserv', 'bin/qrtr-lookup', 'bin/qmicli'):
        if not (usr / name).stat().st_size:
            raise ValueError(f'empty Wuji runtime: {name}')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=['install-firmware', 'verify-deployment'])
    parser.add_argument('path', type=Path)
    args = parser.parse_args()
    if args.action == 'install-firmware':
        install_firmware(args.path)
    else:
        verify_deployment(args.path)
