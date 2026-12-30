# SPDX-License-Identifier: GPL-2.0-or-later
"""GT9976N stream and fallback tests without stock binaries or a touchscreen."""
from contextlib import contextmanager
import errno
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
BRIDGE = ROOT / 'system_files/usr/libexec/armada/wuji-touch'
MODULES = ROOT / 'packages/kernel/overlays/wuji-dvt2/modules'
with patch.dict(sys.modules), patch.object(sys, 'path', [str(BRIDGE), *sys.path]):
    for name in ('bridge', 'capture', 'events', 'sandbox'):
        sys.modules.pop(name, None)
    import bridge
    import capture
    import sandbox
    from events import Frames


def finger(slot, x, y, tracking_id=None):
    events = [(3, 47, slot)]
    if tracking_id is not None:
        events.append((3, 57, tracking_id))
    return events + [(3, 53, x), (3, 54, y)]


class ContactTests(unittest.TestCase):
    def packet(self, state, events, seq=81):
        with patch.object(capture.fcntl, 'ioctl') as submit:
            capture.respond(11, seq, state, events)
        args = submit.call_args.args
        self.assertEqual(args[:2], (11, 0x40305702))
        return struct.unpack('<II20H', args[2])

    def test_crossing_and_separate_lifts_keep_the_reported_slots(self):
        state = Frames()
        first = [(1, 330, 1)] + finger(0, 200, 500, 101) + finger(9, 15000, 20500, 102)
        p = self.packet(state, first + [(0, 0, 0)])
        self.assertEqual(p[:4], (81, 513, 200, 500))
        self.assertEqual(p[-2:], (15000, 20500))
        p = self.packet(state, finger(0, 15000, 20500) + finger(9, 200, 500) + [(0, 0, 0)], 82)
        self.assertEqual(p[:4], (82, 513, 15000, 20500))
        self.assertEqual(p[-2:], (200, 500))
        p = self.packet(state, [(3, 47, 0), (3, 57, -1)] + finger(9, 300, 620) + [(0, 0, 0)], 83)
        self.assertEqual(p[:4], (83, 512, 0, 0))
        self.assertEqual(p[-2:], (300, 620))
        p = self.packet(state, [(1, 330, 0), (3, 47, 9), (3, 57, -1), (0, 0, 0)], 84)
        self.assertEqual(p, (84,) + (0,) * 21)
        self.assertEqual(self.packet(state, [], 85), (85,) + (0,) * 21)

    def test_all_ten_slots(self):
        row = [(1, 330, 1)]
        for i in range(10):
            row += finger(i, i * 1000, i * 2000, i + 1)
        p = self.packet(Frames(), row + [(0, 0, 0)])
        self.assertEqual(p[:2], (81, 1023))
        self.assertEqual(p[-2:], (9000, 18000))

    def test_invalid_report_never_reaches_driver(self):
        with patch.object(capture.fcntl, 'ioctl') as submit:
            for events in [finger(0, 3, 4, 1)[:-1], [(3, 47, 0), (3, 57, -1)],
                           finger(2, 1, 1, 7) + finger(3, 1, 1, 7), finger(10, 0, 0, 1),
                           finger(1, -1, 3, 9), finger(1, 3, 25600, 9),
                           finger(0, 16000, 0, 1), finger(0, 5, 3, 0), [(1, 116, 1)]]:
                with self.subTest(events=events), self.assertRaises(ValueError):
                    capture.respond(11, 12, Frames(), [(1, 330, 1)] + events + [(0, 0, 0)])
            submit.assert_not_called()

    def test_held_then_missing_report(self):
        state = Frames()
        self.packet(state, [(1, 330, 1)] + finger(1, 140, 40, 3) + [(0, 0, 0)])
        with self.assertRaises(ValueError):
            self.packet(state, [])

    def test_suspend_reopens_and_waits_for_a_new_stream(self):
        with patch.object(capture.fcntl, 'ioctl', side_effect=BrokenPipeError()):
            with self.assertRaises(capture.NativeStreamEnded):
                capture.respond(11, 12, Frames(), [])
        with patch.object(bridge, 'run_stream', side_effect=[capture.NativeStreamEnded, None]) as run, \
             patch.object(bridge.time, 'sleep'):
            bridge.run_decoder(Path('/run'), True)
        self.assertEqual(run.call_count, 2)

    def test_claim_waits_for_idle(self):
        with patch.object(capture.fcntl, 'ioctl', side_effect=[BlockingIOError(errno.EAGAIN, ''), 0]):
            self.assertFalse(capture.claim_native(9))
            self.assertTrue(capture.claim_native(9))


