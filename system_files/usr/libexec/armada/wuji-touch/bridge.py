"""Forward verified live GT9976N reports to the Wuji display."""
from contextlib import closing
import hashlib
import os
from pathlib import Path
import select
import signal
import stat
import struct
import sys
import subprocess
import tempfile
import time

BASE = Path('/usr/libexec/armada/wuji-touch')
import capture
from events import Frames, open_panel, send
from sandbox import sandbox, unpack
MODULE_STATE = Path('/sys/module/wuji_thp_capture')
PROFILE = Path('/var/lib/armada/wuji-touch/stock-runtime.tar.gz')
INFO_SHA = 'd4507c32db185f5bb789779f118c30472a0dfc5e12a18453e349c79b582e6022'
VERSION_SHA = 'bcc5e725ba1bbbf570ca127805eded05344aad5992cc1592ebb955e331b9f1b0'
PERIOD_NS = 95_000_000


def require(ok, message):
    if not ok:
        raise RuntimeError(message)


def sha(data):
    return hashlib.sha256(data).hexdigest()


class LiveSource:
    def __init__(self, fd):
        self.fd = fd
        self.meta = self.read()
        self.seq, self.stamp = capture.verify(self.meta, True, 0, 0)
        info = self.meta[44:]
        require(len(self.meta) == 556 and sha(self.meta[16:44]) == VERSION_SHA and
                sha(info[:25] + info[27:227]) == INFO_SHA, 'Unexpected Goodix profile')
        self.sensor = 0

    def read(self):
        return os.read(self.fd, capture.HEADER.size + capture.MAX_FRAME)

    def frame(self):
        record = self.read()
        seq, stamp = capture.verify(record, False, self.seq, self.stamp)
        require(len(record) == 3418 and record[16] == 128 and record[26] == 7 and
                sum(struct.unpack_from('<1699H', record, 16)) ==
                int.from_bytes(record[-4:], 'little'), 'Invalid Goodix frame')
        (sensor,) = struct.unpack_from('<H', record, 17)
        # The driver holds only the most recent sample while the decoder
        # initializes. Start at the first fresh frame, then require continuity.
        if self.seq:
            require(seq == self.seq + 1 and sensor == (self.sensor + 1) & 0xffff,
                    f'Goodix stream gap: IRQ {self.seq}->{seq}, sensor {self.sensor}->{sensor}')
        require(0 < stamp - self.stamp < (40_000_000 if self.seq else 1_500_000_000) and
                0 <= time.monotonic_ns() - stamp < PERIOD_NS, 'Goodix stream stalled')
        self.seq, self.stamp, self.sensor = seq, stamp, sensor
        return record, seq, stamp


class Decoder:
    def __init__(self, child, meta):
        self.child = child
        self.buffer = bytearray()
        self.ready = False
        self.warm = 0
        os.set_blocking(child.stdin.fileno(), False)
        self.write(meta)
        self.expect(lambda line: line == b'CONFIG: cold IIR 0:0:0 scratch=0:0:0', 2)

    def write(self, record):
        require(self.child.stdin.write(record) == len(record), 'Decoder pipe blocked')

    def expect(self, match, timeout):
        end = time.monotonic() + timeout
        while True:
            offset = self.buffer.find(b'\n')
            if offset < 0:
                left = end - time.monotonic()
                require(left > 0 and select.select([self.child.stdout], [], [], left)[0],
                        'Decoder response timeout')
                chunk = os.read(self.child.stdout.fileno(), 4096)
                require(chunk and len(self.buffer) + len(chunk) <= 8192, 'Decoder closed or response too large')
                self.buffer.extend(chunk)
                continue
            row = bytes(self.buffer[:offset])
            del self.buffer[:offset + 1]
            require(len(row) <= 1024 and time.monotonic() < end, 'Invalid decoder line')
            if row.startswith(b'REQUEST '):
                require(row.endswith(b' (not sent)'), 'Unexpected controller request')
            if row == b'STREAM: ready':
                self.ready = True
            if match(row):
                return row

    def frame(self, record, seq):
        self.write(record)
        row = self.expect(lambda line: line.startswith((b'MT ', b'WARM ')), .2)
        kind, reported_seq, *values = row.split()
        require(int(reported_seq) == seq, 'Out-of-order decoder response')
        if kind == b'WARM':
            require(not self.ready and self.warm < 8 and
                    values == [b'status=4', b'stage=5/64', b'ready=0'],
                    'Unexpected decoder warm-up event')
            self.warm += 1
            return None
        require(self.ready and len(values) <= 42, 'Unqualified touch report')
        return [tuple(map(int, value.split(b':'))) for value in values]


def forward(source, child, panel):
    decoder = Decoder(child, source.meta)
    translated = Frames()
    ready = False
    try:
        while True:
            record, seq, sample_ns = source.frame()
            report = decoder.frame(record, seq)
            if report is None:
                continue
            require(time.monotonic_ns() - sample_ns < PERIOD_NS, 'Stale decoded touch')
            rows = translated.convert(report)
            if not ready:
                if not translated.active:
                    ready = True
                    print('GT9976N ready, registered direct touchscreen', flush=True)
                continue
            send(panel, rows)
    finally:
        if ready:
            send(panel, translated.release())


def stop(_signal, _frame):
    raise SystemExit(0)


def main():
    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    dt = capture.DT
    require((dt/'compatible').read_bytes() == b'lenovo,wuji\0qcom,kaanapali\0' and
            (dt/'chosen/armada,boot-stage').read_bytes() == b'os\0' and
            not (dt/'chosen/armada,boot-recovery').exists() and
            (dt/'soc@0/display-subsystem@9800000/dsi@9ac0000/panel@0/compatible').read_bytes()
            == b'lenovo,wuji-rm693a0-dvt2\0', 'Outside the verified Wuji DVT2 boot')
    fd = os.open(PROFILE, os.O_RDONLY | os.O_NOFOLLOW)
    with os.fdopen(fd, 'rb') as bundle:
        info = os.fstat(bundle.fileno())
        require(stat.S_ISREG(info.st_mode) and info.st_uid == 0 and not info.st_mode & 0o077 and
                0 < info.st_size <= 4_000_000, 'Invalid same-device private profile')
        profile = bundle.read(4_000_001)
    with tempfile.TemporaryDirectory(dir='/run/wuji-touch', prefix='decoder-') as folder:
        work = Path(folder)/'work'
        work.mkdir()
        unpack(work, profile, (BASE/'decoder-stream').read_bytes())
        if not MODULE_STATE.exists():
            subprocess.run(['/usr/bin/modprobe', 'wuji-thp-capture'], check=True, timeout=8)
        capture.ready()
        for name in ('metadata_only', 'capabilities_only'):
            require((MODULE_STATE/'parameters'/name).read_text().strip() == 'N',
                    'Diagnostic-only module mode')
        # UInput waits for udev. Finish creating it before the sensor
        # can fill its single pending slot.
        with closing(open_panel('Armada Wuji GT9976N')) as panel, \
             subprocess.Popen(sandbox(work), stdin=subprocess.PIPE,
                              stdout=subprocess.PIPE, bufsize=0) as child:
            try:
                fd = os.open(capture.DEVICE, os.O_RDONLY | os.O_NOFOLLOW)
                try:
                    forward(LiveSource(fd), child, panel)
                finally:
                    os.close(fd)
            finally:
                if child.poll() is None:
                    child.terminate()
                    try:
                        child.wait(timeout=2)
                    except subprocess.TimeoutExpired:
                        child.kill()
                        child.wait(timeout=2)


if __name__ == '__main__':
    main()
