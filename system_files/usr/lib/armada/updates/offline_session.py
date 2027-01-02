# SPDX-License-Identifier: GPL-3.0-only
"""Private, authenticated offline-update payload and recovery-export storage."""

from __future__ import annotations

import errno
import fcntl
import hashlib
import heapq
import os
from pathlib import Path
import re
import stat
import time
import uuid
from contextlib import contextmanager

import armada_os
from . import (
    UPDATER_VERSION,
    _io,
    boot_context,
    boot_disk_switch,
    models,
    offline_execute,
    offline_payload,
    offline_prepare,
    package_contract,
    physical_slots,
    recovery_device,
    signature,
    system_transaction,
    trial_record,
)

_DEFAULT_BASE = Path('/var/lib/armada-updates/offline')
_UPDATER_VERSION = UPDATER_VERSION
_DOCUMENT_MAX = 2 * 1024 * 1024
_SIGNATURE_MAX = 16 * 1024
_JSON_MAX = 2 * 1024 * 1024
_CHUNK_MAX = 1024 * 1024
_SESSION_ID = re.compile(r'[0-9a-f]{32}\Z', re.ASCII)
_MODELS = models.OFFLINE_UPGRADE_MODELS
_EXPORT_STATES = frozenset({
    'awaiting_recovery_export', 'executing', 'awaiting_reboot', 'failed',
    'recovery_required',
})
# info() treats exactly this inspector as "not injected" and reads the device.
_DEFAULT_INSPECT = physical_slots.inspect_physical_slots
# Only an upload that has been quiet for this long is treated as abandoned.
# The newest receipt or payload timestamp is the activity evidence, so a slow
# but still progressing upload is never reclaimed.
_RECLAIM_AGE = 24 * 60 * 60
# Bound the work and the candidates examined by one begin() call.  The scans
# rotate through a persisted basename cursor so repeated independent helper
# invocations reach every session instead of starving beyond the first window.
_RECLAIM_SCAN_LIMIT = 16
_RECLAIM_CURSOR = 'reclaim-cursor.json'
_RECLAIM_CURSOR_MAX = 4096
_RECLAIMABLE_STATES = frozenset({'uploading', 'up_to_date'})
_BTRFS_IOCTL_FS_INFO = 0x8400941F
_BTRFS_FS_INFO_SIZE = 1024
_BTRFS_FSID_OFFSET = 16
_BTRFS_FSID_SIZE = 16


class OfflineSessionError(RuntimeError):
    """An offline session cannot safely perform the requested operation."""


def _fsync_dir(path):
    _io.fsync_dir(path, nofollow=True)


def _write_new(path, data):
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC
    fd = os.open(path, flags, 0o600)
    try:
        try:
            _io.write_all(fd, data)
        except _io.ShortWriteError:
            raise OSError('short private-file write') from None
        os.fsync(fd)
    finally:
        os.close(fd)


def _check_dir(path):
    path = Path(path)
    if not path.is_absolute() or path.is_symlink():
        raise OfflineSessionError('private directory must be absolute and non-symlink')
    try:
        resolved = path.resolve(strict=True)
        st = path.stat()
    except OSError as exc:
        raise OfflineSessionError('private directory cannot be inspected: %s' % exc) from exc
    if resolved != path or not stat.S_ISDIR(st.st_mode):
        raise OfflineSessionError('private directory is not canonical')
    if st.st_uid != 0 or st.st_mode & 0o022:
        raise OfflineSessionError('private directory has unsafe ownership or permissions')
    return path


def _regular(fd, label):
    st = os.fstat(fd)
    if not stat.S_ISREG(st.st_mode) or st.st_uid != 0 or st.st_mode & 0o022:
        raise OfflineSessionError('%s is not a safe root-owned regular file' % label)
    return st


def _available(path):
    statvfs = os.statvfs(path)
    return statvfs.f_bavail * statvfs.f_frsize