class StartupTests(unittest.TestCase):
    def test_reject_unpinned_inputs(self):
        with self.assertRaises(RuntimeError):
            sandbox.supports_native(b'unknown')
        with patch.object(sandbox, 'region_decoder_sha', sandbox.sha(b'test')):
            with self.assertRaises(RuntimeError):
                sandbox.unpack(None, b'unknown archive', b'test')

    def test_both_modes_are_sandboxed(self):
        for native, mode in [(False, 'stream'), (True, 'native-stream')]:
            command = sandbox.sandbox('/work', native)
            self.assertEqual(command[-1], mode)
            self.assertIn('--unshare-all', command)
            self.assertNotIn(capture.NATIVE_DEVICE, command)

    @contextmanager
    def profile(self, compatible):
        with tempfile.TemporaryDirectory() as d:
            dt = Path(d)
            touch = dt / 'touchscreen'
            for path, data in [
                (dt/'compatible', b'lenovo,wuji\0qcom,kaanapali\0'),
                (dt/'chosen/armada,boot-stage', b'os\0'),
                (dt/'soc@0/display-subsystem@9800000/dsi@9ac0000/panel@0/compatible',
                 b'lenovo,wuji-rm693a0-dvt2\0'),
                (touch/'compatible', compatible),
            ]:
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(data)
            with patch.multiple(capture, DT=dt, TOUCH=touch), \
                 patch.multiple(bridge, BASE=dt/'usr', PROFILE=dt/'var/stock-runtime.tar.gz'), \
                 patch.object(bridge.signal, 'signal'), \
                 patch.object(bridge, 'read_input', side_effect=lambda p, **kw: p.read_bytes()):
                yield dt

    def test_local_decoder_on_native_board_no_uinput_or_modprobe(self):
        tempdir = tempfile.TemporaryDirectory
        with self.profile(capture.NATIVE_COMPAT) as dt, \
             patch.object(bridge.tempfile, 'TemporaryDirectory', side_effect=lambda **kw: tempdir(dir=dt)), \
             patch.object(bridge, 'unpack') as unpack, patch.object(capture, 'ready') as ready, \
             patch.object(bridge, 'run_decoder') as run, patch.object(bridge.subprocess, 'run') as load, \
             patch.object(sandbox, 'region_decoder_sha', sandbox.sha(b'new')):
            (dt/'usr').mkdir()
            (dt/'usr/decoder-stream').write_bytes(b'old')
            (dt/'var').mkdir()
            (dt/'var/stock-runtime.tar.gz').write_bytes(b'archive')
            (dt/'var/decoder-stream').write_bytes(b'new')
            bridge.main()
            ready.assert_called_once_with(True)
            load.assert_not_called()
            self.assertEqual(unpack.call_args.args[1:], (b'archive', b'new'))
            self.assertTrue(run.call_args.args[1])

    def test_legacy_helper_keeps_native_driver_in_control(self):
        with self.profile(capture.NATIVE_COMPAT) as dt, \
             patch.object(sandbox, 'legacy_decoder_sha', sandbox.sha(b'old')), \
             patch.object(bridge, 'run_decoder') as run:
            (dt/'usr').mkdir()
            (dt/'usr/decoder-stream').write_bytes(b'old')
            bridge.main()
            run.assert_not_called()

    def test_legacy_board_keeps_uinput(self):
        tempdir = tempfile.TemporaryDirectory
        with self.profile(capture.LEGACY_COMPAT) as dt, \
             patch.object(bridge.tempfile, 'TemporaryDirectory', side_effect=lambda **kw: tempdir(dir=dt)), \
             patch.object(bridge, 'unpack'), patch.object(capture, 'ready') as ready, \
             patch.object(bridge, 'run_decoder') as run, patch.object(bridge.subprocess, 'run') as load, \
             patch.object(bridge, 'MODULE_STATE', dt/'module'):
            (dt/'usr').mkdir()
            (dt/'usr/decoder-stream').write_bytes(b'old')
            (dt/'var').mkdir()
            (dt/'var/stock-runtime.tar.gz').write_bytes(b'archive')
            params = dt/'module/parameters'
            params.mkdir(parents=True)
            for name in ('metadata_only', 'capabilities_only'):
                (params/name).write_text('N')
            bridge.main()
            ready.assert_called_once_with(False)
            load.assert_not_called()
            self.assertFalse(run.call_args.args[1])

    def test_recovery_never_opens_sensor(self):
        with self.profile(capture.NATIVE_COMPAT) as dt, patch.object(capture, 'ready') as ready:
            (dt/'chosen/armada,boot-recovery').touch()
            with self.assertRaises(RuntimeError):
                bridge.main()
            ready.assert_not_called()

    @unittest.skipUnless(shutil.which('cc'), 'C compiler unavailable')
    def test_native_fallback(self):
        with tempfile.TemporaryDirectory() as tmp:
            exe = Path(tmp) / 'replay'
            subprocess.run(['cc', '-O2', '-Wall', '-Wextra', '-Werror', '-I', MODULES,
                            ROOT/'tests/wuji-thp-replay.c', MODULES/'wuji-gt9976n-thp.c',
                            '-o', exe], check=True)
            subprocess.run([exe], check=True)


