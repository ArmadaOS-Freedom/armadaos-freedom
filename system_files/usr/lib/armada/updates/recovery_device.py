from contextlib import contextmanager
import os
from pathlib import Path
import stat
import struct
import subprocess

from .models import RECOVERY_PROFILES
from .recovery_layout import SIZE, RecoveryLayoutError


# sysfs names of the internal UFS host controller: Y700 (SM8750/SM8850) `<addr>.ufs`, TB710FU (SM8650)
# `<addr>.ufshc`.  The shared test for every caller that locates the internal medium by its controller.
UFS_CONTROLLER_SUFFIXES = ('.ufs', '.ufshc')


def is_ufs_controller(name):
    """True when a sysfs path component names an internal UFS host controller."""
    return isinstance(name, str) and name.endswith(UFS_CONTROLLER_SUFFIXES)


def _require(condition, message):
    if not condition:
        raise RecoveryLayoutError(message)


def _fabl_disk_boot(chosen, board):
    if board != 2:
        return False
    try:
        version = (chosen / 'armada,fabl-version').read_bytes()
    except FileNotFoundError:
        return False
    return (version == struct.pack('>I', 1) and
            (chosen / 'armada,boot-source').read_bytes() == b'armada_boot\0' and
            (chosen / 'armada,root-medium').read_bytes() == b'internal\0' and
            (chosen / 'armada,boot-stage').read_bytes() == b'os\0')


def locate_recovery_partition(*, require_edl=False):
    dt = Path('/proc/device-tree')
    compatible = (dt / 'compatible').read_bytes().split(b'\0')
    # A device tree may report more than one compatible name for the same
    # board (TB323FU answers to both lenovo,baldur and lenovo,tb323fu), so the
    # board identity is collected as a set.  Two matches collapse to one board;
    # genuinely different boards stay ambiguous and are refused.
    matches = {board for alias, socs, board in RECOVERY_PROFILES
               if alias in compatible and any(soc in compatible for soc in socs)}
    _require(len(matches) == 1, 'Unsupported board')
    board = next(iter(matches))
    chosen = dt / 'chosen'
    if require_edl:
        _require((chosen / 'kshim,edl-request-version').read_bytes() == struct.pack('>I', 1),
                 'Installed launcher does not support Linux EDL requests')
    # FABL loads from internal ARMADA_BOOT without reading kShimC settings.
    if require_edl or not _fabl_disk_boot(chosen, board):
        report = (chosen / 'kshim,settings-v1').read_bytes()
        _require(len(report) == 64, 'Missing native settings report')
        v = struct.unpack('>16I', report)
        _require(v[0] == 1 and v[1] == board and v[2] == 0 and v[3] == 0 and v[4] == 0 and
                 v[5] == 1 and v[12] == 0 and v[13] == 1,
                 'Launcher has not verified usable internal settings')
    result = subprocess.run(['blkid', '-t', 'PARTLABEL=ARMADA_BACKUP', '-o', 'device'],
                            capture_output=True, text=True, check=True)
    candidates = []
    for name in result.stdout.splitlines():
        dev = Path(name).resolve()
        info = dev.stat()
        _require(stat.S_ISBLK(info.st_mode), 'Backup path is not a block device')
        node = Path('/sys/dev/block/%d:%d' % (os.major(info.st_rdev), os.minor(info.st_rdev))).resolve()
        if not any(is_ufs_controller(part) for part in node.parts):
            continue
        _require((node / 'partition').is_file() and int((node / 'size').read_text()) * 512 == SIZE,
                 'Internal backup partition is not exactly 2GiB')
        block = int((node.parent / 'queue/logical_block_size').read_text())
        _require(block in (512, 4096), 'Unsupported logical block size')
        part_uuid = subprocess.check_output(['blkid', '-s', 'PARTUUID', '-o', 'value', str(dev)], text=True).strip()
        candidates.append((dev, part_uuid, board, info.st_rdev))
    _require(len(candidates) == 1, 'Expected one internal UFS ARMADA_BACKUP partition')
    return candidates[0]


@contextmanager
def open_recovery(*, writable=False):
    if type(writable) is not bool:
        raise TypeError('writable must be bool')
    dev, part_uuid, board, expected_rdev = locate_recovery_partition(require_edl=False)
    flags = (os.O_RDWR if writable else os.O_RDONLY) | os.O_CLOEXEC | os.O_NOFOLLOW
    fd = os.open(str(dev), flags)
    try:
        info = os.fstat(fd)
        _require(stat.S_ISBLK(info.st_mode) and info.st_rdev == expected_rdev,
                 'Backup path is not a block device')
        yield (fd, part_uuid, board)
    finally:
        os.close(fd)