def read_device_identity():
    """Read the running system's identity for read-only queries.

    ``inspect_physical_slots`` is the mutation precheck: it opens and
    cross-checks every LUN and boot extent.  A read-only query does not need
    that full precheck, so it uses the same verified evidence the boot precheck
    trusts without duplicating it: the booted deployment record, the firmware
    witness and cmdline binding, and the located internal recovery partition.
    Nothing is cached from a previous session and no slot is inferred from the
    controller's selection.
    """
    snapshot = armada_os.snapshot()
    if not isinstance(snapshot, dict):
        raise OfflineSessionError('device snapshot is not an object')
    booted = snapshot.get('booted')
    if not isinstance(booted, dict):
        raise OfflineSessionError('device snapshot has no booted deployment')
    try:
        context = boot_context.read_boot_context(booted)
    except Exception as exc:
        raise OfflineSessionError('cannot verify the booted slot: %s' % exc) from exc
    if not isinstance(context, dict):
        raise OfflineSessionError('boot context is not an object')
    stateroot = booted.get('stateroot')
    checksum = booted.get('checksum')
    serial = booted.get('serial')
    if (not isinstance(stateroot, str) or not isinstance(checksum, str) or
            type(serial) is not int):
        raise OfflineSessionError('booted deployment record is incomplete')
    deployment = '%s/%s.%d' % (stateroot, checksum, serial)
    if context.get('deployment') != deployment:
        raise OfflineSessionError(
            'boot context does not describe the booted deployment')
    boot_source = context.get('bootSource', _LEGACY_BOOT_SOURCE)
    if boot_source == 'armada_boot':
        if 'actualSlot' not in context or 'inactiveSlot' not in context:
            raise OfflineSessionError('boot context reports invalid slots')
        actual = context['actualSlot']
        inactive = context['inactiveSlot']
        if actual is not None or inactive is not None:
            raise OfflineSessionError('boot context reports invalid slots')
        native = True
    elif boot_source == _LEGACY_BOOT_SOURCE:
        actual = context.get('actualSlot')
        inactive = context.get('inactiveSlot')
        if actual not in ('a', 'b') or inactive != ('b' if actual == 'a' else 'a'):
            raise OfflineSessionError('boot context reports invalid slots')
        native = False
    else:
        raise OfflineSessionError('boot context reports unknown boot source')
    try:
        _dev, part_uuid, board, _rdev = recovery_device.locate_recovery_partition(
            require_edl=False)
    except Exception as exc:
        raise OfflineSessionError(
            'cannot verify the recovery partition: %s' % exc) from exc
    # The board-id table belongs to the slot precheck; do not duplicate it.
    model = physical_slots._MODEL.get(board) if type(board) is int else None
    if model not in _MODELS:
        raise OfflineSessionError('physical offline upgrades support only ' + '/'.join(sorted(_MODELS)))
    if not isinstance(part_uuid, str) or not part_uuid:
        raise OfflineSessionError('recovery partition has no verified PARTUUID')
    result = {
        'model': model,
        'actualSlot': actual,
        'inactiveSlot': inactive,
        'deployment': deployment,
        'recoveryPartUuid': part_uuid,
    }
    if native:
        result['bootSource'] = 'armada_boot'
    return result


_LEGACY_BOOT_SOURCE = None  # module-level sentinel for legacy decoder


