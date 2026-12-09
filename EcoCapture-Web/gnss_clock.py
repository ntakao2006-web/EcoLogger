"""Keeps Linux's clock on GNSS time (SP-17, 2026-12-06).

The receiver's time pulse (TIMEPULSE, the top of each GNSS second) comes into the STM32 on D6; the STM32 pairs
each pulse with the NAV-PVT that names it and answers logger.time with
    [micros(), millis(), iTOW of the last paired pulse (ms), micros() at it, millis() at it, period (us), pulses seen]
(firmware/ecologger_v2/logger_impl.h). From that, the moment the STM32 answered is
    UTC = base + iTOW / 1000 + (micros() - micros() at the pulse) / period
where base (Unix seconds at the start of the GPS week, on the UTC scale: leap seconds included) comes from a fully
resolved NAV-PVT (hardware.HardwareDecoder.gps_base). Linux's own time of that moment is taken from the round trip
of the call, NTP-style: the reply's bytes on the 921600 bps line are taken off and the rest is split in two. Of
8 calls (16 s) the one with the shortest round trip is used.

What is done with the error (Linux minus UTC), through the root helper (device_agent.py POST /clock):
- 0.1 s or more: the clock is stepped (the first time after boot this is usually the hours the clock lost while
  the power was off and NTP could not be reached, 12/4-12/5);
- less: it is fed to the kernel's PLL (adjtimex, like systemd-timesyncd and ntpd), which slews the time and
  learns the clock's rate, so the error stays near the round trip's uncertainty (about a millisecond).
Without a pulse (firmware before SP-17, no fix, or the pulse not wired) the NAV-PVTs as they arrive are used: the
shortest delay from a NAV-PVT's epoch to its arrival on Linux is the error plus the trip through the STM32 (tens
of ms), so only errors over 0.5 s are corrected, by a step. The PLL is not fed then: NTP may be doing that.
systemd-timesyncd feeds the same PLL from NTP over the phone's tethering (87 ms of jitter, 12/6): once the pulse
has set the clock it is stopped for this boot (POST /clock/ntp), and started again after 5 minutes without it.
Each sample keeps time.time() - time.monotonic() from when it was measured; only a step of the wall clock changes
that (a slew moves both). If it has changed by the time the samples are used, someone stepped the clock in between
(NTP, or our own step) and the samples are moved by the same amount (SP-27, 12/9: NTP set the clock 3 h 53 min
forward and the pulse, measured before that, added the same again; the clock was 15:53 for a moment, and
systemd-timesyncd, stopped right then, saved that time for the next boot to start from).
"""
import asyncio
import calendar
import json
import struct
import time
from collections import deque

WEEK_S = 604800
UART_S = 10 / 921600       # one byte on the Router's serial line (ecologger-router.conf: 921600 bps, 8N1)
POLL_S = 2.0               # a logger.time call every 2 s ...
WINDOW = 8                 # ... and of 8 of them (16 s), the one with the shortest round trip (4 let the PLL chase
                           # the trip's noise: +-2 ms on the UNO Q, 12/6)
RTT_MAX_S = 0.03           # a trip longer than this says nothing useful about the time
PAIR_MAX_AGE_S = 5.0       # a pair older than this: the pulse is gone
STEP_S = 0.1
NAV_WINDOW_S = 30.0        # without a pulse: the shortest NAV-PVT delay over 30 s ...
NAV_MIN = 20               # ... from at least 20 of them
NAV_LATENCY_S = 0.05       # what a NAV-PVT's shortest trip to Linux takes (receiver, I2C, take): subtracted
NAV_STEP_S = 0.5
PULSE_FRESH_S = 60.0       # after a pulse-based correction, the NAV-PVT way stays out of it this long
NTP_BACK_S = 300.0         # systemd-timesyncd is given the clock back after this long without the pulse
NO_RPC_RETRY_S = 60.0      # logger.time 'not available' is asked again after this long: at a cold boot whose first
                           # handshake with the STM32 fails, the Router has no methods until the boot check recovers
                           # it (12/6), so it does not always mean firmware before SP-17
MOVED_S = 0.001            # samples measured this much or more off the wall clock as it is now are counted as moved


def wall_minus_mono():
    """Changes only when the wall clock is stepped (settimeofday/clock_settime): adjtimex slews both clocks."""
    return time.time() - time.monotonic()


