"""Validate the GT9976N character-device ABI."""
import os
from pathlib import Path
import stat
import struct

DEVICE = '/dev/wuji-thp-capture'
DT = Path('/sys/firmware/devicetree/base')
SPI = DT/'soc@0/geniqup@1ac0000/spi@1a80000'
TOUCH = SPI/'touchscreen@0'
HEADER = struct.Struct('<IIQ')
VERSION_SIZE = 28
INFO_SIZE = 512
MAX_FRAME = 10232


def ready():
    if os.geteuid() != 0:
        raise RuntimeError('The GT9976N stream requires root')
    if ((DT/'compatible').read_bytes() != b'lenovo,wuji\0qcom,kaanapali\0' or
        (DT/'chosen/armada,boot-stage').read_bytes() != b'os\0' or
        (DT/'chosen/armada,boot-recovery').exists() or
        (TOUCH/'compatible').read_bytes() != b'lenovo,tb324zc-gt9976n-thp\0' or
        (SPI/'status').read_bytes() != b'okay\0'):
        raise RuntimeError('Not the TB324ZC normal capture boot')
    type_ = (DT/'soc@0/display-subsystem@9800000/dsi@9ac0000/panel@0/compatible').read_bytes()
    if type_ != b'lenovo,wuji-rm693a0-dvt2\0':
        raise RuntimeError('Not the DVT2 panel')
    node = Path(DEVICE).lstat()
    if not stat.S_ISCHR(node.st_mode) or node.st_uid or stat.S_IMODE(node.st_mode) != 0o400:
        raise RuntimeError('Unexpected capture node')


def verify(record, metadata, prior_sequence, prior_time):
    if len(record) < HEADER.size:
        raise RuntimeError('Short capture record')
    seq, size, timestamp = HEADER.unpack_from(record)
    data = record[HEADER.size:]
    if len(data) != size or timestamp < prior_time:
        raise RuntimeError('Length or time mismatch in capture')
    if metadata:
        if seq != 0 or size != VERSION_SIZE + INFO_SIZE or data[10:15] != b'9976N':
            raise RuntimeError('Missing GT9976N version/capabilities record')
        info = data[VERSION_SIZE:]
        n = int.from_bytes(info[:2], 'little')
        if not 14 <= n <= INFO_SIZE or info[3] not in (1, 2):
            raise RuntimeError('Unknown hardware capability format')
        if sum(info[:n-2]) & 0xffff != int.from_bytes(info[n-2:n], 'little'):
            raise RuntimeError('Hardware capability checksum mismatch')
    else:
        if not 22 <= size <= MAX_FRAME or seq <= prior_sequence:
            raise RuntimeError('Unexpected frame order or size')
        if (sum(data[:14]) != int.from_bytes(data[14:16], 'little') or
            size != int.from_bytes(data[3:5], 'little') or data[1:3] != data[-6:-4]):
            raise RuntimeError('Invalid sensor frame')
    return seq, timestamp
