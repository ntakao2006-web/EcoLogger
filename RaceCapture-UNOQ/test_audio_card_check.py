"""Tests for audio_card_check.py (SP-12-3): fake /proc/asound and /sys/class/remoteproc in a temp folder, a fake
clock, and a DSP that makes the card some seconds after it is started (as on the UNO Q on 2026-12-11: ~10 s)."""
import os
import subprocess
import tempfile
import unittest

import audio_card_check as acc


class Board:
    """A fake board: card0/card1 are the USB devices; the DSP (remoteproc1) makes ArduinoImolaHPH some seconds after
    a start that works (starts: one True/False per start, in order; later starts work)."""

    def __init__(self, tmp, card=False, dsp=True, comes_up_after=10.0, starts=(True,), boot_card_at=None):
        self.asound = os.path.join(tmp, 'asound')
        self.rproc = os.path.join(tmp, 'remoteproc')
        os.makedirs(self.asound)
        self.add_card(0, 'Device')
        self.add_card(1, 'Camera')
        self.now = 0.0
        self.up0 = 20.0  # uptime when the service starts
        self.comes_up_after = comes_up_after
        self.starts = list(starts)
        self.good_start_at = None
        self.boot_card_at = boot_card_at  # the card appears on its own at this uptime (a slow but good start)
        self.writes = []
        self.amixer = None
        for i, name in enumerate(['modem', 'adsp'] if dsp else ['modem']):
            d = os.path.join(self.rproc, f'remoteproc{i}')
            os.makedirs(d)
            self.put(os.path.join(d, 'name'), name)
            self.put(os.path.join(d, 'state'), 'running')
        if card:
            self.add_card(2, acc.CARD)

    @staticmethod
    def put(path, text):
        with open(path, 'w', encoding='utf-8') as f:
            f.write(text + '\n')

    def add_card(self, n, ident):
        d = os.path.join(self.asound, f'card{n}')
        os.makedirs(d, exist_ok=True)
        self.put(os.path.join(d, 'id'), ident)

    def clock(self):
        return self.now

    def uptime(self):
        return self.up0 + self.now

    def sleep(self, s):
        """Time goes on; the kernel acts on what was written to the DSP's state file meanwhile."""
        self.now += s
        state = os.path.join(self.rproc, 'remoteproc1', 'state')
        text = acc.read(state)
        if text == 'stop':
            self.writes.append('stop')
            self.put(state, 'offline')
        elif text == 'start':
            self.writes.append('start')
            self.put(state, 'running')
            works = self.starts.pop(0) if self.starts else True
            self.good_start_at = self.now if works else None
        if self.good_start_at is not None and self.now - self.good_start_at >= self.comes_up_after:
            self.add_card(2, acc.CARD)
        if self.boot_card_at is not None and self.uptime() >= self.boot_card_at:
            self.add_card(2, acc.CARD)

    def run(self, cmd, **kw):
        self.amixer = cmd
        return subprocess.CompletedProcess(cmd, 0)

    def ensure(self, **kw):
        return acc.ensure(asound=self.asound, rproc=self.rproc, up=self.uptime, clock=self.clock, sleep=self.sleep,
                          run=self.run, **kw)


class AudioCardCheckTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def test_card_already_there_changes_nothing(self):
        b = Board(self.tmp.name, card=True)
        r = b.ensure()
        self.assertEqual((r['card'], r['restarts'], r['dsp'], r['route']), (True, 0, 'remoteproc1', True))
        self.assertEqual(b.writes, [])
        self.assertEqual(b.now, 0.0)  # did not wait
        self.assertIn(f'name={acc.ROUTE}', b.amixer)

    def test_slow_good_start_is_waited_for_not_restarted(self):
        b = Board(self.tmp.name, boot_card_at=60.0)
        r = b.ensure()
        self.assertEqual((r['card'], r['restarts']), (True, 0))
        self.assertEqual(b.writes, [])

    def test_missing_card_is_brought_up_by_one_restart(self):
        # 12/10-12/11: the DSP ran but no card; stop then start made it in ~10 s
        b = Board(self.tmp.name)
        r = b.ensure()
        self.assertEqual((r['card'], r['restarts'], r['error']), (True, 1, None))
        self.assertEqual(b.writes, ['stop', 'start'])
        self.assertGreaterEqual(b.uptime(), 90.0)  # waited for the start to settle first

    def test_second_restart_when_the_first_did_not_help(self):
        b = Board(self.tmp.name, starts=(False, True))
        r = b.ensure()
        self.assertEqual((r['card'], r['restarts']), (True, 2))
        self.assertEqual(b.writes, ['stop', 'start', 'stop', 'start'])

    def test_gives_up_after_tries_and_says_so(self):
        b = Board(self.tmp.name, starts=(False, False, False))
        r = b.ensure(tries=2, wait_s=30)
        self.assertEqual((r['card'], r['restarts'], r['route']), (False, 2, None))
        self.assertEqual(b.writes.count('start'), 2)

    def test_no_dsp_is_an_error_not_a_crash(self):
        b = Board(self.tmp.name, dsp=False)
        r = b.ensure()
        self.assertEqual((r['card'], r['restarts'], r['error']), (False, 0, 'no adsp remoteproc'))

    def test_other_cards_are_not_mistaken(self):
        b = Board(self.tmp.name)
        self.assertFalse(acc.has_card(b.asound))
        self.assertEqual(os.path.basename(acc.find_dsp(b.rproc)), 'remoteproc1')

    def test_check_mode_on_this_machine_does_not_fail(self):
        self.assertEqual(acc.main(['--check']), 0)


if __name__ == '__main__':
    unittest.main()