def gps_base(nav):
    """(Unix seconds at the start of this GPS week on the UTC scale, iTOW) from a NAV-PVT payload, or None when the
    receiver's time is not fully resolved (validDate, validTime, fullyResolved)."""
    if nav[11] & 7 != 7:
        return None
    itow, year = struct.unpack_from('<IH', nav)
    nano = struct.unpack_from('<i', nav, 16)[0]
    utc = calendar.timegm((year, nav[6], nav[7], nav[8], nav[9], nav[10], 0, 0, 0)) + nano / 1e9
    return round(utc - itow / 1000), itow


def week_base(base, itow):
    """base for a pair whose iTOW may be on the other side of a week boundary from the NAV-PVT base came from."""
    b, nav_itow = base
    d = itow - nav_itow
    if d < -WEEK_S * 500:
        b += WEEK_S
    elif d > WEEK_S * 500:
        b -= WEEK_S
    return b


def pulse_utc(reply, base):
    """UTC (Unix seconds) at the moment the STM32 read its clock for logger.time, or None if it has no usable pair."""
    if base is None or not isinstance(reply, list) or len(reply) != 7:
        return None
    us, _, itow, pulse_us, pulse_ms, period, _ = reply
    if not pulse_ms or not 985000 <= period <= 1015000:
        return None
    age = (us - pulse_us) % 2**32
    if age > PAIR_MAX_AGE_S * 1e6:
        return None
    return week_base(base, itow) + itow / 1000 + age / period


def answer_time(sent, got, request_bytes, reply_bytes):
    """Linux's time when the STM32 read its clock, and the round trip, from time.time() around the call."""
    trip = got - sent
    rest = max(0.0, trip - (request_bytes + reply_bytes) * UART_S)
    return got - reply_bytes * UART_S - rest / 2, trip


class GnssClock:
    def __init__(self, wall=wall_minus_mono):
        self.wall = wall                        # time.time() - time.monotonic() now (a stand-in in the tests)
        self.samples = deque(maxlen=WINDOW)     # (round trip, Linux - UTC, wall when measured)
        self.navs = deque()                     # (arrival on the monotonic clock, Linux - UTC + trip, wall when measured)
        self.pulse_at = None                    # monotonic time of the last pulse-based correction
        self.offset = None                      # the last error measured, seconds (Linux - UTC)
        self.trip = None
        self.mode = 'waiting'                   # waiting / pulse / nav
        self.steps = 0
        self.updates = 0
        self.last_error = None
        self.no_rpc = False                     # the Router said logger.time is not available (firmware before SP-17,
        self.no_rpc_at = None                   # or the STM32 not up yet); monotonic time it said so
        self.ntp_stopped = False
        self.moved = 0                          # corrections whose samples the wall clock was stepped under (SP-27)
        self.moved_s = None                     # by how much, the last time
        self.moved_wall = None                  # wall after the step last counted on the NAV-PVT way (counted once)

    def add_pulse(self, reply, sent, got, request_bytes, reply_bytes, base):
        utc = pulse_utc(reply, base)
        if utc is None:
            return False
        linux, trip = answer_time(sent, got, request_bytes, reply_bytes)
        if trip <= RTT_MAX_S:
            self.samples.append((trip, linux - utc, self.wall()))
        return True

    def add_nav(self, itow, base, arrived):
        if base is None:
            return
        w = self.wall()
        mono = arrived - w      # the 30 s window on a clock no step moves
        self.navs.append((mono, arrived - (week_base(base, itow) + itow / 1000), w))
        while self.navs and mono - self.navs[0][0] > NAV_WINDOW_S:
            self.navs.popleft()

    def decide(self, now_mono):
        """('step' or 'pll', Linux - UTC in seconds) when it is time to correct, else None."""
        if len(self.samples) == WINDOW:
            trip, offset, at = min(self.samples)
            offset += self.moved_by(at)
            self.samples.clear()
            self.offset, self.trip, self.mode = offset, trip, 'pulse'
            self.pulse_at = now_mono
            self.navs.clear()   # they were measured against the clock before this correction
            return ('step' if abs(offset) >= STEP_S else 'pll'), offset
        if self.pulse_at is not None and now_mono - self.pulse_at < PULSE_FRESH_S:
            return None
        if len(self.navs) >= NAV_MIN and self.navs[-1][0] - self.navs[0][0] >= NAV_WINDOW_S * .8:
            w = self.wall()
            moved = max((abs(w - at) for _, _, at in self.navs))
            offset = min(d + (w - at if abs(w - at) >= MOVED_S else 0.0) for _, d, at in self.navs) - NAV_LATENCY_S
            if moved >= MOVED_S and (self.moved_wall is None or abs(w - self.moved_wall) >= MOVED_S):
                self.moved, self.moved_s, self.moved_wall = self.moved + 1, moved, w
            self.offset, self.trip, self.mode = offset, None, 'nav'
            if abs(offset) >= NAV_STEP_S:
                self.navs.clear()
                # the pulse samples so far were measured against the clock before this step: kept, the next pulse
                # window would step the clock by the same amount again (12/6 power cycle: +2 h 39 min twice, ~20 s)
                self.samples.clear()
                return 'step', offset
        return None

    def moved_by(self, at):
        """How far the wall clock was stepped since a sample was measured at wall at (0 when it was not)."""
        moved = self.wall() - at
        if abs(moved) < MOVED_S:
            return 0.0
        self.moved, self.moved_s = self.moved + 1, moved
        return moved

    def ntp_action(self, now_mono):
        """False to stop systemd-timesyncd (the pulse has the clock), True to start it again, None for nothing."""
        fresh = self.pulse_at is not None and now_mono - self.pulse_at < NTP_BACK_S
        if fresh and not self.ntp_stopped and self.steps + self.updates:
            return False
        if self.ntp_stopped and not fresh:
            return True
        return None

    def applied(self, mode, ok, error=None):
        if ok:
            self.steps += mode == 'step'
            self.updates += mode == 'pll'
            self.last_error = None
        else:
            self.last_error = error

    def status(self):
        return {'mode': self.mode, 'offset_ms': None if self.offset is None else round(self.offset * 1000, 3),
                'trip_ms': None if self.trip is None else round(self.trip * 1000, 3), 'steps': self.steps,
                'pll_updates': self.updates, 'pulse_rpc': not self.no_rpc, 'ntp_stopped': self.ntp_stopped, 'error': self.last_error,
                'moved': self.moved}