class RegionBridgeTests(unittest.TestCase):
    def decoder(self, replies, send=None):
        decoder = bridge.Decoder.__new__(bridge.Decoder)
        decoder.ready = True
        decoder.set_region = send
        decoder.first_region = decoder.last_region = None
        decoder.write = Mock()
        decoder.expect = Mock(side_effect=replies)
        return decoder

    def test_transmits_command_before_skipping_failed_frame(self):
        send = Mock()
        decoder = self.decoder([b'REGION 7977 3', b'WAIT 7977', b'MT 7978'], send)
        self.assertIsNone(decoder.frame(b'raw', 7977))
        send.assert_called_once_with(3)
        self.assertEqual(decoder.frame(b'next', 7978), [])

    def test_rejects_unrequested_wait_and_legacy_controller_writes(self):
        for line in (b'WAIT 5', b'REGION 5 3', b'REGION 4 0', b'REGION 5 2'):
            with self.subTest(line=line):
                with self.assertRaises(RuntimeError):
                    self.decoder([line]).frame(b'raw', 5)

    def test_cold_frequency_retry_requests_the_reported_target(self):
        send = Mock()
        decoder = self.decoder([b'REGION 1 0', b'WAIT 1', b'WAIT 2',
                                b'REGION 16 1', b'WAIT 16'], send)
        decoder.ready = False
        for seq in (1, 2, 16):
            self.assertIsNone(decoder.frame(b'raw', seq))
        self.assertEqual([call.args for call in send.call_args_list], [(0,), (1,)])

    def test_propagates_actual_transport_failure(self):
        send = Mock(side_effect=OSError(errno.EIO, 'SPI failure'))
        decoder = self.decoder([b'REGION 5 3', b'WAIT 5'], send)
        with self.assertRaisesRegex(OSError, 'SPI failure'):
            decoder.frame(b'raw', 5)
        self.assertEqual(decoder.expect.call_count, 1)

    def test_controller_payload_is_a_single_u32(self):
        with patch.object(capture.fcntl, 'ioctl') as ioctl:
            capture.set_region(9, 3)
        ioctl.assert_called_once_with(9, 0x40045701, b'\x03\x00\x00\x00')

    def test_suspend_releases_reader_and_reinitializes(self):
        with patch.object(capture.fcntl, 'ioctl', side_effect=BrokenPipeError(errno.EPIPE, '')):
            with self.assertRaises(capture.NativeStreamEnded):
                capture.set_region(9, 0)

    def test_false_hold_is_bounded_after_region_wait(self):
        down = [(1, 330, 1), (3, 47, 0), (3, 57, 11),
                (3, 53, 1000), (3, 54, 2000), (0, 0, 0)]
        source = Mock(meta=b'', fd=9)
        source.frame.side_effect = [(b'', 1, 10), (b'', 2, 10), (b'', 3, 100_000_010)]
        decoder = Mock(ready=True)
        decoder.frame.side_effect = [[], down, None]
        with patch.object(bridge, 'Decoder', return_value=decoder), \
             patch.object(capture, 'claim_native', return_value=True), \
             patch.object(capture.fcntl, 'ioctl') as submit, \
             patch.object(bridge.time, 'monotonic_ns', return_value=10):
            with self.assertRaisesRegex(RuntimeError, 'Goodix region did not settle'):
                bridge.forward(source, object())
        self.assertEqual(submit.call_count, 1)
        self.assertEqual(capture.SNAPSHOT.unpack(submit.call_args.args[2])[:4], (2, 1, 1000, 2000))


if __name__ == '__main__':
    unittest.main(verbosity=2)
