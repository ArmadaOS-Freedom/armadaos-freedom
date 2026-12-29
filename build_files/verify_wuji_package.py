#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
# Copyright 2026 danyi and the armadaos-freedom contributors
"""Verify the signed universal media and Wuji's active ARMADA_BOOT seed offline."""

import argparse
import base64
import gzip
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import zipfile

HERE = Path(__file__).resolve().parent
SYSTEM = HERE.parent / 'system_files'
sys.path[:0] = [str(HERE), str(SYSTEM / 'usr/lib/armada')]

from edl_device_config import load_configuration
from universal_package import _artifact, _member_json
from updates import boot_disk_generation, boot_recipe, package_contract, package_media
from updates.boot_disk_binding import encode_binding

PROFILES = load_configuration(HERE / 'edl-devices.json')['profiles']
MODEL = 'TB324ZC'
KEY = SYSTEM / 'etc/pki/containers/armadaos-freedom.pub'
DYNAMIC = ('root', 'boot', 'ostree', 'armada.deployment')


def check_identity(package, source_commit, manifest_digest, version):
    expected = {'operations': ['install', 'offline-upgrade'], 'recoveryManifests': {},
                'sourceRevision': source_commit,
                'ociDigest': manifest_digest, 'version': version, 'releaseId': version}
    for field, value in expected.items():
        if package[field] != value:
            raise ValueError(f'unexpected descriptor {field}')
    if (set(package['supportedModels']) != PROFILES.keys()
            or set(package.get('armadaBootCapsules', {})) != PROFILES.keys()):
        raise ValueError('expected all configured models and boot capsules')
    for model in PROFILES:
        package_contract.require_operation(package, model, 'install',
                                           installer_version=package['minimumInstallerVersion'])
        try:
            package_contract.require_operation(package, model, 'offline-upgrade',
                                               updater_version=package['minimumUpdaterVersion'])
        except package_contract.PackageError:
            if model != MODEL:
                raise
        else:
            if model == MODEL:
                raise ValueError('Wuji must not allow offline-upgrade')


def read_recipe(zf, package):
    bundle = _member_json(zf, zf.NameToInfo, 'bundle.json')
    entries = {item['deviceModel']: item for item in bundle['packages']}
    if (bundle['schemaVersion'] != 2 or bundle['bundleId'] != 'armadaos-freedom'
            or bundle['version'] != package['version'] or bundle['offlineUpgrade'] is not True
            or bundle.get('recoveryManifests') or 'prOfflineCandidate' in bundle
            or len(entries) != len(bundle['packages']) or entries.keys() != PROFILES.keys()
            or bundle['armadaBootCapsules'] != package['armadaBootCapsules']
            or package['modelManifests'] != {m: e['directory'] + '/package.json' for m, e in entries.items()}):
        raise ValueError('bundle does not match the universal descriptor')
    entry = entries[MODEL]
    directory = entry['directory']
    manifest = package['modelManifests'][MODEL]
    doc = _member_json(zf, zf.NameToInfo, manifest)
    deployment = doc['deployment']
    recipe = doc['bootRecipe']
    if (doc['schemaVersion'] != 2 or deployment['kind'] != 'edl-raw-v1'
            or doc['deviceModel'] != MODEL or doc['testOnly'] is not False
            or doc['installTargets'] != ['internal'] or doc['version'] != package['version']
            or doc['sourceCommit'] != package['sourceRevision']
            or deployment['commit'] != package['ostreeCommit']
            or deployment['manifestDigest'] != package['ociDigest']
            or recipe['linuxBootSource'] != 'armada-boot-v1'):
        raise ValueError('model manifest does not match signed deployment')
    shared = {item['destination']: item['source'] for item in entry['sharedFiles']}
    files = {f['path']: f for f in package['files']}
    artifacts = {}
    for item in doc['artifacts']:
        record = _artifact(item, MODEL, shared, directory)
        role = record['role']
        if role in artifacts or record != files[record['path']]:
            raise ValueError(f'inconsistent {role} artifact')
        artifacts[role] = record
        if role in ('linux-boot', 'linux-root') and item['fsUuid'] != recipe[role[6:] + 'Uuid']:
            raise ValueError(f'inconsistent {role} UUID')
    if set(artifacts) != {'linux-boot', 'linux-root', 'kernel', 'initramfs', 'runtime',
                          'dtb-normal', 'dtb-diagnostic'}:
        raise ValueError('incomplete Wuji install artifacts')
    return artifacts, recipe, deployment


def boot_parameters(recipe, deployment):
    normal = recipe['normalBootArgs']
    profile = PROFILES[MODEL]
    tokens = normal.split()
    if (boot_recipe.model_boot_args(normal, profile) != normal or 'systemd.unit=multi-user.target' in tokens
            or any(t.partition('=')[0] == 'rd.break' for t in tokens)
            or recipe['diagnosticBootArgs'] != boot_recipe.diagnostic_boot_args(normal, profile)):
        raise ValueError('invalid Wuji normal/diagnostic boot arguments')
    dynamic = {}
    static = []
    for token in tokens:
        key, _, value = token.partition('=')
        if key not in DYNAMIC:
            static.append(token)
        elif not value or key in dynamic:
            raise ValueError(f'invalid or repeated {key} argument')
        else:
            dynamic[key] = value
    if (set(dynamic) != set(DYNAMIC) or dynamic['root'] != 'UUID=' + recipe['rootUuid']
            or dynamic['boot'] != 'UUID=' + recipe['bootUuid']
            or not dynamic['ostree'].endswith('/' + deployment['bootChecksum'] + '/0')
            or not dynamic['armada.deployment'].startswith('default/' + deployment['commit'] + '.')):
        raise ValueError('boot arguments do not match deployment')
    return ' '.join(static), encode_binding(dynamic['ostree'], dynamic['armada.deployment'])