async def run(clock, bridge, decoder, adjust, ntp=None, poll_s=POLL_S, now=time.monotonic):
    """The loop server.py runs next to collect(). adjust(mode, offset) and ntp(enabled) ask the root helper and
    return an error or None.
    logger.time goes through the same TelemetryBridge (and its lock) as everything else: never a second Router client."""
    while True:
        if not clock.no_rpc or now() - clock.no_rpc_at >= NO_RPC_RETRY_S:
            try:
                reply, sent, got, request_bytes, reply_bytes = await bridge.call_timed('logger.time')
                if clock.no_rpc:
                    clock.no_rpc = False
                    print('clock: logger.time answers now', flush=True)
                clock.add_pulse(json.loads(reply), sent, got, request_bytes, reply_bytes, decoder.gps_base)
            except ValueError as exc:
                if 'not available' in str(exc):
                    if not clock.no_rpc:
                        print('clock: logger.time not available (firmware before SP-17, or the STM32 not up yet); '
                              'NAV-PVT arrival only, asked again every minute', flush=True)
                    clock.no_rpc, clock.no_rpc_at = True, now()
            except (OSError, ConnectionError, asyncio.TimeoutError):
                pass  # collect() reports the bridge's troubles
            except Exception as exc:  # an odd answer must not end the loop
                clock.last_error = f'logger.time: {exc}'
        moved = clock.moved
        action = clock.decide(now())
        if clock.moved != moved:
            print(f'clock: the wall clock was stepped by {clock.moved_s:+.3f} s since the samples were measured: moved with it', flush=True)
        if action:
            mode, offset = action
            error = await adjust(mode, offset)
            clock.applied(mode, error is None, error)
            if mode == 'step' or error:  # PLL updates every 8 s would flood the journal
                print(f'clock: {mode} {-offset * 1000:+.3f} ms from {clock.mode}' + (f' failed: {error}' if error else ''), flush=True)
        enable = clock.ntp_action(now()) if ntp else None
        if enable is not None:
            error = await ntp(enable)
            if error is None:
                clock.ntp_stopped = not enable
            print(f'clock: systemd-timesyncd {"started" if enable else "stopped"}' + (f' failed: {error}' if error else ''), flush=True)
        await asyncio.sleep(poll_s)
