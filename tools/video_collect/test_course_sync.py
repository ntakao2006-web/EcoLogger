"""course_sync.py（保存してある線を5Bの1か所と合わせる、SP-14-6）の試験。5Bは作りもの"""
import json
import sys
import tempfile
import types
import unittest
import unittest.mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'home_telemetry'))
import course_sync as cs  # noqa: E402


def setting(cid, lat=35.03, name=None):
    return {'format': 1, 'id': cid, 'name': name or cid, 'line': {'lat': lat, 'lon': 137.46, 'bearing': 184.2, 'width_m': 40.0, 'sectors': []}}


class FakeRemote:
    """live_bridge.CourseStore と同じ決まり（古いものは断る）"""

    def __init__(self):
        self.store, self.lines, self.writes = {}, [], []

    def courses(self):
        return [dict(v, id=k) for k, v in sorted(self.store.items())]

    def write(self, kind, body):
        self.writes.append((kind, body))
        if kind == 'line':
            self.lines.append(body)
            return {'ok': True}
        cid = body['setting']['id']
        if cid in self.store and self.store[cid]['updated'] >= body['updated']:
            return {'ok': False, 'error': 'older', 'updated': self.store[cid]['updated']}
        self.store[cid] = {'setting': body['setting'], 'updated': body['updated'], 'by': 'pc', 'put': False}
        return {'ok': True}


class SyncTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.dir, self.bak = root / 'courses', root / 'bak'
        self.dir.mkdir()
        self.remote, self.state = FakeRemote(), {}

    def tearDown(self):
        self.tmp.cleanup()

    def put_local(self, d):
        cs.write_course(self.dir, d)

    def read_local(self, cid):
        return json.loads((self.dir / f'{cid}.json').read_text(encoding='utf-8'))

    def sync(self, now):
        return cs.sync(self.dir, self.remote, self.state, now, self.bak)

    def test_first_sync_uploads_then_nothing(self):
        self.put_local(setting('tsukude'))
        self.put_local(setting('sugo'))
        self.assertEqual(self.sync(1000)['up'], ['sugo', 'tsukude'])
        r = self.sync(2000)
        self.assertEqual((r['up'], r['down']), ([], []))
        self.assertEqual(len(self.remote.writes), 2)

    def test_pc_change_goes_up_phone_change_comes_down(self):
        self.put_local(setting('tsukude'))
        self.sync(1000)
        self.put_local(setting('tsukude', lat=35.04))            # 解析アプリで直した
        self.assertEqual(self.sync(2000)['up'], ['tsukude'])
        self.assertEqual(self.remote.store['tsukude']['setting']['line']['lat'], 35.04)
        self.remote.store['tsukude'] = {'setting': setting('tsukude', lat=35.05, name='作手'), 'updated': 3000, 'by': 'phone', 'put': True}
        r = self.sync(4000)                                      # スマホで直した
        self.assertEqual(r['down'], ['tsukude'])
        self.assertEqual(self.read_local('tsukude')['line']['lat'], 35.05)
        self.assertEqual(r['phone'], [{'id': 'tsukude', 'name': '作手', 'updated': 3000}])   # 「スマホで直した線があります」
        self.assertTrue((self.dir / 'tsukude.json').read_text(encoding='utf-8').endswith('}\n'))
        self.assertEqual(self.sync(5000)['down'], [])

    def test_both_changed_takes_5b_and_keeps_pc_copy(self):
        self.put_local(setting('tsukude'))
        self.sync(1000)
        self.put_local(setting('tsukude', lat=35.07))
        self.remote.store['tsukude'] = {'setting': setting('tsukude', lat=35.06), 'updated': 3000, 'by': 'phone', 'put': False}
        r = self.sync(4000)
        self.assertEqual((r['conflict'], r['down']), (['tsukude'], ['tsukude']))
        self.assertEqual(self.read_local('tsukude')['line']['lat'], 35.06)
        kept = list(self.bak.glob('tsukude-*.json'))
        self.assertEqual(json.loads(kept[0].read_text(encoding='utf-8'))['line']['lat'], 35.07)

    def test_new_on_5b_comes_down(self):
        self.remote.store['motegi'] = {'setting': setting('motegi'), 'updated': 10, 'by': 'phone', 'put': False}
        self.assertEqual(self.sync(1000)['down'], ['motegi'])
        self.assertTrue((self.dir / 'motegi.json').is_file())

    def test_body_line_is_told_once(self):
        app = types.SimpleNamespace(now={'via': 'USB', 'course': {'line': dict(setting('t')['line'], set_at=5), 'read_at': 12.5, 'sent': False}})
        self.assertTrue(cs.push_line(self.remote, app, self.state))
        self.assertFalse(cs.push_line(self.remote, app, self.state))    # 同じ線は知らせ直さない
        told = self.remote.lines[0]
        self.assertEqual((told['at'], told['via']), (12500, 'USB'))
        self.assertNotIn('set_at', told['line'])
        app.now['course'] = {'line': setting('t', lat=35.1)['line'], 'read_at': 20, 'sent': True}
        self.assertTrue(cs.push_line(self.remote, app, self.state))
        self.assertEqual(self.remote.lines[-1]['via'], 'LTE')
        self.assertFalse(cs.push_line(self.remote, types.SimpleNamespace(now={}), self.state))

    def test_phone_request_cleared_when_body_has_it(self):
        """スマホが「本体へ入れて」と頼んだ線は、本体の線がそれと同じになったら頼みを下ろす"""
        import course_lines as cl
        self.remote.store['tsukude'] = {'setting': setting('tsukude', lat=35.05, name='作手'), 'updated': 3000, 'by': 'phone', 'put': True}
        phone = self.sync(4000)['phone']
        app = types.SimpleNamespace(now={'course': {'line': setting('tsukude', lat=35.0)['line'], 'read_at': 1}})
        with unittest.mock.patch.object(cl, 'match', return_value=None):
            self.assertEqual(cs.clear_phone(self.remote, app, self.dir, phone), phone)          # 本体はまだ別の線
        with unittest.mock.patch.object(cl, 'match', return_value='作手'):
            self.assertEqual(cs.clear_phone(self.remote, app, self.dir, phone), [])
        self.assertFalse(self.remote.store['tsukude']['put'])
        self.assertEqual(self.remote.store['tsukude']['updated'], 3001)
        self.assertEqual(self.sync(5000)['phone'], [])

    def test_key_and_signature_match_the_server(self):
        """5Bの live_bridge.py と同じ鍵・署名。式の文字を比べる代わりに、答えの決まった見本
        （tools/dev/parity/store_key.json、案-PC-7）で、PCの式と5Bの式の両方を確かめる。
        live_bridge.py は websockets が無いPCでは読み込めないので、2つの関数の定義だけを抜き出して動かす。"""
        import ast
        import hashlib
        import hmac
        tools = Path(__file__).resolve().parents[1]
        data = json.loads((tools / 'dev' / 'parity' / 'store_key.json').read_text(encoding='utf-8'))
        tree = ast.parse((tools / 'home_telemetry' / 'live_bridge.py').read_text(encoding='utf-8'))
        defs = [n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name in ('store_key', 'store_sig')]
        self.assertEqual(len(defs), 2)
        server = {'hmac': hmac, 'hashlib': hashlib}
        exec(compile(ast.Module(body=defs, type_ignores=[]), 'live_bridge.py', 'exec'), server)
        self.assertGreaterEqual(len(data['cases']), 3)
        for case in data['cases']:
            for name, impl in (('PC', cs), ('5B', types.SimpleNamespace(**server))):
                self.assertEqual(impl.store_key(case['secret']), case['store_key'], name)
                for m in case['sigs']:
                    self.assertEqual(impl.store_sig(case['store_key'], m['t'], m['kind'], m['text']), m['sig'], (name, m['t']))

    def test_run_once_reports_unreachable(self):
        app = types.SimpleNamespace(now={})

        class Down:
            def courses(self):
                raise OSError('届きません')
        v = cs.run_once(app, self.dir, Path(self.tmp.name) / 'state.json', Down())
        self.assertFalse(v['ok'])
        self.assertIn('届きません', v['error'])
        v = cs.run_once(app, self.dir, Path(self.tmp.name) / 'state.json', self.remote)
        self.assertTrue(v['ok'])

    def test_line_coming_down_rewrites_runs_list(self):
        """線が降りてきたら、解析アプリの「ロガーの走行」の一覧を書き直させる（書き出しの線が古い走行を書き出し直すため。2026-12-04）"""
        made = []
        app = types.SimpleNamespace(now={}, runs_cache=(99.0, ['old']))
        app.runs = lambda: made.append(app.runs_cache)
        state = Path(self.tmp.name) / 'state.json'
        cs.run_once(app, self.dir, state, self.remote)
        self.assertEqual(made, [])                                   # 降りてくるものが無ければ何もしない
        self.remote.store['tsukude'] = {'setting': setting('tsukude'), 'updated': 10, 'by': 'phone', 'put': False}
        cs.run_once(app, self.dir, state, self.remote)
        self.assertEqual(made, [(0.0, [])])                          # 覚えていた一覧を捨てて作り直した
        cs.refresh_runs(types.SimpleNamespace())                     # 一覧を持たない app（dev_app・試験）でも落ちない


if __name__ == '__main__':
    unittest.main()