def check_dtb(path, args, stage, commit=None):
    from wuji_dvt2 import verify_dtb

    verify_dtb(path)
    expected = {'bootargs': args, 'armada,boot-stage': stage, 'armada,root-medium': 'internal'}
    if commit is not None:
        expected['armada,release-commit'] = commit
    for prop, value in expected.items():
        actual = subprocess.check_output(['fdtget', '-t', 's', path, '/chosen', prop], text=True)
        if actual != value + '\n':
            raise ValueError(f'{path.name}: unexpected /chosen/{prop}')


def read_seed(image, seed):
    (seed / MODEL).mkdir(parents=True)

    def debugfs(command):
        return subprocess.check_output(['debugfs', '-R', command, image], cwd=seed,
                                       env={**os.environ, 'LC_ALL': 'C'}, text=True)

    # debugfs may exit 0 even on a failed lookup. Require the active link and
    # verify every dumped file below, rather than trusting its exit status.
    lines = debugfs('stat /armada/boot').splitlines()
    if 'Fast link dest: "seed"' not in map(str.strip, lines):
        raise ValueError('ARMADA_BOOT active link does not select seed')
    for name in ('kernel.img', 'initramfs.img', 'binding.bin', f'{MODEL}/board.dtb',
                 f'{MODEL}/manifest.bin', f'{MODEL}/manifest.sig'):
        debugfs(f'dump /armada/seed/{name} {name}')


def verify_boot(zf, package, work):
    artifacts, recipe, deployment = read_recipe(zf, package)
    static, binding = boot_parameters(recipe, deployment)
    for mode, stage in (('normal', 'os'), ('diagnostic', 'maintenance')):
        path = work / (mode + '.dtb')
        path.write_bytes(zf.read(artifacts['dtb-' + mode]['path']))
        check_dtb(path, recipe[mode + 'BootArgs'], stage)

    image = work / 'boot.ext4'
    with zf.open(artifacts['linux-boot']['path']) as raw, gzip.GzipFile(fileobj=raw) as stream:
        with image.open('wb') as output:
            shutil.copyfileobj(stream, output, 1024 * 1024)
    seed = work / 'seed'
    read_seed(image, seed)
    # Exact capsule equality lets the generation verifier authenticate both
    # copies with one signature check, including board ID and all three hashes.
    for name, encoded in package['armadaBootCapsules'][MODEL].items():
        if (seed / MODEL / name).read_bytes() != base64.b64decode(encoded, validate=True):
            raise ValueError(f'ARMADA_BOOT differs from boot capsule: {name}')
    boot_disk_generation.verify_generation(seed, MODEL, trusted_key=KEY)
    for role in ('kernel', 'initramfs'):
        record = artifacts[role]
        boot_disk_generation._check_file(seed / (role + '.img'), record['bytes'], record['sha256'])
    if (seed / 'binding.bin').read_bytes() != binding:
        raise ValueError('ARMADA_BOOT binding mismatch')
    check_dtb(seed / MODEL / 'board.dtb', static, 'os', package['ostreeCommit'])


def verify_universal_boot(archive, package, source_commit, manifest_digest, version):
    """Check boot media after either building or authenticating its descriptor."""
    check_identity(package, source_commit, manifest_digest, version)
    if not package['parts']:
        raise ValueError('missing universal package volumes')
    with tempfile.TemporaryDirectory(prefix='wuji-verify-') as tmp, zipfile.ZipFile(archive) as zf:
        verify_boot(zf, package, Path(tmp).resolve())
    print('Verified Wuji DVT2 boot trees and signed ARMADA_BOOT seed')


def verify_package(descriptor, archive, source_commit, manifest_digest, version):
    package = package_contract.load_package(descriptor.read_bytes(),
                                            Path(str(descriptor) + '.sig').read_bytes(),
                                            trusted_key=KEY)
    package_media.verify_parts(descriptor.parent, package)
    package_media.verify_archive(archive, package, verify_expanded=True)
    verify_universal_boot(archive, package, source_commit, manifest_digest, version)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--descriptor', required=True, type=Path)
    parser.add_argument('--archive', required=True, type=Path)
    parser.add_argument('--source-commit', required=True)
    parser.add_argument('--manifest-digest', required=True)
    parser.add_argument('--version', required=True)
    try:
        verify_package(**vars(parser.parse_args()))
    except (ValueError, KeyError, TypeError, OSError, EOFError, subprocess.CalledProcessError,
            zipfile.BadZipFile) as exc:
        parser.exit(1, f'Wuji verification failed: {exc}\n')
    print('Universal media and TB324ZC installation verified')


if __name__ == '__main__':
    main()
