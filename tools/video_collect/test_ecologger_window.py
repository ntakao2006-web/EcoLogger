"""ecologger_window.py の試験（裏で呼ぶものに黒い窓を出させない。2026-12-04）"""
import os
import subprocess
import sys
import unittest

import ecologger_window as ew


@unittest.skipUnless(os.name == 'nt', 'Windowsだけ')
class HideChildConsolesTest(unittest.TestCase):
    def setUp(self):
        self.base = subprocess.Popen

    def tearDown(self):
        subprocess.Popen = self.base

    def flags_of(self, **kwargs):
        p = subprocess.Popen([sys.executable, '-c', 'pass'], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, **kwargs)
        p.wait(timeout=30)
        return p

    def test_without_a_console_children_get_no_window(self):
        ew.hide_child_consoles(has_console=False)
        self.assertTrue(getattr(subprocess.Popen, 'no_window', False))
        seen = []
        real_init = self.base.__init__

        def spy(obj, *args, **kwargs):
            seen.append(kwargs.get('creationflags'))
            real_init(obj, *args, **kwargs)

        self.base.__init__ = spy
        try:
            subprocess.run([sys.executable, '-c', 'pass'], capture_output=True, timeout=30)   # 見回りの呼び方と同じ
            self.flags_of(creationflags=subprocess.CREATE_NEW_CONSOLE)                     # 窓を出すと決めて呼ぶもの
        finally:
            self.base.__init__ = real_init
        self.assertEqual(seen, [subprocess.CREATE_NO_WINDOW, subprocess.CREATE_NEW_CONSOLE])

    def test_twice_wraps_once(self):
        ew.hide_child_consoles(has_console=False)
        first = subprocess.Popen
        ew.hide_child_consoles(has_console=False)
        self.assertIs(subprocess.Popen, first)

    def test_with_a_console_nothing_changes(self):
        ew.hide_child_consoles(has_console=True)
        self.assertIs(subprocess.Popen, self.base)


if __name__ == '__main__':
    unittest.main()
