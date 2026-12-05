# SPDX-License-Identifier: GPL-3.0-only
"""Orchestrate one locked, mirrored Linux system transaction.

Every transaction (online update or explicit rollback) rebuilds and verifies
one logical Linux deployment in both physical boot slots from each slot's own
authenticated material.  The non-running slot is written and read back first;
the durable PREPARED journal is committed before the running slot is touched,
so a power loss leaves either the old journal plus old running image or the
new journal plus at least one complete matching image.  It never selects an
Android boot slot, marks slot success, arms a retry/priority LUN, or writes
Android boot-control state: the Android bootloader keeps owning slot selection
and raw boot state.

A failure before the mirrored boot writer is entered removes only this job's
known bulky artifact trees, inline and while the update lock is still held,
after the failed status is durable and the recovery journal is re-read
unchanged.  Once the writer has been entered nothing is removed, even if the
device reports that the failed write was restored or never started.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import uuid

import armada_os
from . import (
    UPDATER_VERSION,
    _io,
    boot_candidate,
    boot_disk_switch,
    boot_materials,
    boot_trust,
    deployment_store,
    image_source,
    job_retirement,
    models,
    offline_boot_writer,
    physical_slots,
    recovery_device,
    signature,
    trial_confirmation,
    trial_record,
    trial_store,
)

_CHANNELS = frozenset({'stable', 'beta', 'testing'})
_TERMINAL = frozenset({trial_record.CONFIRMED, trial_record.ROLLED_BACK})
_SLOTS = ('a', 'b')
BOOT_POLICY = trial_record.BOOT_POLICY


class SystemTransactionError(RuntimeError):
    def __init__(self, message, result):
        super().__init__(message)
        self.result = result


def _save_json(directory, name, value):
    data = json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=True).encode('ascii')
    temporary = directory / ('.%s.%s.tmp' % (name, uuid.uuid4().hex))
    fd = None
    try:
        fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
        try:
            _io.write_all(fd, data)
        except _io.ShortWriteError:
            raise OSError('short JSON write') from None
        os.fsync(fd)
        os.close(fd)
        fd = None
        os.replace(temporary, directory / name)
        _io.fsync_dir(directory, nofollow=True)
        return data
    finally:
        if fd is not None:
            os.close(fd)
        try:
            temporary.unlink()
        except FileNotFoundError:
            pass


def _binding(value):
    return deployment_store._parse_binding(value)


def _snapshot_channel(snapshot):
    channel = snapshot.get('channel') or 'stable'
    if channel == 'preview':
        channel = 'testing'
    if channel not in _CHANNELS:
        raise ValueError('unsupported channel')
    return channel


def _validate_rollback_target(snapshot, expected_checksum, old, journal_record, *, disk=False):
    if (not isinstance(expected_checksum, str) or len(expected_checksum) != 64 or
            any(ch not in '0123456789abcdef' for ch in expected_checksum)):
        raise ValueError('rollback checksum must be 64 lowercase hex characters')
    rollback = snapshot.get('rollback')
    if not isinstance(rollback, dict) or rollback.get('incompatible') is not False:
        raise ValueError('rollback deployment is not compatible')
    if rollback.get('checksum') != expected_checksum:
        raise ValueError('rollback checksum does not match current rollback target')
    serial = rollback.get('serial')
    if isinstance(serial, bool) or not isinstance(serial, int) or serial < 0 or serial > 0xFFFFFFFF:
        raise ValueError('rollback deployment serial is invalid')
    stateroot = rollback.get('stateroot')
    if not isinstance(stateroot, str) or not stateroot:
        raise ValueError('rollback deployment stateroot is invalid')
    target_deployment = '%s/%s.%d' % (stateroot, expected_checksum, serial)
    target = _binding(target_deployment)
    if target[0] != old[0] or target[1] == old[1]:
        raise ValueError('rollback deployment must be a distinct commit in the active OS')
    if not disk:
        if journal_record is None or journal_record.state != trial_record.CONFIRMED:
            raise ValueError('previous bound deployment unavailable')
        journal_old = (journal_record.os_name, journal_record.old_commit.hex(), journal_record.old_serial)
        if target != journal_old:
            raise ValueError('previous bound deployment unavailable')
    version = rollback.get('version')
    return (target_deployment, target,
            version if isinstance(version, str) and version else None)


def _recheck_rollback_snapshot(expected_checksum, target):
    snapshot = armada_os.snapshot()
    if (snapshot['repository'] not in armada_os.REPOSITORIES or
            snapshot['staged'] or snapshot['rollback_queued']):
        raise ValueError('legacy OSTree transaction conflict')
    rollback = snapshot.get('rollback')
    if (not isinstance(rollback, dict) or rollback.get('incompatible') is not False or
            rollback.get('checksum') != expected_checksum or
            type(rollback.get('serial')) is not int or
            rollback.get('serial') != target[2] or
            rollback.get('stateroot') != target[0]):
        raise ValueError('rollback target changed before boot write')


def _check_recovery(initial, old, *, allow_legacy=False):
    with recovery_device.open_recovery(writable=False) as (fd, partuuid, board):
        if partuuid != initial['recoveryPartUuid']:
            raise ValueError('recovery partition changed')
        if physical_slots._MODEL.get(board) != initial['model']:
            raise ValueError('recovery board changed')
        if allow_legacy:
            snapshot = trial_store.load(
                fd, partuuid, board, allow_legacy=True)
        else:
            snapshot = trial_store.load(fd, partuuid, board)
    record = snapshot.record
    if record is not None:
        if record.state not in _TERMINAL:
            raise ValueError('pending trial journal refuses overwrite')
        if record.state == trial_record.CONFIRMED:
            expected = {(record.target_slot, record.os_name, record.new_commit.hex(), record.new_serial)}
            if record.policy == trial_record.OFFLINE_DUAL:
                # A confirmed mirrored deployment owns both physical slots with
                # the same deployment binding, so either observed slot is valid.
                expected.add(
                    (record.from_slot, record.os_name, record.new_commit.hex(), record.new_serial))
        else:
            expected = {(record.from_slot, record.os_name, record.old_commit.hex(), record.old_serial)}
        actual = (0 if initial['actualSlot'] == 'a' else 1, old[0], old[1], old[2])
        if actual not in expected:
            raise ValueError('terminal trial record does not match physical deployment')
    return snapshot


def _append_verified_target(root, initial, acquired):
    """Stage and bind a target authenticated by either update source."""
    package = acquired['package']
    current_binding = initial['deployment']
    old = _binding(current_binding)
    target_commit = acquired['commit']
    model = initial['model']
    deployed = deployment_store.append_verified_deployment(
        sysroot_path=root, current_binding=current_binding, target_commit=target_commit,
        oci_digest=package['ociDigest'], source_revision=package['sourceRevision'],
        version=package['version'], model=model, origin_ref=acquired['originRef'])
    target = deployed['deployment']
    new = _binding(target)
    if (deployed['model'] != model or new[0] != old[0] or
            new[1] != target_commit or new == old):
        raise ValueError('deployment does not match authenticated package')
    return target, new


def _prepare_candidates(*, trust, materials, tx, target_deployment, work,
                        boot_tool_path):
    candidates = {}
    old_sha = {}
    new_sha = {}
    for slot in _SLOTS:
        original = boot_candidate._verify_claim(
            trust['sources']['slots'][slot]['boot'], 'old boot %s' % slot)
        old_sha[slot] = original['sha256']
        candidate = boot_candidate.prepare_boot_candidate(
            slot=slot, slot_files=trust['sources']['slots'][slot],
            materials=materials, mode=trust['mode'],
            max_raw_bytes=trust['trust'][slot]['maxRawBytes'],
            output_dir=work / ('candidate-' + slot), boot_tool_path=boot_tool_path)
        if (candidate.get('phase') != 'candidate_prepared' or
                candidate.get('slot') != slot or
                candidate.get('transactionUuid') != tx or
                candidate.get('deployment') != target_deployment or
                candidate.get('model') != trust['physical']['model']):
            raise ValueError('boot candidate binding mismatch for slot %s' % slot)
        claim = boot_candidate._verify_claim(
            candidate['candidate'], 'new boot %s' % slot)
        candidates[slot] = candidate
        new_sha[slot] = claim['sha256']
    return candidates, old_sha, new_sha


def _check_dual_write_report(report, *, initial, actual, inactive, tx,
                             target_deployment, old_sha, new_sha):
    if (not isinstance(report, dict) or
            report.get('phase') != 'dual_boots_written' or
            report.get('model') != initial['model'] or
            not physical_slots.same_physical_identity(
                report.get('physical'), initial) or
            report.get('transactionUuid') != tx or
            report.get('deployment') != target_deployment or
            report.get('fromSlot') != actual or
            report.get('slotOrder') != [inactive, actual] or
            set(report.get('writes', {})) != set(_SLOTS)):
        raise ValueError('mirrored dual boot write report mismatch')
    for slot in _SLOTS:
        evidence = report['writes'][slot]
        claim = boot_candidate._verify_claim(
            evidence.get('candidate'), 'write evidence %s' % slot)
        if (evidence.get('sourceBootSha256') != old_sha[slot] or
                evidence.get('bytesWritten') != claim['bytes'] or
                claim['sha256'] != new_sha[slot] or
                evidence.get('readbackSha256') != new_sha[slot]):
            raise ValueError('mirrored boot write evidence mismatch for slot %s' % slot)


def _activate_armada_boot(root, initial, plan, status, *, trusted_key, reclaim_failed_target):
    boot_disk_switch.activate(
        root, initial, plan, trusted_key=trusted_key,
        receipt={key: status[key] for key in
                 ('transactionId', 'planSha256', 'fromSlot', 'targetSlot')},
        reclaim_failed_target=reclaim_failed_target)


def _commit_prepared_journal(*, initial, expected, record):
    """Durably commit the PREPARED journal between the two boot writes.

    The caller invokes this after the non-running boot image is verified and
    before the running boot extent is touched.  Returning normally means the
    new record is selected and was read back from the dual-copy journal.  A
    failure is classified ``not_committed`` only when a full re-read proves
    the previous snapshot (including both record copies) is unchanged; every
    other outcome is ``ambiguous`` because the new record may be durable.
    """
    try:
        with recovery_device.open_recovery(writable=True) as (fd, partuuid, board):
            if (partuuid != initial['recoveryPartUuid'] or
                    physical_slots._MODEL.get(board) != initial['model']):
                raise offline_boot_writer.JournalCommitError(
                    'recovery identity changed before journal commit',
                    commit_state='ambiguous')
            current = trial_store.load(fd, partuuid, board)
            if current != expected:
                raise offline_boot_writer.JournalCommitError(
                    'recovery journal compare-and-swap failed',
                    commit_state='ambiguous')
            try:
                trial_store.save(fd, expected, record)
            except Exception as exc:
                try:
                    unchanged = trial_store.load(fd, partuuid, board) == expected
                except Exception:
                    unchanged = False
                raise offline_boot_writer.JournalCommitError(
                    'prepared journal commit failed: %s' % exc,
                    commit_state='not_committed' if unchanged else 'ambiguous',
                ) from exc
            verified = trial_store.load(fd, partuuid, board)
            if verified.record != record:
                raise offline_boot_writer.JournalCommitError(
                    'prepared journal readback mismatch',
                    commit_state='ambiguous')
            return verified
    except offline_boot_writer.JournalCommitError:
        raise
    except Exception as exc:
        raise offline_boot_writer.JournalCommitError(
            'prepared journal commit failed: %s' % exc,
            commit_state='ambiguous') from exc


def _run_transaction(*, mode, sysroot_path, work_dir,
                     channel_url=None, signature_url=None, expected_channel=None,
                     expected_checksum=None, updater_version=UPDATER_VERSION,
                     boot_tool_path=boot_candidate._DEFAULT_BOOT_TOOL_PATH,
                     dtb_helper_path=Path('/usr/libexec/armada/kshim-build-boot.py'),
                     trusted_key=signature.DEFAULT_TRUSTED_KEY):
    if mode not in ('online', 'rollback'):
        raise ValueError('unsupported transaction mode')
    with trial_confirmation._locked():
        work = Path(work_dir)
        created = False
        boot_write_started = False
        disk = False
        selector_committed = False
        status = {'schemaVersion': 1, 'component': 'system', 'state': 'failed',
                  'phase': 'preflight', 'requiresReboot': False,
                  'bootPolicy': BOOT_POLICY, 'slotControlState': 'not_issued',
                  'bootWriteState': 'not_started', 'workDir': str(work)}
        if mode == 'rollback':
            status['operation'] = 'rollback'
        try:
            if mode == 'online' and expected_channel not in _CHANNELS:
                raise ValueError('unsupported channel')
            if work.exists() or not work.parent.is_dir():
                raise ValueError('work leaf must not exist and parent must exist')
            raw_root = Path(sysroot_path)
            if not raw_root.is_absolute():
                raise ValueError('sysroot path must be absolute')
            root = raw_root.resolve(strict=True)
            if raw_root != root:
                raise ValueError('sysroot path must be canonical, symlinks rejected')
            if not root.is_dir():
                raise ValueError('sysroot is not a directory')
            boot_materials._validate_output_dir(work, [root / 'ostree', root / 'boot'])
            initial = physical_slots.inspect_physical_slots()
            if initial['model'] not in models.OFFLINE_UPGRADE_MODELS:
                raise ValueError('unsupported physical model')
            disk = initial.get('bootSource') == 'armada_boot'
            if not models.upgrade_path_allowed(initial.get('model'), initial.get('bootSource')):
                raise ValueError('this model cannot update through its running boot path '
                                 '(an ARMADA_BOOT-only model reported a raw Android Boot source)')
            if disk:
                boot_disk_switch.ensure_ready(root, initial)
                status['bootSource'] = 'armada_boot'
            snapshot = armada_os.snapshot()
            if (snapshot['repository'] not in armada_os.REPOSITORIES or
                    snapshot['staged'] or snapshot['rollback_queued']):
                raise ValueError('legacy OSTree transaction conflict')
            snapshot_channel = _snapshot_channel(snapshot)
            if mode == 'online' and snapshot_channel != expected_channel:
                raise ValueError('requested channel differs from configured channel')
            old = _binding(initial['deployment'])
            journal = None if disk else _check_recovery(initial, old)
            target_deployment = None
            new = None
            target_version = None
            if mode == 'rollback':
                target_deployment, new, target_version = _validate_rollback_target(
                    snapshot, expected_checksum, old, None if disk else journal.record, disk=disk)
                # The retained rollback target may predate the per-deployment
                # armada.deployment token (for example the first installed
                # deployment).  Persist its own canonical binding under the
                # sysroot lock before any boot write so the rebooted deployment
                # and every later promotion verify one identical binding.
                ensured = deployment_store.ensure_deployment_binding(
                    sysroot_path=root, binding=target_deployment)
                if ensured.get('deployment') != target_deployment:
                    raise ValueError('rollback target binding was not persisted')
            if journal is not None and journal.record is not None and journal.record.state == trial_record.CONFIRMED:
                boot = trial_confirmation._check_boot_evidence(
                    trial_confirmation.collect_boot_evidence(journal.record), journal.record
                )
                trial_confirmation._finalize_deployment(journal.record, boot, sysroot_path=root)
                if not physical_slots.same_physical_identity(
                        physical_slots.inspect_physical_slots(), initial):
                    raise ValueError('physical slots changed after confirmed trial finalization')
            tx = str(uuid.uuid4())
            actual, inactive = initial['actualSlot'], initial['inactiveSlot']
            status.update(transactionId=tx, model=initial['model'],
                          fromSlot=actual, targetSlot=inactive,
                          oldDeployment=initial['deployment'],
                          phase='preparing', state='preparing')
            if mode == 'rollback':
                status['newDeployment'] = target_deployment
                if target_version is not None:
                    status['targetVersion'] = target_version
            work.mkdir(mode=0o700)
            created = True
            _save_json(work, 'status.json', status)
            _save_json(work.parent, 'current.json', {
                'schemaVersion': 1, 'jobId': work.name})

            if mode == 'online':
                status['phase'] = 'downloading'
                _save_json(work, 'status.json', status)
                downloaded = image_source.fetch_online_image(
                    channel_url=channel_url, signature_url=signature_url,
                    expected_channel=expected_channel, model=initial['model'],
                    updater_version=updater_version, sysroot_path=sysroot_path,
                    work_dir=work / 'download', current_commit=old[1],
                    trusted_key=trusted_key)
                if downloaded['commit'] == old[1]:
                    status.update(state='up_to_date', phase='complete', requiresReboot=False)
                    _save_json(work, 'status.json', status)
                    return status
                if not physical_slots.same_physical_identity(
                        physical_slots.inspect_physical_slots(), initial):
                    raise ValueError('physical slots changed after download')

            if disk:
                status['phase'] = 'preparing_armada_boot'
                _save_json(work, 'status.json', status)
                if mode == 'online':
                    package = downloaded['package']
                    if initial['model'] not in package.get('armadaBootCapsules', {}):
                        raise ValueError('signed channel package lacks ARMADA_BOOT materials for model')
                    target_deployment, _ = _append_verified_target(root, initial, downloaded)
                    plan = boot_disk_switch.prepare(
                        root, initial, target_deployment, package, trusted_key=trusted_key)
                    status['targetVersion'] = package['version']
                else:
                    _recheck_rollback_snapshot(expected_checksum, new)
                    plan = boot_disk_switch.plan_rollback(
                        root, initial, target_deployment, trusted_key=trusted_key)
                if not physical_slots.same_physical_identity(
                        physical_slots.inspect_physical_slots(), initial):
                    raise ValueError('physical identity changed during ARMADA_BOOT preparation')
                status['newDeployment'] = target_deployment
                status['planSha256'] = _io.sha256_hex(_save_json(work, 'plan.json', plan))
                try:
                    _activate_armada_boot(
                        root, initial, plan, status, trusted_key=trusted_key,
                        reclaim_failed_target=(mode == 'online'))
                except boot_disk_switch.BootDiskSwitchUncertainError:
                    selector_committed = True
                    raise
                selector_committed = True
                status.update(state='awaiting_reboot', phase='awaiting_reboot',
                              requiresReboot=True, bootWriteState='not_started')
                _save_json(work, 'status.json', status)
                return status

            if mode == 'online' and initial['model'] in downloaded['package'].get('armadaBootCapsules', {}):
                raise ValueError('this package requires an existing ARMADA_BOOT installation')
            status['phase'] = 'capturing_boot_trust'
            _save_json(work, 'status.json', status)
            trust = boot_trust.capture_boot_trust(output_dir=work / 'trust',
                                                  boot_tool_path=boot_tool_path)
            if not physical_slots.same_physical_identity(trust['physical'], initial):
                raise ValueError('boot trust physical report mismatch')

            if mode == 'online':
                status['phase'] = 'deploying'
                _save_json(work, 'status.json', status)
                package = downloaded['package']
                target_deployment, new = _append_verified_target(root, initial, downloaded)
                status['newDeployment'] = target_deployment

            status['phase'] = 'preparing_materials'
            _save_json(work, 'status.json', status)
            materials = boot_materials.prepare_boot_materials(
                sysroot_path=sysroot_path, current_binding=initial['deployment'],
                target_binding=target_deployment, model=initial['model'],
                output_dir=work / 'materials', dtb_helper_path=dtb_helper_path,
                transaction_uuid=tx)
            if (materials['transactionUuid'] != tx or
                    materials['deployment'] != target_deployment or
                    materials['model'] != initial['model']):
                raise ValueError('boot materials binding mismatch')

            status['phase'] = 'preparing_candidates'
            _save_json(work, 'status.json', status)
            candidates, old_sha, new_sha = _prepare_candidates(
                trust=trust, materials=materials, tx=tx,
                target_deployment=target_deployment, work=work,
                boot_tool_path=boot_tool_path)
            for slot in _SLOTS:
                _save_json(work, 'candidate-%s.json' % slot, candidates[slot])

            if mode == 'online':
                plan = {'schemaVersion': 1, 'transactionId': tx, 'model': initial['model'],
                        'channel': expected_channel, 'releaseId': package['releaseId'],
                        'version': package['version'], 'sourceRevision': package['sourceRevision'],
                        'ociDigest': package['ociDigest'], 'ostreeCommit': downloaded['commit'],
                        'bootPolicy': BOOT_POLICY,
                        'fromSlot': actual, 'targetSlot': inactive,
                        'oldDeployment': initial['deployment'], 'newDeployment': target_deployment,
                        'originalBootSha256': old_sha, 'mirroredBootSha256': new_sha}
            else:
                plan = {'schemaVersion': 1, 'operation': 'rollback', 'transactionId': tx,
                        'model': initial['model'], 'channel': snapshot_channel,
                        'ostreeCommit': new[1], 'bootPolicy': BOOT_POLICY,
                        'fromSlot': actual, 'targetSlot': inactive,
                        'oldDeployment': initial['deployment'], 'newDeployment': target_deployment,
                        'originalBootSha256': old_sha, 'mirroredBootSha256': new_sha}
                if target_version is not None:
                    plan['targetVersion'] = target_version
            plan_bytes = _save_json(work, 'plan.json', plan)
            plan_sha256 = _io.sha256_hex(plan_bytes)
            status['planSha256'] = plan_sha256

            sequence = 1 if journal.record is None else journal.record.sequence + 1
            record = trial_record.TrialRecord(
                sequence=sequence, partition_uuid=journal.layout.partition_uuid,
                installation_uuid=journal.layout.installation_uuid,
                transaction_uuid=uuid.UUID(tx).bytes, state=trial_record.PREPARED,
                from_slot=0 if actual == 'a' else 1,
                target_slot=0 if inactive == 'a' else 1, remaining=3, attempt_limit=3,
                old_serial=old[2], new_serial=new[2], os_name=old[0],
                old_commit=bytes.fromhex(old[1]), new_commit=bytes.fromhex(new[1]),
                old_boot_sha256=bytes.fromhex(old_sha[actual]),
                new_boot_sha256=bytes.fromhex(new_sha[inactive]),
                plan_sha256=bytes.fromhex(plan_sha256),
                policy=trial_record.OFFLINE_DUAL,
                other_boot_sha256=bytes.fromhex(new_sha[actual]))
            trial_record.encode_record(record)

            if mode == 'rollback':
                _recheck_rollback_snapshot(expected_checksum, new)
            # Set before the phase is persisted or the writer is called: every
            # failure from here on must preserve the job even when its status
            # would report ``not_started`` after a restored boot attempt.
            boot_write_started = True
            status.update(phase='writing_boot', bootWriteState='writing')
            _save_json(work, 'status.json', status)

            def progress(event):
                status['bootWriteEvent'] = event
                _save_json(work, 'status.json', status)

            def commit():
                _commit_prepared_journal(
                    initial=initial, expected=journal, record=record)

            report = offline_boot_writer.write_offline_boots(
                trust, candidates, commit=commit, progress=progress)
            status['bootWriteEvent'] = {'phase': 'complete', 'slotOrder': [inactive, actual]}
            status['bootWriteState'] = 'written'
            _check_dual_write_report(
                report, initial=initial, actual=actual, inactive=inactive, tx=tx,
                target_deployment=target_deployment, old_sha=old_sha, new_sha=new_sha)
            if not physical_slots.same_physical_identity(
                    physical_slots.inspect_physical_slots(), initial):
                raise ValueError('physical slots changed after mirrored boot writes')
            _save_json(work, 'write-report.json', report)
            status['phase'] = 'journal_prepared'
            _save_json(work, 'status.json', status)

            status.update(state='awaiting_reboot', phase='awaiting_reboot',
                          requiresReboot=True, bootWriteState='written',
                          slotControlState='not_issued',
                          journalSequence=sequence)
            _save_json(work, 'status.json', status)
            return status
        except Exception as exc:
            if isinstance(exc, SystemTransactionError):
                raise
            status['state'] = 'failed'
            status['requiresReboot'] = False
            status['slotControlState'] = 'not_issued'
            if isinstance(exc, offline_boot_writer.BootWriteError):
                restore = exc.restore_status
                commit_state = getattr(exc, 'commit_state', 'not_committed')
                status['bootRestoreState'] = restore
                if restore == 'not_needed':
                    status['bootWriteState'] = 'not_started'
                elif restore == 'restored':
                    status['bootWriteState'] = 'restored'
                elif restore == 'not_restored':
                    # The journal is committed or may be committed.  A
                    # verified non-running image was preserved and the caller
                    # must never be told to restart on partial evidence.
                    status['bootWriteState'] = (
                        'written' if commit_state == 'committed' else 'uncertain')
                    status['journalCommitState'] = commit_state
                    status['state'] = 'recovery_required'
                else:
                    status['bootWriteState'] = 'uncertain'
                    status['state'] = 'uncertain'
                if getattr(exc, 'slot_results', None) is not None:
                    status['slotResults'] = exc.slot_results
            elif created and status.get('bootWriteState') == 'written':
                # Both mirrored boots and the PREPARED journal are durable;
                # only local status/report persistence failed.
                status['state'] = 'recovery_required'
                status['journalCommitState'] = 'committed'
            elif selector_committed:
                status['state'] = 'recovery_required'
                status['requiresReboot'] = False
            status['error'] = '%s: %s' % (type(exc).__name__, exc)
            persisted = False
            if created:
                try:
                    _save_json(work, 'status.json', status)
                except Exception as save_exc:
                    status['persistenceError'] = '%s: %s' % (type(save_exc).__name__, save_exc)
                else:
                    persisted = True
            if created and persisted and not boot_write_started and not disk:
                # The failed status is durable and the mirrored boot writer was
                # never entered.  Re-read the journal while the update lock is
                # still held: only the exact pre-job snapshot with no reference
                # to this transaction permits removing the dead artifact trees.
                # Every read or identity mismatch preserves all of them, and a
                # cleanup failure must never replace the original error.
                try:
                    current_journal = _check_recovery(initial, old)
                    unreferenced = (
                        current_journal.record is None or
                        current_journal.record.transaction_uuid != uuid.UUID(tx).bytes)
                    if current_journal == journal and unreferenced:
                        job_retirement.retire_failed_prewrite_job(
                            tx, state_root=work.parent)
                except Exception:
                    pass
            raise SystemTransactionError(str(exc), status) from exc


def run_online_transaction(*, channel_url, signature_url, expected_channel,
                           sysroot_path, work_dir, updater_version=UPDATER_VERSION,
                           boot_tool_path=boot_candidate._DEFAULT_BOOT_TOOL_PATH,
                           dtb_helper_path=Path('/usr/libexec/armada/kshim-build-boot.py'),
                           trusted_key=signature.DEFAULT_TRUSTED_KEY):
    return _run_transaction(
        mode='online', channel_url=channel_url, signature_url=signature_url,
        expected_channel=expected_channel, sysroot_path=sysroot_path,
        work_dir=work_dir, updater_version=updater_version,
        boot_tool_path=boot_tool_path, dtb_helper_path=dtb_helper_path,
        trusted_key=trusted_key)


def run_rollback_transaction(*, expected_checksum, sysroot_path, work_dir,
                             boot_tool_path=boot_candidate._DEFAULT_BOOT_TOOL_PATH,
                             dtb_helper_path=Path('/usr/libexec/armada/kshim-build-boot.py')):
    return _run_transaction(
        mode='rollback', expected_checksum=expected_checksum,
        sysroot_path=sysroot_path, work_dir=work_dir,
        boot_tool_path=boot_tool_path, dtb_helper_path=dtb_helper_path)
