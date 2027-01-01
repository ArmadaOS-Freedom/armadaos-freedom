"""Forward verified live GT9976N reports to the Wuji display."""
from contextlib import ExitStack, closing
import hashlib
import os
from pathlib import Path
import select
import signal
import stat
import struct
import subprocess
import tempfile
import time

import capture
from events import Frames, open_panel, send
from sandbox import sandbox, supports_native, unpack

BASE = Path(__file__).resolve().parent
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
    def __init__(self, fd, native=False):
        self.fd = fd
        self.native = native
        self.meta = self.read()
        self.seq, self.stamp = capture.verify(self.meta, True, 0, 0)
        info = self.meta[44:]
        require(len(self.meta) == 556 and sha(self.meta[16:44]) == VERSION_SHA and
                sha(info[:25] + info[27:227]) == INFO_SHA, 'Unexpected Goodix profile')
        self.sensor = 0

    def read(self):
        try:
            return os.read(self.fd, capture.HEADER.size + capture.MAX_FRAME)
        except BrokenPipeError as error:
            if not self.native:
                raise
            raise capture.NativeStreamEnded from error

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
    def __init__(self, child, meta, set_region=None):
        self.child = child
        self.set_region = set_region
        self.first_region = self.last_region = None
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
                require(chunk, 'Goodix decoder closed its output')
                require(len(self.buffer) + len(chunk) <= 8192, 'Decoder response too large')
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
        while True:
            row = self.expect(lambda line: line.startswith((b'MT ', b'WARM ', b'REGION ', b'WAIT ')), .2)
            kind, reported_seq, *values = row.split()
            require(int(reported_seq) == seq, 'Out-of-order decoder response')
            if kind != b'REGION':
                break
            require(self.set_region and self.last_region != seq and values in ([b'0'], [b'1'], [b'3']),
                    'Invalid Goodix region request')
            self.set_region(int(values[0]))
            if self.first_region is None:
                self.first_region = seq
            self.last_region = seq
        if kind == b'WAIT':
            start = self.last_region if self.ready else self.first_region
            limit = 16 if self.ready else 64
            require(start is not None and seq - start <= limit and not values,
                    'Invalid Goodix frequency transition event')
            return None
        if kind == b'WARM':
            require(not self.ready and self.warm < 8 and
                    values == [b'status=4', b'stage=5/64', b'ready=0'],
                    'Unexpected decoder warm-up event')
            self.warm += 1
            return None
        require(self.ready and len(values) <= 42, 'Unqualified touch report')
        return [tuple(map(int, value.split(b':'))) for value in values]


def forward(source, child):
    decoder = Decoder(child, source.meta, lambda value: capture.set_region(source.fd, value))
    translated = Frames()
    ready = False
    last_good = first = None
    while True:
        frame, seq, sample = source.frame()
        if first is None:
            first = sample
        events = decoder.frame(frame, seq)
        if events is None:
            if last_good is not None:
                require(sample - last_good < PERIOD_NS, 'Goodix region did not settle')
            else:
                require(sample - first < 750_000_000, 'Goodix start did not settle')
            continue
        require(0 <= time.monotonic_ns() - sample < PERIOD_NS, 'Stale Goodix report')
        last_good = sample
        if not ready:
            translated.convert(events)
            if not translated.active and capture.claim_native(source.fd):
                ready = True
                print('GT9976N ready, single SPI device', flush=True)
            continue
        capture.respond(source.fd, seq, translated, events)


def forward_legacy(source, child, panel):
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


def read_input(path, *, private=False):
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, 'rb') as stream:
        info = os.fstat(fd)
        require(stat.S_ISREG(info.st_mode) and info.st_uid == 0 and
                not info.st_mode & (0o077 if private else 0o022) and
                0 < info.st_size <= 4_000_000, 'Invalid Goodix input file')
        return stream.read(4_000_001)


def run_stream(work, native):
    with ExitStack() as stack:
        # Bring up the panel before starting the decoder or collecting samples.
        if native:
            fd = capture.open_native()
        else:
            panel = stack.enter_context(closing(open_panel('Armada Wuji GT9976N')))
            fd = os.open(capture.DEVICE, os.O_RDONLY | os.O_NOFOLLOW)
        child = None
        try:
            child = stack.enter_context(subprocess.Popen(
                sandbox(work, native), stdin=subprocess.PIPE, stdout=subprocess.PIPE, bufsize=0))
            source = LiveSource(fd, native)
            if native:
                forward(source, child)
            else:
                forward_legacy(source, child, panel)
        finally:
            os.close(fd)
            if child is not None and child.poll() is None:
                child.terminate()
                try:
                    child.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    child.kill()
                    child.wait(timeout=2)


def run_decoder(work, native):
    while True:
        try:
            return run_stream(work, native)
        except capture.NativeStreamEnded:
            # A display power transition invalidates the current stream.
            time.sleep(.25)


def main():
    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    dt = capture.DT
    require((dt/'compatible').read_bytes() == b'lenovo,wuji\0qcom,kaanapali\0' and
            (dt/'chosen/armada,boot-stage').read_bytes() == b'os\0' and
            not (dt/'chosen/armada,boot-recovery').exists() and
            (dt/'soc@0/display-subsystem@9800000/dsi@9ac0000/panel@0/compatible').read_bytes()
            == b'lenovo,wuji-rm693a0-dvt2\0', 'Outside the verified Wuji DVT2 boot')
    compatible = (capture.TOUCH/'compatible').read_bytes()
    native = compatible == capture.NATIVE_COMPAT
    require(native or compatible == capture.LEGACY_COMPAT, 'Unknown Wuji touchscreen')

    local = PROFILE.with_name('decoder-stream')
    packaged = BASE/'decoder-stream'
    path = local if local.exists() and (native or not packaged.exists()) else packaged
    decoder = read_input(path)
    if native and not supports_native(decoder):
        print('Keeping native touch: decoder lacks native stream support', flush=True)
        return

    with tempfile.TemporaryDirectory(dir='/run/wuji-touch', prefix='decoder-') as folder:
        work = Path(folder)/'work'
        work.mkdir()
        unpack(work, read_input(PROFILE, private=True), decoder)
        if not native and not MODULE_STATE.exists():
            subprocess.run(['/usr/bin/modprobe', 'wuji-thp-capture'], check=True, timeout=8)
        capture.ready(native)
        if not native:
            for name in ('metadata_only', 'capabilities_only'):
                require((MODULE_STATE/'parameters'/name).read_text().strip() == 'N',
                        'Diagnostic-only module mode')
        run_decoder(work, native)


if __name__ == '__main__':
    main()
