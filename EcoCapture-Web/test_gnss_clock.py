"""SP-17: Linux's clock from the GNSS time pulse (gnss_clock.py, TelemetryBridge.call_timed)."""
import asyncio
import calendar
import json
import struct
import unittest
from unittest import mock

import msgpack

import gnss_clock as gc
import telemetry_bridge
from telemetry_bridge import TelemetryBridge


def nav(year, month, day, hour, minute, second, itow, nano=0, valid=7):
    p = bytearray(92)
    struct.pack_into('<IHBBBBBB', p, 0, itow, year, month, day, hour, minute, second, valid)
    struct.pack_into('<i', p, 16, nano)
    return bytes(p)


# 2026-12-05 15:31:00 UTC is a Saturday: the GPS week began 2026-11-29 00:00:00 GPS = 2026-11-28 23:59:42 UTC
# (18 leap seconds), so iTOW = 6 days 15:31:18.
UTC = calendar.timegm((2026, 12, 5, 15, 31, 0))
ITOW = (6 * 86400 + 15 * 3600 + 31 * 60 + 18) * 1000
BASE = calendar.timegm((2026, 11, 28, 23, 59, 42))
PERIOD = 997345     # the MCU clock runs ~0.27% slow


def reply(age_us, itow=ITOW, period=PERIOD, us0=3_000_000_000):
    """logger.time's answer age_us MCU microseconds after the pulse of itow."""
    us = (us0 + age_us) % 2**32
    return [us, us // 1000, itow, us0, us0 // 1000, period, 42]


class ClockMath(unittest.TestCase):
    def test_week_base_from_a_nav_pvt(self):
        self.assertEqual(gc.gps_base(nav(2026, 12, 5, 15, 31, 0, ITOW)), (BASE, ITOW))
        # the epoch a few hundred ns before the second: the seconds field is one less, nano close to 1e9
        self.assertEqual(gc.gps_base(nav(2026, 12, 5, 15, 30, 59, ITOW, nano=999_999_700)), (BASE, ITOW))
        self.assertEqual(gc.gps_base(nav(2026, 12, 5, 15, 31, 0, ITOW + 100, nano=100_000_000)), (BASE, ITOW + 100))
        self.assertIsNone(gc.gps_base(nav(2026, 12, 5, 15, 31, 0, ITOW, valid=3)))  # not fully resolved

    def test_utc_at_the_answer(self):
        self.assertAlmostEqual(gc.pulse_utc(reply(0), (BASE, ITOW)), UTC, places=6)
        # half a GNSS second later is PERIOD/2 MCU microseconds
        self.assertAlmostEqual(gc.pulse_utc(reply(PERIOD // 2), (BASE, ITOW)), UTC + 0.5, delta=1e-6)
        # micros() wrapped since the pulse
        self.assertAlmostEqual(gc.pulse_utc(reply(400_000, us0=2**32 - 100_000), (BASE, ITOW)), UTC + 400_000 / PERIOD, places=6)
        self.assertIsNone(gc.pulse_utc(reply(6_000_000), (BASE, ITOW)))  # pulse lost for 6 s
        self.assertIsNone(gc.pulse_utc(reply(0, period=0), (BASE, ITOW)))  # rate not known yet
        self.assertIsNone(gc.pulse_utc([1, 1, 0, 0, 0, 0, 0], (BASE, ITOW)))  # nothing paired
        self.assertIsNone(gc.pulse_utc(reply(0), None))  # no fully resolved NAV-PVT yet

    def test_pair_across_a_week_boundary(self):
        end = 604_799_000
        base = (BASE, end)
        self.assertAlmostEqual(gc.pulse_utc(reply(0, itow=0), base), BASE + 604800, places=6)  # pulse already in the next week
        self.assertAlmostEqual(gc.pulse_utc(reply(0, itow=end), (BASE + 604800, 0)), BASE + end / 1000, places=6)

    def test_answer_time_takes_the_reply_bytes_off(self):
        t, trip = gc.answer_time(100.0, 100.004, 20, 80)
        self.assertAlmostEqual(trip, 0.004)
        wire = 100 * gc.UART_S
        self.assertAlmostEqual(t, 100.004 - 80 * gc.UART_S - (0.004 - wire) / 2)


class ClockDecisions(unittest.TestCase):
    def feed(self, clock, linux_minus_utc, trips, pad=True):
        for trip in trips + [0.02] * (gc.WINDOW - len(trips)) * pad:  # the rest: long trips, never the shortest
            got = UTC + 1 + linux_minus_utc + trip / 2 + (80 - 20) * gc.UART_S / 2
            self.assertTrue(clock.add_pulse(reply(PERIOD), got - trip, got, 20, 80, (BASE, ITOW)))

    def test_hours_behind_are_stepped_then_small_errors_go_to_the_pll(self):
        clock = gc.GnssClock()
        self.feed(clock, -6 * 3600 - 33 * 60, [0.004, 0.003, 0.009, 0.005])
        mode, offset = clock.decide(0)
        self.assertEqual(mode, 'step')
        self.assertAlmostEqual(offset, -6 * 3600 - 33 * 60, delta=0.001)
        self.assertIsNone(clock.decide(1))  # the samples went with the step
        self.feed(clock, 0.0021, [0.006, 0.0031, 0.012, 0.004])
        mode, offset = clock.decide(8)
        self.assertEqual(mode, 'pll')
        self.assertAlmostEqual(offset, 0.0021, delta=0.0002)  # the shortest trip's sample
        clock.applied('pll', True)
        self.assertEqual(clock.status()['mode'], 'pulse')
        self.assertEqual(clock.status()['pll_updates'], 1)

    def test_a_long_trip_is_not_used(self):
        clock = gc.GnssClock()
        self.feed(clock, 0.001, [0.05], pad=False)
        self.assertEqual(len(clock.samples), 0)

    def test_nav_pvt_arrival_without_a_pulse(self):
        clock = gc.GnssClock()
        base = (BASE, ITOW)
        # Linux 15 minutes behind (12/5 15:15 boot); NAV-PVTs reach Linux 60-160 ms after their epoch
        for k in range(30):
            arrived = UTC + k - 900 + 0.06 + (k % 5) * 0.025
            clock.add_nav(ITOW + k * 1000, base, arrived)
        mode, offset = clock.decide(100)
        self.assertEqual(mode, 'step')
        self.assertAlmostEqual(offset, -900 + 0.06 - gc.NAV_LATENCY_S, places=6)
        # within half a second: left alone (NTP or the pulse do better)
        clock = gc.GnssClock()
        for k in range(30):
            clock.add_nav(ITOW + k * 1000, base, UTC + k + 0.3)
        self.assertIsNone(clock.decide(100))
        self.assertEqual(clock.status()['mode'], 'nav')

    def test_pulse_samples_from_before_a_nav_step_are_dropped(self):
        # 12/6 power cycle: the boot clock was 2 h 39 min behind; the NAV-PVT way stepped it while the first pulse
        # window was half full, and that window then stepped it forward again by the same amount
        behind = -9546.26
        clock = gc.GnssClock()
        self.feed(clock, behind, [0.004] * 4, pad=False)
        for k in range(30):
            clock.add_nav(ITOW + k * 1000, (BASE, ITOW), UTC + k + behind + 0.06)
        mode, offset = clock.decide(100)
        self.assertEqual(mode, 'step')
        self.assertAlmostEqual(offset, behind + 0.06 - gc.NAV_LATENCY_S, places=6)
        self.assertEqual(len(clock.samples), 0)
        self.feed(clock, 0.0003, [0.004] * 4, pad=False)    # after the step
        self.assertIsNone(clock.decide(102))                # half a window
        self.feed(clock, 0.0003, [0.005] * 4, pad=False)
        mode, offset = clock.decide(110)
        self.assertEqual(mode, 'pll')
        self.assertAlmostEqual(offset, 0.0003, delta=0.0002)

    def test_ntp_stepping_the_clock_after_the_samples_is_not_added_again(self):
        # SP-27, 12/9: the boot clock was 3 h 53 min behind; the pulse window measured that, then systemd-timesyncd
        # set the clock from NTP before the window was used, and the step added the same 3 h 53 min again (15:53)
        behind = -13954.5
        wall = [0.0]
        clock = gc.GnssClock(wall=lambda: wall[0])
        self.feed(clock, behind, [0.004] * 4)
        wall[0] = -behind + 0.03            # NTP: the clock forward by what it lost, give or take its 30 ms
        mode, offset = clock.decide(10)
        self.assertEqual(mode, 'pll')       # what is left is NTP's own error, not the hours again
        self.assertAlmostEqual(offset, 0.03, delta=0.0002)
        self.assertEqual(clock.status()['moved'], 1)
        # untouched wall clock: nothing moved, the step as before
        clock = gc.GnssClock(wall=lambda: 5.0)
        self.feed(clock, behind, [0.004] * 4)
        self.assertEqual(clock.decide(10), ('step', mock.ANY))
        self.assertEqual(clock.status()['moved'], 0)

    def test_ntp_stepping_the_clock_under_the_nav_pvt_way(self):
        behind = -900.0
        wall = [0.0]
        clock = gc.GnssClock(wall=lambda: wall[0])
        for k in range(30):
            if k == 20:
                wall[0] = -behind           # NTP set the clock between two NAV-PVTs
            arrived = UTC + k + 0.06 + (behind if k < 20 else 0)
            clock.add_nav(ITOW + k * 1000, (BASE, ITOW), arrived)
        self.assertIsNone(clock.decide(100))  # the clock is right now: no step
        self.assertAlmostEqual(clock.offset, 0.06 - gc.NAV_LATENCY_S, places=6)
        self.assertEqual(clock.status()['moved'], 1)
        self.assertIsNone(clock.decide(102))  # the same step is not counted again every 2 s
        self.assertEqual(clock.status()['moved'], 1)

    def test_pulse_keeps_the_nav_way_out(self):
        clock = gc.GnssClock()
        self.feed(clock, 0.0005, [0.004] * 4)
        self.assertEqual(clock.decide(0)[0], 'pll')
        for k in range(30):
            clock.add_nav(ITOW + k * 1000, (BASE, ITOW), UTC + k + 2)
        self.assertIsNone(clock.decide(30))
        self.assertEqual(clock.decide(30 + gc.PULSE_FRESH_S)[0], 'step')


    def test_timesyncd_is_stopped_while_the_pulse_has_the_clock(self):
        clock = gc.GnssClock()
        self.assertIsNone(clock.ntp_action(0))  # nothing set yet: NTP keeps the clock
        self.feed(clock, 0.0005, [0.004] * 4)
        self.assertEqual(clock.decide(10)[0], 'pll')
        self.assertIsNone(clock.ntp_action(10))  # the correction has not gone through yet
        clock.applied('pll', True)
        self.assertIs(clock.ntp_action(10), False)
        clock.ntp_stopped = True
        self.assertIsNone(clock.ntp_action(10 + gc.NTP_BACK_S - 1))
        self.assertIs(clock.ntp_action(10 + gc.NTP_BACK_S), True)  # 5 minutes without the pulse


class ClockLoop(unittest.IsolatedAsyncioTestCase):
    async def test_old_firmware_falls_back_and_errors_are_kept(self):
        class Bridge:
            calls = 0

            async def call_timed(self, method):
                self.calls += 1
                raise ValueError(f'Arduino Router: method {method} not available')
        bridge = Bridge()
        clock = gc.GnssClock()
        decoder = mock.Mock(gps_base=(BASE, ITOW))
        for k in range(30):
            clock.add_nav(ITOW + k * 1000, (BASE, ITOW), UTC + k + 3)
        asked = []

        async def adjust(mode, offset):
            asked.append((mode, offset))
            return 'refused'
        task = asyncio.create_task(gc.run(clock, bridge, decoder, adjust, poll_s=0.01))
        await asyncio.sleep(0.05)
        task.cancel()
        self.assertEqual(bridge.calls, 1)
        self.assertTrue(clock.no_rpc)
        self.assertEqual(asked[0][0], 'step')
        self.assertEqual(clock.status()['error'], 'refused')
        self.assertFalse(clock.status()['pulse_rpc'])

    async def test_logger_time_is_asked_again_after_not_available(self):
        # 12/6: at a cold boot the first handshake with the STM32 failed and the Router had no methods yet
        class Bridge:
            calls = 0

            async def call_timed(self, method):
                self.calls += 1
                if self.calls == 1:
                    raise ValueError(f'Arduino Router: method {method} not available')
                return json.dumps(reply(1000)), 0.0, 0.004, 20, 40
        bridge = Bridge()
        clock = gc.GnssClock()
        t = [0.0]

        def now():
            t[0] += 1.0     # each now() call moves the clock on a second
            return t[0]

        async def adjust(mode, offset):
            return None
        task = asyncio.create_task(gc.run(clock, bridge, mock.Mock(gps_base=None), adjust, poll_s=0.001, now=now))
        while bridge.calls < 2:
            await asyncio.sleep(0.001)
        task.cancel()
        self.assertGreaterEqual(t[0], gc.NO_RPC_RETRY_S)
        self.assertFalse(clock.no_rpc)
        self.assertTrue(clock.status()['pulse_rpc'])

    async def test_call_timed_over_the_router_protocol(self):
        answer = json.dumps(reply(1000))

        async def handle(reader, writer):
            request = msgpack.unpackb(await reader.read(4096), raw=False)
            self.assertEqual(request[2:], ['logger.time', []])
            await asyncio.sleep(0.01)
            writer.write(msgpack.packb([1, request[1], None, answer]))
            await writer.drain()
        server = await asyncio.start_server(handle, '127.0.0.1', 0)
        port = server.sockets[0].getsockname()[1]

        async def tcp(_path):
            return await asyncio.open_connection('127.0.0.1', port)
        async with server:
            with mock.patch.object(telemetry_bridge.asyncio, 'open_unix_connection', tcp, create=True):
                bridge = TelemetryBridge('tcp')
                result, sent, got, request_bytes, reply_bytes = await bridge.call_timed('logger.time')
                await bridge.close()
        self.assertEqual(result, answer)
        self.assertGreaterEqual(got - sent, 0.009)
        self.assertEqual(request_bytes, len(msgpack.packb([0, 1, 'logger.time', []])))
        self.assertEqual(reply_bytes, len(msgpack.packb([1, 1, None, answer])))
        self.assertIn('logger.time', bridge.usage_by)


if __name__ == '__main__':
    unittest.main()
