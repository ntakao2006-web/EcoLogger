"""analysis_open.py（走行の行から解析アプリで開く、SP-10-8）の試験。書き出しの道具と解析アプリは作りもので置き換える"""
import json
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import analysis_open as ao  # noqa: E402

BY = f"EcoLogger export_session 1 rev{ao.export_rev()}"   # 今の版の道具が書いた書き出し


class FindAppTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.home = self.root / 'home'
        self.repo = self.root / 'work' / 'EcoLogger'
        self.repo.mkdir(parents=True)

    def tearDown(self):
        self.tmp.cleanup()

    def touch(self, p):
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(b'')
        return p

    def test_nothing_found(self):
        self.assertIsNone(ao.find_app(self.home, self.repo, env={}))

    def test_order(self):
        # 開発の手元（リポジトリの隣）：.venv があればソースで動かす
        dev = self.repo.parent / ao.APP_NAME
        self.touch(dev / 'ecoanalysis' / '__init__.py')
        self.touch(dev / '.venv' / 'Scripts' / 'pythonw.exe')
        argv, cwd, where = ao.find_app(self.home, self.repo, env={})
        self.assertEqual(argv[1:], ['-m', 'ecoanalysis'])
        self.assertEqual(cwd, str(dev))
        self.assertIn('隣', where)
        # 配る zip を ~/.ecologger に広げたもの（zip の中は EcoLogger-Analysis/EcoLogger-Analysis.exe）が先
        exe = self.touch(self.home / '.ecologger' / ao.APP_NAME / f'{ao.APP_NAME}.exe')
        self.assertEqual(ao.find_app(self.home, self.repo, env={})[0], [str(exe)])
        # 書いておいた場所がさらに先（引用符つきでもよい）
        other = self.touch(self.root / 'apps' / 'x.exe')
        self.touch(self.home / '.ecologger' / 'analysis_app.txt').write_text(f'"{other}"\n', encoding='utf-8')
        self.assertEqual(ao.find_app(self.home, self.repo, env={})[0], [str(other)])
        # 環境変数がいちばん先。無い場所なら次へ
        self.assertEqual(ao.find_app(self.home, self.repo, env={'ECOLOGGER_ANALYSIS': str(self.root / 'none')})[0], [str(other)])
        self.assertEqual(ao.find_app(self.home, self.repo, env={'ECOLOGGER_ANALYSIS': str(dev)})[0][1:], ['-m', 'ecoanalysis'])

    def test_built_exe_in_dev_folder(self):
        exe = self.touch(self.repo.parent / ao.APP_NAME / 'dist' / ao.APP_NAME / f'{ao.APP_NAME}.exe')
        argv, cwd, _ = ao.find_app(self.home, self.repo, env={})
        self.assertEqual((argv, cwd), ([str(exe)], str(exe.parent)))


class OpenRunTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.logs = Path(self.tmp.name) / 'drive_logs'
        run_dir = self.logs / '20261108' / 'run02_1303'
        self.csv = run_dir / 'v2_emmc' / 'LOG_x.csv'
        self.csv.parent.mkdir(parents=True)
        self.csv.write_text('schema\n', encoding='utf-8')
        for d in ('20261107/run01_1520', '20261111/run02_2049', '20261108/run02_1303'):
            (self.logs / d / 'v2_sd').mkdir(parents=True)
        self.run = {'id': '20261108_1303', 'log': '20261108/run02_1303/v2_emmc/LOG_x.csv', 'video_minutes': 30}
        self.app = (['fake.exe'], '.', 'test')
        self.courses = Path(self.tmp.name) / 'courses'      # コースの設定は空の写し（本物の tools/setups/courses を見ない）
        self.courses.mkdir()
        self._courses = mock.patch.object(ao, 'COURSES', self.courses)
        self._courses.start()
        self.addCleanup(self._courses.stop)

    def tearDown(self):
        self.tmp.cleanup()

    def test_sd_candidates(self):
        sds = ao.sd_folders(self.logs, self.csv)
        rel = [str(p.relative_to(self.logs)).replace('\\', '/') for p in sds]
        self.assertEqual(rel, ['20261108/run02_1303/v2_sd', '20261111/run02_2049/v2_sd'])   # 自分のSD、後で回収したSD。前の日は見ない
        argv = ao.export_argv(self.csv, 'out', True, sds, python='py')
        self.assertEqual(argv.count('--sd'), 2)
        self.assertEqual(argv[-1], '--video')

    def test_console_python(self):
        # 窓の無い pythonw で動いていても、書き出しは隣の python.exe で起こす（ffmpeg の黒い窓を出さないため。2026-12-10）
        d = Path(self.tmp.name) / 'py'
        d.mkdir()
        for name in ('python.exe', 'pythonw.exe'):
            (d / name).write_bytes(b'')
        self.assertEqual(ao.console_python(d / 'pythonw.exe'), str(d / 'python.exe'))
        self.assertEqual(ao.console_python(d / 'python.exe'), str(d / 'python.exe'))
        (d / 'python.exe').unlink()
        self.assertEqual(ao.console_python(d / 'pythonw.exe'), str(d / 'pythonw.exe'))     # 隣に無ければそのまま
        self.assertEqual(ao.export_argv(self.csv, 'out', False)[0], ao.console_python())

    def fake_export(self, calls, fail_with_sd=False):
        def run(argv, on_line=None, timeout=3600):
            calls.append(argv)
            if fail_with_sd and '--sd' in argv:
                raise RuntimeError('書き出しに失敗：SD')
            out = Path(argv[argv.index('--out') + 1])
            out.mkdir(parents=True, exist_ok=True)
            (out / 'session.json').write_text(json.dumps({'gnss': {'source': 'sd' if '--sd' in argv else 'logger'}, 'created_by': BY}), encoding='utf-8')
            if on_line:
                on_line('書き出し：' + str(out))
            return []
        return run

    def test_tell_courses_dir(self):
        with tempfile.TemporaryDirectory() as tmp:
            ao.tell_courses_dir(tmp, Path(tmp) / 'EcoLogger')
            txt = Path(tmp) / '.ecologger' / 'courses_dir.txt'
            self.assertEqual(txt.read_text(encoding='utf-8').strip(), str(Path(tmp) / 'EcoLogger' / 'tools' / 'setups' / 'courses'))

    def test_export_then_launch_and_skip_when_fresh(self):
        calls, launched, lines = [], [], []
        with mock.patch.object(ao, 'run_export', self.fake_export(calls)), \
                mock.patch.object(ao, 'launch', lambda app, out: launched.append(str(out))):
            r = ao.open_run(self.logs, self.run, False, on_line=lines.append, app=self.app)
            self.assertTrue(r['exported'])
            self.assertEqual(r['gnss'], 'sd')
            self.assertTrue(r['out'].endswith('20261108_1303.ecorun'))
            self.assertEqual(launched, [r['out']])
            self.assertTrue(lines)
            r2 = ao.open_run(self.logs, self.run, False, app=self.app)    # 走行記録より新しいので書き出し直さない
            self.assertFalse(r2['exported'])
            self.assertEqual(len(calls), 1)
            later = time.time() + 5                                       # 走行記録が新しくなったら書き出し直す
            os.utime(self.csv, (later, later))
            self.assertTrue(ao.open_run(self.logs, self.run, False, app=self.app)['exported'])
            v = ao.open_run(self.logs, self.run, True, app=self.app)      # 動画つきは別の置き場
            self.assertTrue(v['out'].endswith('20261108_1303_video.ecorun'))
            self.assertIn('--video', calls[-1])

    def test_auto_targets_and_runs_file(self):
        """回収のあと自動で書き出す走行と、解析アプリの「ロガーの走行」が読む一覧（SP-14-5）"""
        now = time.time()
        run = {**self.run, 'end': now - 3600, 'minutes': 20, 'day': '2026-11-08', 'course': 'sugo', 'laps': 9, 'video': 'all'}
        old = {**run, 'id': 'old', 'end': now - 30 * 86400}
        short = {**run, 'id': 'short', 'minutes': 1}
        self.assertEqual([r['id'] for r in ao.auto_targets(self.logs, [run, old, short], now)], [run['id']])
        where = Path(self.tmp.name) / 'home' / 'logger_runs.json'
        ao.write_runs(self.logs, [run], {'sugo': 'SUGO'}, where)
        d = json.loads(where.read_text(encoding='utf-8'))
        self.assertEqual(d['runs'][0]['course_name'], 'SUGO')
        self.assertIsNone(d['runs'][0]['ecorun'])
        calls = []
        with mock.patch.object(ao, 'run_export', self.fake_export(calls)):
            out, exported = ao.export(self.logs, run, False)
        self.assertTrue(exported)
        self.assertEqual(ao.auto_targets(self.logs, [run], now), [])        # 書き出したら、もう選ばない
        ao.write_runs(self.logs, [run], {}, where)
        self.assertEqual(json.loads(where.read_text(encoding='utf-8'))['runs'][0]['ecorun'], str(out))

    def test_reexport_when_course_line_changed(self):
        """書き出しの線が今のコースの設定と違えば書き出し直す（現地で直した線が回収のあとでPCの写しへ降りてきたとき。2026-12-04）"""
        import run_index

        def course(lat):
            (self.courses / 'tsukude.json').write_text(json.dumps(
                {'id': 'tsukude', 'name': 'オートランド作手', 'line': {'lat': lat, 'lon': 137.4690887, 'bearing': 184.2, 'width_m': 40,
                                                                    'min_lap_s': 15, 'sectors': []}}), encoding='utf-8')

        def real_like(calls):          # 本物の書き出しと同じく、その時点のコースの設定を session.json に入れる
            def run(argv, on_line=None, timeout=3600):
                calls.append(argv)
                out = Path(argv[argv.index('--out') + 1])
                out.mkdir(parents=True, exist_ok=True)
                (out / 'session.json').write_text(json.dumps(
                    {'gnss': {'source': 'logger'}, 'course': run_index.course_block('tsukude', self.courses), 'created_by': BY}), encoding='utf-8')
            return run

        run = {**self.run, 'course': 'tsukude', 'end': time.time() - 600, 'minutes': 20}
        course(35.0325221)
        calls = []
        with mock.patch.object(ao, 'run_export', real_like(calls)):
            self.assertTrue(ao.export(self.logs, run, False)[1])
            self.assertFalse(ao.export(self.logs, run, False)[1])                  # 同じ線なら書き出し直さない
            self.assertEqual(ao.auto_targets(self.logs, [run]), [])
            course(35.0326000)                                                     # 線を約9m動かした（スマホで直して降りてきた）
            self.assertEqual([r['id'] for r in ao.auto_targets(self.logs, [run])], [run['id']])
            where = Path(self.tmp.name) / 'home' / 'logger_runs.json'
            ao.write_runs(self.logs, [run], {}, where)
            self.assertIsNone(json.loads(where.read_text(encoding='utf-8'))['runs'][0]['ecorun'])   # 解析アプリからは「書き出していない」
            self.assertTrue(ao.export(self.logs, run, False)[1])
            self.assertEqual(len(calls), 2)
            self.assertFalse(ao.export(self.logs, run, False)[1])
        out = ao.session_dir(self.logs, run, False)
        self.assertTrue(ao.is_fresh(out, self.csv, None, self.courses))           # コースが分からない走行は線を見ない
        self.assertTrue(ao.is_fresh(out, self.csv, 'sugo', self.courses))         # 設定の無いコースも見ない（書き出し直しても同じ）
        (out / 'session.json').write_text(json.dumps({'gnss': {}, 'created_by': BY}), encoding='utf-8')
        self.assertFalse(ao.is_fresh(out, self.csv, 'tsukude', self.courses))     # 書き出しに線が無く、今は設定がある
        (out / 'session.json').write_text(json.dumps({'gnss': {}, 'created_by': 'EcoLogger export_session 1'}), encoding='utf-8')
        self.assertFalse(ao.is_fresh(out, self.csv, None, self.courses))          # 前の版の道具の書き出しは書き出し直す（SP-20）
        self.assertTrue(ao.is_fresh(out, self.csv, None, self.courses, check_rev=False))
        run = {**run, 'course': None}
        self.assertEqual(ao.auto_targets(self.logs, [run]), [])                   # 回収のあとの自動の書き出しは、版が古いだけなら選ばない
        where = Path(self.tmp.name) / 'home' / 'logger_runs.json'
        ao.write_runs(self.logs, [run], {}, where)
        self.assertIsNone(json.loads(where.read_text(encoding='utf-8'))['runs'][0]['ecorun'])   # 解析アプリで開くときに書き出し直す
        calls.clear()
        with mock.patch.object(ao, 'run_export', real_like(calls)):
            self.assertTrue(ao.export(self.logs, run, False)[1])
        self.assertEqual(len(calls), 1)
        self.assertGreaterEqual(ao.export_rev(), 2)

    def test_retry_without_sd(self):
        calls = []
        with mock.patch.object(ao, 'run_export', self.fake_export(calls, fail_with_sd=True)), \
                mock.patch.object(ao, 'launch', lambda app, out: None):
            r = ao.open_run(self.logs, self.run, False, app=self.app)
        self.assertEqual(r['gnss'], 'logger')
        self.assertEqual(['--sd' in a for a in calls], [True, False])

    def test_errors(self):
        with mock.patch.object(ao, 'find_app', lambda: None):
            with self.assertRaisesRegex(RuntimeError, '見つかりません'):
                ao.open_run(self.logs, self.run, False)
        with self.assertRaisesRegex(RuntimeError, '走行記録が無い'):
            ao.open_run(self.logs, {**self.run, 'log': 'none.csv'}, False, app=self.app)
        with mock.patch.object(ao.shutil, 'disk_usage', lambda p: mock.Mock(free=10**9)):   # 30分の動画は約2.3GB
            with self.assertRaisesRegex(RuntimeError, '空きが足りません'):
                ao.open_run(self.logs, self.run, True, app=self.app)

    def test_run_export_reports_failure(self):
        ok = ao.run_export([sys.executable, '-c', 'print("あ"); print("い")'])
        self.assertEqual(ok, ['あ', 'い'])
        with self.assertRaisesRegex(RuntimeError, '失敗.*だめ'):
            ao.run_export([sys.executable, '-c', 'import sys; print("だめ"); sys.exit(2)'])




class OpenAppTest(unittest.TestCase):
    """走行を渡さずに解析アプリを開く（「いまの様子」の「線を直す」。SP-14-4）"""

    def test_open_app(self):
        with self.assertRaises(RuntimeError):
            with mock.patch.object(ao, 'find_app', return_value=None):
                ao.open_app()
        with mock.patch.object(ao, 'tell_courses_dir'), mock.patch.object(ao.subprocess, 'Popen') as popen:
            ao.open_app((['app.exe'], 'c:/x', 'test'))
        self.assertEqual(popen.call_args[0][0], ['app.exe'])     # 走行は渡さない（開いていれば前に出すだけ）


if __name__ == '__main__':
    unittest.main()
