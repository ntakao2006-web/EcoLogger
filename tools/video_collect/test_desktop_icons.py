"""デスクトップのアイコン（desktop_icons.py）と、専用の窓が閉じる前に見る「途中の作業」（video_collect.busy_text）の試験"""
import unittest
from pathlib import Path
from types import SimpleNamespace

import desktop_icons
import video_collect


class IconsTest(unittest.TestCase):
    def test_two_icons_point_at_window_and_analysis(self):
        app = (['C:/x/EcoLogger-Analysis/.venv/Scripts/pythonw.exe', '-m', 'ecoanalysis'], 'C:/x/EcoLogger-Analysis', 'test')
        items, skipped = desktop_icons.shortcuts(app=app, python='C:/Py/pythonw.exe')
        self.assertEqual(skipped, [])
        self.assertEqual([i['name'] for i in items], ['EcoLogger', 'EcoLogger Analysis'])
        el, an = items
        self.assertEqual(el['target'], 'C:/Py/pythonw.exe')
        self.assertTrue(el['args'].strip('"').endswith('ecologger_window.py'))
        self.assertEqual((an['target'], an['args'], an['cwd']), (app[0][0], '-m ecoanalysis', app[1]))
        for it in items:
            self.assertTrue(Path(it['icon']).is_file(), it['icon'])

    def test_missing_analysis_is_reported(self):
        items, skipped = desktop_icons.shortcuts(app=(), python='C:/Py/pythonw.exe')
        self.assertEqual([i['name'] for i in items], ['EcoLogger'])
        self.assertEqual(len(skipped), 1)

    def test_quote(self):
        self.assertEqual(desktop_icons._quote('C:/a b/c.py'), '"C:/a b/c.py"')
        self.assertEqual(desktop_icons._quote('-m'), '-m')


class BusyTest(unittest.TestCase):
    def app(self, **kw):
        base = {'job': None, 'ecorun': None, 'analysis': None, 'keep': None}
        return SimpleNamespace(**{**base, **kw})

    def test_busy_text(self):
        self.assertEqual(video_collect.busy_text(self.app()), '')
        self.assertIn('回収', video_collect.busy_text(self.app(job=SimpleNamespace(running=True, name='回収'))))
        self.assertEqual(video_collect.busy_text(self.app(job=SimpleNamespace(running=False, name='回収'))), '')
        self.assertIn('書き出し', video_collect.busy_text(self.app(ecorun={'running': True})))
        self.assertEqual(video_collect.busy_text(self.app(keep={'running': False})), '')


class PutAwayOldTest(unittest.TestCase):
    def test_moves_the_menu_icon_without_deleting_it(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            desk, keep = Path(tmp) / 'Desktop', Path(tmp) / 'keep'
            desk.mkdir()
            (desk / desktop_icons.OLD_NAME).write_bytes(b'lnk')
            self.assertEqual(desktop_icons.put_away_old(desk, keep), keep / desktop_icons.OLD_NAME)
            self.assertFalse((desk / desktop_icons.OLD_NAME).exists())
            self.assertEqual((keep / desktop_icons.OLD_NAME).read_bytes(), b'lnk')
            self.assertIsNone(desktop_icons.put_away_old(desk, keep))   # 無ければ何もしない




class LauncherTest(unittest.TestCase):
    """解析アプリがEcoLoggerを起こすときの起こし方（SP-14-4）"""

    def test_remember_launcher(self):
        import json
        import tempfile
        import ecologger_window
        with tempfile.TemporaryDirectory() as tmp:
            where = Path(tmp) / '.ecologger' / 'ecologger_app.json'
            ecologger_window.remember_launcher(where)
            d = json.loads(where.read_text(encoding='utf-8'))
        self.assertTrue(d['argv'][1].endswith('ecologger_window.py'))
        self.assertTrue(Path(d['argv'][0]).is_file())


if __name__ == '__main__':
    unittest.main()
