import tempfile
import unittest
from pathlib import Path

from dock import DockWatch


class DockWatchTests(unittest.TestCase):
    """SP-7-4 (2026-12-14): only a hub missing for 30 s in a row is "no dock"; a dock reset is back in ~6 s."""

    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.hub = Path(self.dir.name) / '1-1'
        self.now = 100.0
        self.watch = DockWatch(self.hub, 30, lambda: self.now)

    def tearDown(self):
        self.dir.cleanup()

    def test_there(self):
        self.hub.mkdir()
        self.assertEqual(self.watch.state(), 'ok')

    def test_booted_without_it(self):
        self.assertEqual(self.watch.state(), 'checking')
        self.now += 29
        self.assertEqual(self.watch.state(), 'checking')
        self.now += 1
        self.assertEqual(self.watch.state(), 'missing')
        self.hub.mkdir()  # after the reboot with the dock
        self.assertEqual(self.watch.state(), 'ok')

    def test_a_dock_reset_is_not_missing(self):
        self.hub.mkdir()
        self.assertEqual(self.watch.state(), 'ok')
        self.hub.rmdir()
        self.now += 1
        self.assertEqual(self.watch.state(), 'checking')
        self.now += 6
        self.hub.mkdir()
        self.assertEqual(self.watch.state(), 'ok')
        self.hub.rmdir()  # the count starts again from when it went
        self.now += 20
        self.assertEqual(self.watch.state(), 'checking')
        self.now += 30
        self.assertEqual(self.watch.state(), 'missing')


if __name__ == '__main__':
    unittest.main()