class OfflineSessionStore:
    """Transport-independent storage; authorization belongs to the stdio helper."""

    def __init__(self, base=_DEFAULT_BASE, trusted_key=signature.DEFAULT_TRUSTED_KEY,
                 inspect=physical_slots.inspect_physical_slots, info_reader=None):
        if os.geteuid() != 0:
            raise PermissionError('offline session storage requires euid 0')
        self.base = Path(base)
        if not self.base.is_absolute() or self.base.is_symlink():
            raise ValueError('offline session base must be an absolute non-symlink path')
        self.trusted_key = Path(trusted_key)
        self._inspect = inspect
        self._info_reader = info_reader
        self.updater_version = _UPDATER_VERSION

    def _physical_info(self):
        physical = self._inspect()
        if not isinstance(physical, dict) or physical.get('model') not in _MODELS:
            raise OfflineSessionError('physical offline upgrades support only ' + '/'.join(sorted(_MODELS)))
        return physical

    def _require_identity(self, physical):
        if not isinstance(physical, dict) or physical.get('model') not in _MODELS:
            raise OfflineSessionError('physical offline upgrades support only ' + '/'.join(sorted(_MODELS)))
        for field in ('model', 'deployment', 'recoveryPartUuid'):
            value = physical.get(field)
            if not isinstance(value, str) or not value:
                raise OfflineSessionError('device identity has no verified %s' % field)
        boot_source = physical.get('bootSource', _LEGACY_BOOT_SOURCE)
        if boot_source == 'armada_boot':
            for field in ('actualSlot', 'inactiveSlot'):
                if field not in physical:
                    raise OfflineSessionError('device identity has no verified %s' % field)
                if physical[field] is not None:
                    raise OfflineSessionError('device identity reports invalid slots')
        elif boot_source == _LEGACY_BOOT_SOURCE:
            for field in ('actualSlot', 'inactiveSlot'):
                value = physical.get(field)
                if not isinstance(value, str) or not value:
                    raise OfflineSessionError('device identity has no verified %s' % field)
            actual = physical['actualSlot']
            if actual not in ('a', 'b') or physical['inactiveSlot'] != (
                    'b' if actual == 'a' else 'a'):
                raise OfflineSessionError('device identity reports invalid slots')
        else:
            raise OfflineSessionError('device identity reports unknown boot source')
        return physical

    @staticmethod
    def _require_upgrade_path(physical):
        """An ARMADA_BOOT-only model (TB710FU) takes an offline upgrade only from a disk boot source.

        Read-only info stays available so a client can explain the refusal; the mutating entry
        points (preflight, begin) stop here before any session or job exists."""
        if not models.upgrade_path_allowed(
                physical.get('model'), physical.get('bootSource', _LEGACY_BOOT_SOURCE)):
            raise OfflineSessionError(
                'this model updates only through ARMADA_BOOT; reinstall it with the installer first')

    def _info_physical(self):
        """Identity for read-only info; mutation paths keep the full precheck."""
        if self._info_reader is not None:
            return self._require_identity(self._info_reader())
        if self._inspect is _DEFAULT_INSPECT:
            return self._require_identity(read_device_identity())
        # A caller that supplied its own inspector is describing the device for
        # this store, so info keeps reading that fixture instead of the host.
        return self._require_identity(self._inspect())

    def _channel_info(self):
        return system_transaction._snapshot_channel(armada_os.snapshot())

    def _new_session_id(self):
        return uuid.uuid4().hex

    def info(self):
        physical = self._info_physical()
        result = {
            'schemaVersion': 1,
            'updaterVersion': self.updater_version,
            'bootPolicy': trial_record.BOOT_POLICY,
            'capabilities': ['preflight-session-v1'],
            'model': physical['model'],
            'actualSlot': physical['actualSlot'],
            'inactiveSlot': physical['inactiveSlot'],
            'deployment': physical['deployment'],
            'recoveryPartUuid': physical['recoveryPartUuid'],
            'channel': self._channel_info(),
        }
        if physical.get('bootSource') == 'armada_boot':
            result['bootSource'] = 'armada_boot'
        return result

    @staticmethod
    def _require_boot_materials(physical, package):
        disk = physical.get('bootSource') == 'armada_boot'
        has_capsule = physical['model'] in package.get('armadaBootCapsules', {})
        if disk and not has_capsule:
            raise OfflineSessionError('signed package lacks ARMADA_BOOT materials for model')
        if has_capsule and not disk:
            raise OfflineSessionError('this package requires an existing ARMADA_BOOT installation')

    def preflight(self, document, signature_b64, *, session_id=None,
                  sysroot_path=Path('/sysroot')):
        if type(document) is not bytes or not 0 < len(document) <= _DOCUMENT_MAX:
            raise ValueError('document must be nonempty bytes of at most 2 MiB')
        if type(signature_b64) is not bytes or not 0 < len(signature_b64) <= _SIGNATURE_MAX:
            raise ValueError('signature must be nonempty bytes of at most 16 KiB')
        if session_id is not None and (type(session_id) is not str or not _SESSION_ID.match(session_id)):
            raise ValueError('invalid offline session id')
        physical = self._require_identity(self._physical_info())
        self._require_upgrade_path(physical)
        snapshot = armada_os.snapshot()
        if (snapshot['repository'] not in armada_os.REPOSITORIES or
                snapshot['staged'] or snapshot['rollback_queued']):
            raise OfflineSessionError('legacy OSTree transaction conflict')
        channel = system_transaction._snapshot_channel(snapshot)
        binding = system_transaction._binding(physical['deployment'])
        package = package_contract.load_package(
            document, signature_b64, trusted_key=self.trusted_key)
        package_contract.require_operation(
            package, physical['model'], 'offline-upgrade',
            updater_version=self.updater_version)
        self._require_boot_materials(physical, package)
        parts, size, digest, expanded_size, _expanded_sha = \
            offline_payload._select_payload_entry(package)
        root = Path(sysroot_path)
        if not root.is_absolute() or not root.is_dir() or root.resolve(strict=True) != root:
            raise OfflineSessionError('sysroot must be an absolute existing canonical path')
        boot_source = physical.get('bootSource', _LEGACY_BOOT_SOURCE)
        if boot_source == 'armada_boot':
            if physical.get('actualSlot') is not None or physical.get('inactiveSlot') is not None:
                raise OfflineSessionError('device identity reports invalid slots')
        elif boot_source == _LEGACY_BOOT_SOURCE:
            actual = physical['actualSlot']
            if actual not in ('a', 'b') or physical['inactiveSlot'] != ('b' if actual == 'a' else 'a'):
                raise OfflineSessionError('device identity reports invalid slots')
        else:
            raise OfflineSessionError('device identity reports unknown boot source')
        if boot_source == 'armada_boot':
            boot_disk_switch.check_ready_readonly(root, physical)
            journal = offline_prepare._read_recovery_for_disk(
                physical, allow_legacy=True)
        else:
            journal = system_transaction._check_recovery(
                physical, binding, allow_legacy=True)
        if session_id is not None:
            storage_dir, stored_bytes = self._preflight_bound_payload(
                session_id, physical, channel, document, signature_b64,
                '/'.join(parts), size, digest)
        else:
            storage_dir, stored_bytes = self.base, 0
        self._preflight_storage(storage_dir, root / 'ostree' / 'repo', size - stored_bytes, expanded_size)
        result = {
            'schemaVersion': 1,
            'phase': 'preflight_passed',
            'bootWriteState': 'not_started',
            'model': physical['model'],
            'currentDeployment': physical['deployment'],
            'recoveryPartUuid': physical['recoveryPartUuid'],
            'actualSlot': physical['actualSlot'],
            'channel': channel,
            'recoveryDescriptorVersion': journal.layout.descriptor_version,
            'recoveryMigrationRequired': (
                journal.layout.descriptor_version != trial_record.DESCRIPTOR_MIN_VERSION),
        }
        if session_id is not None:
            result['sessionId'] = session_id
        return result

    def _ensure_base(self):
        if self.base.exists() or self.base.is_symlink():
            return _check_dir(self.base)
        missing = []
        current = self.base
        while not current.exists() and not current.is_symlink():
            missing.append(current)
            parent = current.parent
            if parent == current:
                raise OfflineSessionError('offline session base has no existing ancestor')
            current = parent
        _check_dir(current)
        for path in reversed(missing):
            os.mkdir(path, 0o700)
            _check_dir(path)
            _fsync_dir(path.parent)
        return _check_dir(self.base)

    def resolve_session(self, session_id):
        if type(session_id) is not str or not _SESSION_ID.fullmatch(session_id):
            raise ValueError('sessionId must be exactly 32 lowercase hexadecimal characters')
        _check_dir(self.base)
        return _check_dir(self.base / session_id)

    def transaction_dir(self, session_id):
        session = self.resolve_session(session_id)
        transaction = session / 'transaction'
        if transaction.exists() or transaction.is_symlink():
            _check_dir(transaction)
        return transaction

    @contextmanager
    def session_lock(self, session_id):
        session = self.resolve_session(session_id)
        flags = os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_CLOEXEC
        fd = os.open(session / '.lock', flags, 0o600)
        try:
            _regular(fd, 'session lock')
            fcntl.flock(fd, fcntl.LOCK_EX)
            yield session
        finally:
            os.close(fd)

    def read_receipt(self, session):
        session = self.resolve_session(session) if isinstance(session, str) else Path(session)
        raw = offline_execute._read_bounded(session / 'receipt.json', _JSON_MAX, 'receipt')
        receipt = _io.strict_loads(raw.decode('ascii'))
        if (not isinstance(receipt, dict) or receipt.get('schemaVersion') != 1 or
                receipt.get('sessionId') != session.name):
            raise OfflineSessionError('invalid session receipt')
        return receipt

    def update_receipt(self, session, receipt):
        session = self.resolve_session(session) if isinstance(session, str) else Path(session)
        if receipt.get('sessionId') != session.name:
            raise ValueError('receipt session binding mismatch')
        system_transaction._save_json(session, 'receipt.json', receipt)
        return receipt

    def _reclaimable_state(self, session, receipt):
        """Return the state when this session's payload is safe to reclaim.

        A transaction, acknowledgement, recovery request or any upload-side
        job marker makes the payload part of live work, so it is left alone.
        """
        state = receipt.get('state')
        if state not in _RECLAIMABLE_STATES:
            return None
        for marker in ('transaction', 'ack.json'):
            path = session / marker
            if path.exists() or path.is_symlink():
                return None
        if state == 'uploading':
            for key in ('jobOperation', 'jobUnit', 'result', 'restart',
                        'completion', 'attentionRequired'):
                if key in receipt:
                    return None
        return state

    def _signed_payload(self, session):
        """Return path/bytes/sha256 from the signed descriptor, or None."""
        try:
            document = offline_execute._read_bounded(
                session / 'package.json', _DOCUMENT_MAX, 'package document')
            signature_b64 = offline_execute._read_bounded(
                session / 'package.sig', _SIGNATURE_MAX, 'package signature')
            package = package_contract.load_package(
                document, signature_b64, trusted_key=self.trusted_key)
            parts, size, digest, _expanded, _expanded_sha = \
                offline_payload._select_payload_entry(package)
        except (OSError, ValueError, RuntimeError):
            return None
        return '/'.join(parts), size, digest

    def _reclaim_session(self, name, cutoff):
        """Reclaim one bounded candidate; return the bytes released.

        The session is locked without waiting so a running upload is never
        blocked.  Only the signed payload path from the receipt is removed:
        directories, receipts, package documents, backups and transaction
        work stay in place for recovery.
        """
        session = self.base / name
        try:
            session_stat = os.lstat(session)
        except OSError:
            return 0
        if (not stat.S_ISDIR(session_stat.st_mode) or
                session_stat.st_uid != 0 or session_stat.st_mode & 0o022 or
                session.is_symlink()):
            return 0
        lock_fd = None
        try:
            lock_fd = os.open(
                session / '.lock',
                os.O_RDWR | os.O_NOFOLLOW | os.O_CLOEXEC)
            _regular(lock_fd, 'session lock')
            try:
                fcntl.flock(lock_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                return 0
            _check_dir(session)
            receipt = self.read_receipt(session)
            state = self._reclaimable_state(session, receipt)
            if state is None:
                return 0
            payload = receipt.get('payload')
            if not isinstance(payload, dict):
                return 0
            expected = payload.get('bytes')
            digest = payload.get('sha256')
            if (type(expected) is not int or expected <= 0 or
                    type(digest) is not str or len(digest) != 64 or
                    any(ch not in '0123456789abcdef' for ch in digest)):
                return 0
            path = self._payload_path(session, receipt)
            try:
                payload_stat = os.lstat(path)
                receipt_stat = os.lstat(session / 'receipt.json')
            except OSError:
                return 0
            if (not stat.S_ISREG(payload_stat.st_mode) or
                    payload_stat.st_uid != 0 or payload_stat.st_mode & 0o022 or
                    payload_stat.st_size <= 0 or payload_stat.st_size > expected):
                return 0
            if max(receipt_stat.st_mtime, payload_stat.st_mtime) > cutoff:
                return 0
            signed = self._signed_payload(session)
            if (signed is None or payload.get('path') != signed[0] or
                    expected != signed[1] or digest != signed[2]):
                return 0
            fd = os.open(
                path, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC |
                getattr(os, 'O_NONBLOCK', 0))
            try:
                opened = _regular(fd, 'payload')
                if (opened.st_dev, opened.st_ino) != (
                        payload_stat.st_dev, payload_stat.st_ino):
                    return 0
            finally:
                os.close(fd)
            os.unlink(path)
            _fsync_dir(path.parent)
            if state == 'uploading':
                receipt['receivedBytes'] = 0
                self.update_receipt(session, receipt)
            return payload_stat.st_size
        except (OSError, ValueError, OfflineSessionError):
            return 0
        finally:
            if lock_fd is not None:
                os.close(lock_fd)

    def _read_reclaim_cursor(self):
        """Return the last examined basename, or None to restart from the top.

        A missing, unreadable or malformed cursor is not an error: the scan
        simply starts at the first candidate again.
        """
        try:
            raw = offline_execute._read_bounded(
                self.base / _RECLAIM_CURSOR, _RECLAIM_CURSOR_MAX, 'reclaim cursor')
            cursor = _io.strict_loads(raw.decode('ascii'))
        except (OSError, ValueError):
            return None
        if not isinstance(cursor, dict) or cursor.get('schemaVersion') != 1:
            return None
        after = cursor.get('after')
        if type(after) is not str or _SESSION_ID.fullmatch(after) is None:
            return None
        return after

    def _write_reclaim_cursor(self, after):
        system_transaction._save_json(
            self.base, _RECLAIM_CURSOR, {'schemaVersion': 1, 'after': after})

    def _reclaim_candidates(self, after, limit):
        """Return at most ``limit`` session basenames in lexical ring order.

        Only session directories count, and only the next window is kept in
        memory, so no directory listing order is assumed and no unbounded
        list is built.  Names after the cursor come first; the remainder wraps
        to the lexically smallest names.
        """
        def names():
            with os.scandir(self.base) as entries:
                for entry in entries:
                    if _SESSION_ID.fullmatch(entry.name) is None:
                        continue
                    try:
                        if not entry.is_dir(follow_symlinks=False):
                            continue
                    except OSError:
                        continue
                    yield entry.name

        chosen = heapq.nsmallest(
            limit, (name for name in names() if after is None or name > after))
        if len(chosen) < limit and after is not None:
            chosen += heapq.nsmallest(
                limit - len(chosen), (name for name in names() if name <= after))
        return chosen

    def _reclaim_abandoned(self, needed):
        """Release abandoned payload storage until ``needed`` bytes are free.

        Each invocation inspects at most ``_RECLAIM_SCAN_LIMIT`` real session
        candidates and persists the last basename it reached, so successive
        begin() calls continue after that point, wrap around, and eventually
        examine every retained session.  Only the cursor file is rewritten;
        session receipts, directories and live transactions are untouched.
        """
        cutoff = time.time() - _RECLAIM_AGE
        after = self._read_reclaim_cursor()
        try:
            candidates = self._reclaim_candidates(after, _RECLAIM_SCAN_LIMIT)
        except OSError:
            return 0
        freed = 0
        visited = None
        for name in candidates:
            visited = name
            freed += self._reclaim_session(name, cutoff)
            if freed >= needed:
                break
        if visited is not None and visited != after:
            try:
                self._write_reclaim_cursor(visited)
            except (OSError, ValueError):
                pass
        return freed

    def begin(self, document: bytes, signature_b64: bytes):
        if type(document) is not bytes or not 0 < len(document) <= _DOCUMENT_MAX:
            raise ValueError('document must be nonempty bytes of at most 2 MiB')
        if type(signature_b64) is not bytes or not 0 < len(signature_b64) <= _SIGNATURE_MAX:
            raise ValueError('signature must be nonempty bytes of at most 16 KiB')
        physical = self._physical_info()
        self._require_upgrade_path(physical)
        channel = self._channel_info()
        package = package_contract.load_package(
            document, signature_b64, trusted_key=self.trusted_key)
        package_contract.require_operation(
            package, physical['model'], 'offline-upgrade',
            updater_version=self.updater_version)
        self._require_boot_materials(physical, package)
        parts, size, digest, _expanded_size, _expanded_sha = \
            offline_payload._select_payload_entry(package)
        base = self._ensure_base()
        free = _available(base)
        if free < size:
            self._reclaim_abandoned(size - free)
            free = _available(base)
        if free < size:
            raise OfflineSessionError('insufficient free space for compressed payload')

        session_id = self._new_session_id()
        session = base / session_id
        os.mkdir(session, 0o700)
        _check_dir(session)
        _write_new(session / 'package.json', document)
        _write_new(session / 'package.sig', signature_b64)
        current = session / 'incoming'
        os.mkdir(current, 0o700)
        _fsync_dir(session)
        for part in parts[:-1]:
            parent = current
            current = current / part
            os.mkdir(current, 0o700)
            _fsync_dir(parent)
        _check_dir(current)
        payload_path = '/'.join(parts)
        receipt = {
            'schemaVersion': 1, 'sessionId': session_id, 'state': 'uploading',
            'model': physical['model'], 'channel': channel, 'physical': physical,
            'payload': {'path': payload_path, 'bytes': size, 'sha256': digest},
            'receivedBytes': 0, 'transactionDir': 'transaction',
        }
        system_transaction._save_json(session, 'receipt.json', receipt)
        _fsync_dir(session)
        _fsync_dir(base)
        return receipt

    def _preflight_bound_payload(self, session_id, physical, channel, document,
                                 signature_b64, payload_path: str, size, digest):
        session = self.resolve_session(session_id)
        receipt = self.read_receipt(session)
        receipt_physical = receipt.get('physical')
        if not physical_slots.same_physical_identity(physical, receipt_physical):
            raise OfflineSessionError(
                'session physical identity mismatch: request=%r' % (physical,))
        receipt_channel = receipt.get('channel')
        if receipt_channel != channel:
            raise OfflineSessionError(
                'session channel mismatch: request=%r' % (channel,))
        receipt_payload = receipt.get('payload')
        if type(receipt_payload) is not dict:
            raise OfflineSessionError('session receipt payload is not an object')
        bound = {
            'path': receipt_payload.get('path'),
            'bytes': receipt_payload.get('bytes'),
            'sha256': receipt_payload.get('sha256'),
        }
        requested = {'path': payload_path, 'bytes': size, 'sha256': digest}
        if bound != requested:
            raise OfflineSessionError(
                'payload binding mismatch: request=%r' % (requested,))
        document_raw = offline_execute._read_bounded(
            session / 'package.json', _DOCUMENT_MAX, 'package document')
        if document_raw != document:
            raise OfflineSessionError('package document does not match bound bytes')
        signature_raw = offline_execute._read_bounded(
            session / 'package.sig', _SIGNATURE_MAX, 'signature')
        if signature_raw != signature_b64:
            raise OfflineSessionError('signature does not match bound bytes')
        return session, self._received(session, receipt)

    def _preflight_storage(self, storage_dir, ostree_repo, upload_bytes,
                           expanded_bytes) -> None:
        if not isinstance(upload_bytes, int) or upload_bytes < 0:
            raise OfflineSessionError('upload_bytes must be a non-negative integer')
        if not isinstance(expanded_bytes, int) or expanded_bytes < 0:
            raise OfflineSessionError('expanded_bytes must be a non-negative integer')
        storage_dir = Path(storage_dir)
        ostree_repo = Path(ostree_repo)
        if not ostree_repo.is_absolute() or ostree_repo.is_symlink():
            raise OfflineSessionError('ostree repository must be an absolute non-symlink path')
        ostree_repo = _check_dir(ostree_repo)
        _check_dir(ostree_repo / 'objects')
        config = ostree_repo / 'config'
        try:
            offline_execute._read_bounded(config, _JSON_MAX, 'ostree config')
        except OfflineSessionError:
            raise
        except Exception as exc:
            raise OfflineSessionError('ostree config cannot be read: %s' % exc) from exc
        if storage_dir.exists() or storage_dir.is_symlink():
            storage_dir = _check_dir(storage_dir)
        else:
            if not storage_dir.is_absolute():
                raise OfflineSessionError('storage directory must be absolute')
            current = storage_dir
            while not current.exists() and not current.is_symlink():
                parent = current.parent
                if parent == current:
                    raise OfflineSessionError(
                        'storage directory has no existing canonical ancestor')
                current = parent
            storage_dir = _check_dir(current)
        upload_required = upload_bytes + 2 * expanded_bytes
        import_required = expanded_bytes
        groups = {}
        for directory, required, label in (
                (storage_dir, upload_required, 'storage'),
                (ostree_repo, import_required, 'repository')):
            if required <= 0:
                continue
            identity = self._preflight_fs_identity(directory, label)
            groups.setdefault(identity, []).append((directory, required, label))
        for entries in groups.values():
            required = sum(item[1] for item in entries)
            labels = ', '.join(item[2] for item in entries)
            for directory, _unused, _label in entries:
                free = _available(directory)
                if free < required:
                    raise OfflineSessionError(
                        'insufficient space for %s on %s: required=%d available=%d'
                        % (labels, directory, required, free))

    @staticmethod
    def _preflight_fs_identity(directory, label):
        flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC
        try:
            fd = os.open(directory, flags)
        except OSError as exc:
            raise OfflineSessionError(
                'cannot open %s storage: %s' % (label, exc)) from exc
        try:
            info = bytearray(_BTRFS_FS_INFO_SIZE)
            try:
                fcntl.ioctl(fd, _BTRFS_IOCTL_FS_INFO, info)
            except OSError as exc:
                if exc.errno != errno.ENOTTY:
                    raise OfflineSessionError(
                        'cannot identify the %s filesystem: %s'
                        % (label, exc)) from exc
                try:
                    return ('device', os.fstat(fd).st_dev)
                except OSError as stat_exc:
                    raise OfflineSessionError(
                        'cannot inspect %s storage: %s'
                        % (label, stat_exc)) from stat_exc
            fsid = bytes(info[_BTRFS_FSID_OFFSET:
                              _BTRFS_FSID_OFFSET + _BTRFS_FSID_SIZE])
            if not any(fsid):
                raise OfflineSessionError(
                    '%s storage reports an empty filesystem FSID' % label)
            return ('btrfs', fsid)
        finally:
            os.close(fd)

    def _payload_path(self, session, receipt):
        raw = receipt['payload']['path']
        if type(raw) is not str or not raw or '\\' in raw:
            raise OfflineSessionError('invalid payload path in receipt')
        parts = raw.split('/')
        if any(part in ('', '.', '..') for part in parts):
            raise OfflineSessionError('invalid payload path in receipt')
        path = session / 'incoming'
        _check_dir(path)
        for part in parts[:-1]:
            path = path / part
            _check_dir(path)
        return path / parts[-1]

    def _received(self, session, receipt):
        path = self._payload_path(session, receipt)
        try:
            fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC |
                         getattr(os, 'O_NONBLOCK', 0))
        except FileNotFoundError:
            return 0
        try:
            size = _regular(fd, 'payload').st_size
        finally:
            os.close(fd)
        if size > receipt['payload']['bytes']:
            raise OfflineSessionError('stored payload exceeds signed payload size')
        return size

    def status(self, sessionId):
        with self.session_lock(sessionId) as session:
            receipt = self.read_receipt(session)
            if receipt['state'] == 'uploading':
                receipt['receivedBytes'] = self._received(session, receipt)
            transaction = session / 'transaction'
            if transaction.exists():
                _check_dir(transaction)
                status_path = transaction / 'status.json'
                if status_path.exists():
                    raw = offline_execute._read_bounded(status_path, _JSON_MAX, 'transaction status')
                    receipt['transaction'] = _io.strict_loads(raw.decode('ascii'))
                else:
                    receipt['transaction'] = {'state': 'queued', 'statusAvailable': False}
            return receipt

    def upload(self, sessionId, offset: int, data: bytes):
        if type(offset) is not int or offset < 0:
            raise ValueError('offset must be a nonnegative integer')
        if type(data) is not bytes or not 0 < len(data) <= _CHUNK_MAX:
            raise ValueError('data must contain 1 byte through 1 MiB')
        with self.session_lock(sessionId) as session:
            receipt = self.read_receipt(session)
            if receipt.get('state') != 'uploading':
                raise OfflineSessionError('session is not accepting uploads')
            expected = receipt['payload']['bytes']
            if offset + len(data) > expected:
                raise OfflineSessionError('upload exceeds signed payload size')
            path = self._payload_path(session, receipt)
            flags = (os.O_WRONLY | os.O_CREAT | os.O_NOFOLLOW | os.O_CLOEXEC |
                     getattr(os, 'O_NONBLOCK', 0))
            fd = os.open(path, flags, 0o600)
            try:
                st = _regular(fd, 'payload')
                if st.st_size != offset:
                    raise OfflineSessionError('upload offset conflicts with stored payload')
                view = memoryview(data)
                position = offset
                while view:
                    count = os.pwrite(fd, view, position)
                    if count <= 0:
                        raise OSError('short payload write')
                    view = view[count:]
                    position += count
                os.fsync(fd)
                _fsync_dir(path.parent)
                return {'receivedBytes': os.fstat(fd).st_size}
            finally:
                os.close(fd)

    def _reset_upload(self, session, receipt, path, st):
        """Drop a complete but corrupt payload and its progress only.

        The caller already holds the session lock and verified the opened
        descriptor.  The receipt, package documents and directories are kept
        so the same session can be uploaded again from offset zero.
        """
        try:
            current = os.lstat(path)
        except OSError:
            return False
        if (not stat.S_ISREG(current.st_mode) or
                (current.st_dev, current.st_ino) != (st.st_dev, st.st_ino)):
            return False
        try:
            os.unlink(path)
            _fsync_dir(path.parent)
            receipt['receivedBytes'] = 0
            self.update_receipt(session, receipt)
        except OSError:
            return False
        return True

    def seal(self, sessionId):
        with self.session_lock(sessionId) as session:
            receipt = self.read_receipt(session)
            if receipt.get('state') == 'uploaded':
                return receipt
            if receipt.get('state') != 'uploading':
                raise OfflineSessionError('session cannot be sealed in its current state')
            expected = receipt['payload']
            if (not isinstance(expected, dict) or
                    type(expected.get('bytes')) is not int or expected['bytes'] <= 0 or
                    type(expected.get('sha256')) is not str or
                    len(expected['sha256']) != 64 or
                    any(ch not in '0123456789abcdef' for ch in expected['sha256'])):
                raise OfflineSessionError('invalid payload descriptor in receipt')
            path = self._payload_path(session, receipt)
            fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC |
                         getattr(os, 'O_NONBLOCK', 0))
            try:
                st = _regular(fd, 'payload')
                if st.st_size != expected['bytes']:
                    raise OfflineSessionError('payload size does not match signed descriptor')
                hasher = hashlib.sha256()
                total = 0
                while True:
                    chunk = os.read(fd, min(_CHUNK_MAX, expected['bytes'] + 1 - total))
                    if not chunk:
                        break
                    total += len(chunk)
                    if total > expected['bytes']:
                        raise OfflineSessionError('payload grew while sealing')
                    hasher.update(chunk)
                if total != expected['bytes']:
                    raise OfflineSessionError('payload sha256/size mismatch')
                if hasher.hexdigest() != expected['sha256']:
                    if self._reset_upload(session, receipt, path, st):
                        raise OfflineSessionError(
                            'payload sha256 mismatch; upload progress was reset')
                    raise OfflineSessionError('payload sha256/size mismatch')
            finally:
                os.close(fd)
            receipt.update(state='uploaded', receivedBytes=expected['bytes'])
            return self.update_receipt(session, receipt)

    def _export_entry(self, transaction, path):
        if path in ('plan.json', 'recovery-manifest.json'):
            return {'path': path, 'bytes': None}
        raw = offline_execute._read_bounded(
            transaction / 'recovery-manifest.json', _JSON_MAX, 'recovery manifest')
        manifest = _io.strict_loads(raw.decode('ascii'))
        files = manifest.get('files') if isinstance(manifest, dict) else None
        if not isinstance(files, list):
            raise OfflineSessionError('recovery manifest has no validated file list')
        matches = [entry for entry in files if isinstance(entry, dict) and entry.get('path') == path]
        if len(matches) != 1:
            raise OfflineSessionError('path is not approved for recovery export')
        entry = matches[0]
        if (type(entry.get('bytes')) is not int or entry['bytes'] <= 0 or
                type(entry.get('sha256')) is not str or len(entry['sha256']) != 64):
            raise OfflineSessionError('recovery manifest entry is invalid')
        return entry

    def export(self, sessionId, path, offset, length):
        if type(path) is not str or not path:
            raise ValueError('path must be a nonempty string')
        if type(offset) is not int or offset < 0 or type(length) is not int or not 0 < length <= _CHUNK_MAX:
            raise ValueError('invalid export offset or length')
        if path.startswith('/') or '\\' in path:
            raise ValueError('invalid recovery export path')
        parts = path.split('/')
        if any(part in ('', '.', '..') for part in parts):
            raise ValueError('invalid recovery export path')
        with self.session_lock(sessionId) as session:
            transaction = session / 'transaction'
            _check_dir(transaction)
            raw = offline_execute._read_bounded(
                transaction / 'status.json', _JSON_MAX, 'transaction status')
            tx_status = _io.strict_loads(raw.decode('ascii'))
            if tx_status.get('state') not in _EXPORT_STATES:
                raise OfflineSessionError('transaction is not ready for recovery export')
            entry = self._export_entry(transaction, path)
            directory = transaction
            for part in parts[:-1]:
                directory = directory / part
                _check_dir(directory)
            source = directory / parts[-1]
            flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC | getattr(os, 'O_NONBLOCK', 0)
            fd = os.open(source, flags)
            try:
                st = _regular(fd, 'recovery export source')
                if entry['bytes'] is None:
                    if st.st_size > _JSON_MAX:
                        raise OfflineSessionError('recovery export metadata exceeds 2 MiB cap')
                elif st.st_size != entry['bytes']:
                    raise OfflineSessionError('recovery export length changed')
                if offset > st.st_size:
                    raise ValueError('offset exceeds recovery export size')
                remaining = min(length, st.st_size - offset)
                chunks = []
                position = offset
                while remaining > 0:
                    chunk = os.pread(fd, min(_CHUNK_MAX, remaining), position)
                    if not chunk:
                        raise OfflineSessionError('recovery export source truncated during read')
                    chunks.append(chunk)
                    position += len(chunk)
                    remaining -= len(chunk)
                final = os.fstat(fd)
                if (final.st_dev, final.st_ino, final.st_size) != (st.st_dev, st.st_ino, st.st_size):
                    raise OfflineSessionError('recovery export source changed during read')
                return b''.join(chunks)
            finally:
                os.close(fd)
