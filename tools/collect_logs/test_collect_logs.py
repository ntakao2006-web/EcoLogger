import hashlib
import json
import os
import re
import shutil
import sys
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import collect_logs

LOGS = [{'name': 'LOG_20261024T010000Z_0123abcd.csv', 'size': 6, 'active': False, 'demo': False, 'collected': False},
        {'name': 'LOG_20261024T020000Z_4567abcd.csv', 'size': 3, 'active': True, 'demo': False, 'collected': False}]
CSV = b'a,b\n1,2'
MARKED = []  # 本体に回収済みの印を頼んだ名前（中身が合ったもの）


class FakeUnoQ(BaseHTTPRequestHandler):
    def do_GET(self):
        body = {'/api/status': b'{}', '/api/logs': json.dumps(LOGS).encode(),
                f'/api/logs/{LOGS[0]["name"]}/download': CSV,
                f'/api/logs/{LOGS[0]["name"]}/metadata': b'{"state":"closed"}'}.get(self.path)
        self.send_response(200 if body is not None else 404); self.end_headers()
        self.wfile.write(body or b'')

    def do_POST(self):  # 本体と同じく、送られたSHA-256を自分の中身と比べる（CANの生ログは無い）
        import hashlib
        body = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
        ok = (self.path == f'/api/logs/{LOGS[0]["name"]}/collected' and self.headers.get('X-EcoCapture') == '1'
              and body == {'sha256': hashlib.sha256(CSV).hexdigest(), 'can_sha256': None})
        if ok:
            MARKED.append(LOGS[0]['name'])
        self.send_response(200 if ok else 409); self.end_headers()

    def log_message(self, *args):
        pass


class CollectTests(unittest.TestCase):
    def setUp(self):
        MARKED.clear()
        self.video_link = collect_logs.video_link
        collect_logs.video_link = lambda: None  # この試験の中ではPCのadbを使わない
        self.dir = Path(tempfile.mkdtemp())
        self.v1 = self.dir / 'v1card'; (self.v1 / 'logs').mkdir(parents=True)
        for name in ('20261024_100000_JST_L1234ABCD_0002.csv', '20261024_100000_JST_L1234ABCD_0002_can.csv',
                     '20261024_100000_JST_L1234ABCD_0002.meta.json', 'L1234ABCD_0000.csv', 'notes.txt'):
            (self.v1 / 'logs' / name).write_text('x')
        self.v2 = self.dir / 'v2card'; self.v2.mkdir()
        (self.v2 / 'EL000001.BIN').write_bytes(b'not a real log')
        self.phone = self.dir / 'phones' / 'Pixel 9a'; self.phone.mkdir(parents=True)
        (self.phone / 'EL_car2_20261024_101500.csv').write_text('Utc,Lat\n')
        (self.phone / 'memo.csv').write_text('x')
        self.out = self.dir / 'out'
        self.server = ThreadingHTTPServer(('127.0.0.1', 0), FakeUnoQ)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.url = f'http://127.0.0.1:{self.server.server_port}/'

    def tearDown(self):
        collect_logs.video_link = self.video_link
        self.server.shutdown(); shutil.rmtree(self.dir)

    def run_once(self):
        return collect_logs.main(['--drives', str(self.v1), str(self.v2), '--url', self.url,
                                  '--phone-dir', str(self.phone.parent), '--out', str(self.out)])

    def test_collects_everything_once_and_never_touches_sources(self):
        self.assertEqual(self.run_once(), 0)
        run = next(self.out.glob('*/run01_*'))
        self.assertEqual(sorted(p.name for p in (run / 'v1_sd').iterdir()),
                         ['20261024_100000_JST_L1234ABCD_0002.csv', '20261024_100000_JST_L1234ABCD_0002.meta.json',
                          '20261024_100000_JST_L1234ABCD_0002_can.csv', 'L1234ABCD_0000.csv'])
        self.assertEqual([p.name for p in (run / 'phone').iterdir()], ['EL_car2_20261024_101500.csv'])
        self.assertTrue((run / 'v2_sd' / 'EL000001.BIN').exists())  # undecodable BIN is still kept
        self.assertEqual((run / 'v2_emmc' / LOGS[0]['name']).read_bytes(), CSV)
        self.assertEqual(MARKED, [LOGS[0]['name']])  # 取ったら本体に回収済みの印を頼む
        self.assertTrue((run / 'v2_emmc' / (LOGS[0]['name'] + '.meta.json')).exists())
        self.assertFalse((run / 'v2_emmc' / LOGS[1]['name']).exists())  # still recording
        self.assertEqual(len(list((self.v1 / 'logs').iterdir())), 5)
        self.assertEqual(self.run_once(), 0)
        self.assertEqual(len(list(self.out.glob('*/run*'))), 1)  # nothing new -> no new folder
        (self.v2 / 'EL000002.BIN').write_bytes(b'next session')
        self.assertEqual(self.run_once(), 0)
        run2 = next(self.out.glob('*/run02_*'))
        self.assertEqual([p.name for p in (run2 / 'v2_sd').glob('*.BIN')], ['EL000002.BIN'])
        # カードを空にすると、STM32は EL000001 から付け直す。名前も大きさも前と同じでも、中身が違えば取る
        for f in self.v2.iterdir():
            f.unlink()
        (self.v2 / 'EL000001.BIN').write_bytes(b'not a real lo9')
        self.assertEqual(self.run_once(), 0)
        run3 = next(self.out.glob('*/run03_*'))
        self.assertEqual((run3 / 'v2_sd' / 'EL000001.BIN').read_bytes(), b'not a real lo9')
        self.assertEqual(self.run_once(), 0)
        self.assertEqual(len(list(self.out.glob('*/run*'))), 3)

    def test_sd_files_collected_before_the_index_are_recognised_by_content(self):
        self.assertEqual(self.run_once(), 0)
        (self.out / 'v2_sd_index.json').unlink()  # 前の版は名前と大きさだけを collected.json に残していた
        self.assertEqual(self.run_once(), 0)
        self.assertEqual(len(list(self.out.glob('*/run*'))), 1)
        index = json.loads((self.out / 'v2_sd_index.json').read_text(encoding='utf-8'))
        self.assertEqual([k.split('/')[0] for k in index], ['EL000001.BIN'])

    def test_a_log_collected_before_gets_its_mark(self):
        LOGS[0]['collected'] = False
        self.assertEqual(self.run_once(), 0)
        MARKED.clear()
        self.assertEqual(self.run_once(), 0)  # 本体に印がまだ無い（前の版で回収した等）：写しで確かめて印を頼む
        self.assertEqual(MARKED, [LOGS[0]['name']])

    @unittest.skipUnless(shutil.which('sh'), 'sh が無い')
    def test_videos_go_through_the_collector_app(self):
        sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'video_collect'))
        import test_video_collect as tv
        data = self.dir / 'data'; (data / 'video').mkdir(parents=True); (data / 'logs').mkdir()
        (data / 'video' / '20261108_130000_01.ts').write_bytes(b'0123456789')
        (data / 'video' / '20261108_130000_01.csv').write_text(tv.csv_text(1793750400, 3))
        (self.dir / 'boot').write_text(tv.BOOT)
        link = tv.FakeLink(root=tv.posix(data), boot_file=tv.posix(self.dir / 'boot'))
        collect_logs.video_link = lambda: link  # tearDown で戻す
        args = ['--drives', '--no-emmc', '--no-phone', '--out', str(self.out)]
        self.assertEqual(collect_logs.main(args), 0)
        self.assertEqual((self.out / 'v2_video' / '20261108_130000' / '20261108_130000_01.ts').read_bytes(), b'0123456789')
        self.assertTrue((data / 'video' / '20261108_130000_01.ts.ok').exists())  # 確かめて印を付けた（消してはいない）
        self.assertTrue((data / 'video' / '20261108_130000_01.ts').exists())
        manifest = json.loads((self.out / 'collected.json').read_text(encoding='utf-8'))
        self.assertIn('v2_video/20261108_130000_01.ts/10', manifest)
        self.assertEqual(collect_logs.main(args), 0)
        self.assertFalse(list(self.out.glob('*/run*')))  # 動画は走行のフォルダへ置き、run フォルダは作らない

    def test_unreachable_uno_q_still_collects_cards(self):
        self.server.shutdown()
        rc = collect_logs.main(['--drives', str(self.v1), '--url', 'http://127.0.0.1:9/', '--no-phone', '--out', str(self.out)])
        self.assertEqual(rc, 0)
        self.assertTrue(next(self.out.glob('*/run01_*/v1_sd')).is_dir())



class FlakyUnoQ(BaseHTTPRequestHandler):
    """本体の走行記録が何本かあり、決めた1本だけ途中で切れる・印を断る（TS-5-6：12/5の16:09の回収）"""
    logs, broken, refuse, marked = {}, set(), set(), []
    restart_on_mark, down_until = False, 0.0  # 最初の印で起こし直しが始まり、しばらく何にも応えない（12/5 16:09:55）

    def down(self):
        if time.time() < FlakyUnoQ.down_until:
            self.close_connection = True  # 返事をせずに切る
            return True
        return False

    def do_GET(self):
        if self.down():
            return
        if self.path == '/api/status':
            body = b'{}'
        elif self.path == '/api/logs':
            body = json.dumps([{'name': n, 'size': len(b), 'active': False, 'demo': False, 'collected': n in self.marked}
                               for n, b in sorted(self.logs.items(), reverse=True)]).encode()  # 本体と同じく新しい順
        else:
            m = re.fullmatch(r'/api/logs/([^/]+)/(download|metadata)', self.path)
            name = m and m.group(1)
            if not m or name not in self.logs:
                self.send_response(404); self.end_headers(); return
            if m.group(2) == 'metadata':
                body = b'{"state":"interrupted"}'
            elif name in self.broken:  # 途中で切れる（大きさを多めに言って閉じる）
                self.send_response(200); self.send_header('Content-Length', str(len(self.logs[name]) + 100)); self.end_headers()
                self.wfile.write(self.logs[name][:3]); self.close_connection = True; return
            else:
                body = self.logs[name]
        self.send_response(200); self.send_header('Content-Length', str(len(body))); self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        name = self.path.split('/')[3]
        body = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
        if self.down():
            return
        if FlakyUnoQ.restart_on_mark:
            FlakyUnoQ.restart_on_mark, FlakyUnoQ.down_until = False, time.time() + 2
            self.close_connection = True
            return
        ok = name not in self.refuse and body['sha256'] == hashlib.sha256(self.logs[name]).hexdigest()
        if ok:
            self.marked.append(name)
        self.send_response(200 if ok else 409); self.end_headers()

    def log_message(self, *args):
        pass


class EmmcFailureTests(unittest.TestCase):
    """1本で失敗しても残りを写す。写せなかったものは名前で返し、次の回収で取る（TS-5-6）"""
    OLD, MID, NEW = ('LOG_20261205T054031Z_5565b940.csv', 'LOG_20261205T060301Z_3b158119.csv',
                     'LOG_20261205T061555Z_47ec0aaf.csv')

    def setUp(self):
        FlakyUnoQ.logs = {self.OLD: b'old,1\n', self.MID: b'mid,2\n', self.NEW: b'new,3\n'}
        FlakyUnoQ.broken, FlakyUnoQ.refuse, FlakyUnoQ.marked = set(), set(), []
        FlakyUnoQ.restart_on_mark, FlakyUnoQ.down_until = False, 0.0
        self.dir = Path(tempfile.mkdtemp())
        self.server = ThreadingHTTPServer(('127.0.0.1', 0), FlakyUnoQ)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.url = f'http://127.0.0.1:{self.server.server_port}/'
        self.manifest, self.lines = {}, []

    def tearDown(self):
        self.server.shutdown(); shutil.rmtree(self.dir)

    def collect(self):
        run = collect_logs.Run(self.dir)
        failed = collect_logs.collect_emmc(run, self.manifest, self.url, self.lines.append)
        return run, failed

    def test_a_download_cut_off_midway_does_not_skip_the_older_logs(self):
        FlakyUnoQ.broken = {self.MID}
        run, failed = self.collect()
        self.assertEqual([name for name, _ in failed], [self.MID])
        self.assertEqual(sorted(p.name for p in (run.path / 'v2_emmc').iterdir()),
                         sorted([self.OLD, self.OLD + '.meta.json', self.NEW, self.NEW + '.meta.json']))  # 切れた1本の .part も残さない
        self.assertEqual(run.count, 2)
        self.assertEqual(sorted(FlakyUnoQ.marked), sorted([self.OLD, self.NEW]))
        FlakyUnoQ.broken = set()  # つなぎ直してもう一度：切れた1本だけを取る
        run2, failed = self.collect()
        self.assertEqual((failed, run2.count), ([], 1))
        self.assertEqual((run2.path / 'v2_emmc' / self.MID).read_bytes(), b'mid,2\n')

    def test_the_logger_restarting_right_after_power_on_is_waited_for(self):
        """12/5の16:09：電源を入れた直後、1本目を写して印を付けに行ったところで本体がEcoCaptureを起こし直した。
        戻るのを待って印を付け直し、残りの2本も同じ回収で取る"""
        FlakyUnoQ.restart_on_mark = True
        run, failed = self.collect()
        self.assertEqual((failed, run.count), ([], 3))
        self.assertEqual(sorted(FlakyUnoQ.marked), sorted([self.OLD, self.MID, self.NEW]))
        self.assertTrue(any('戻るのを待つ' in line for line in self.lines))

    def test_a_logger_that_does_not_come_back_is_reported(self):
        FlakyUnoQ.restart_on_mark = True
        wait, original = collect_logs.SERVER_WAIT_S, FlakyUnoQ.do_POST
        collect_logs.SERVER_WAIT_S = 1
        try:

            def never_back(handler):
                original(handler)
                FlakyUnoQ.down_until = time.time() + 60
            FlakyUnoQ.do_POST = never_back
            run, failed = self.collect()
        finally:
            FlakyUnoQ.do_POST = original
            collect_logs.SERVER_WAIT_S = wait
            FlakyUnoQ.down_until = 0.0
        self.assertEqual(run.count, 1)  # 1本目は写してある（印は次の回収で付ける）
        self.assertEqual(sorted(name for name, _ in failed), sorted([self.OLD, self.MID]))  # 残りは名前で出す

    def test_a_refused_mark_throws_the_copy_away_and_retries_next_time(self):
        FlakyUnoQ.refuse = {self.NEW}
        run, failed = self.collect()
        self.assertEqual([name for name, _ in failed], [self.NEW])
        self.assertFalse((run.path / 'v2_emmc' / self.NEW).exists())  # 本体と合わない写しは使わない
        self.assertTrue((run.path / 'v2_emmc' / self.OLD).exists())
        self.assertNotIn(f'v2_emmc/{self.NEW}/6', self.manifest)
        FlakyUnoQ.refuse = set()
        run2, failed = self.collect()
        self.assertEqual((failed, run2.count), ([], 1))

    def test_nothing_taken_leaves_no_empty_folder(self):
        FlakyUnoQ.broken = {self.OLD, self.MID, self.NEW}
        run, failed = self.collect()
        self.assertEqual(len(failed), 3)
        self.assertFalse(run.path.exists())

    def test_a_log_missing_from_the_pc_after_collecting_is_reported(self):
        """一覧を読み直して、まだPCに無いものが残っていれば名前で返す（途中で一覧が変わった等、理由が分からなくても）"""
        real = collect_logs.collect_one
        collect_logs.collect_one = lambda run, manifest, url, item, key, log: None if item['name'] == self.MID else real(run, manifest, url, item, key, log)
        try:
            _, failed = self.collect()
        finally:
            collect_logs.collect_one = real
        self.assertEqual([name for name, _ in failed], [self.MID])

    def test_the_command_line_reports_the_failed_log(self):
        FlakyUnoQ.broken = {self.MID}
        out = self.dir / 'out'
        rc = collect_logs.main(['--drives', '--url', self.url, '--no-video', '--no-phone', '--out', str(out)])
        self.assertEqual(rc, 1)
        manifest = json.loads((out / 'collected.json').read_text(encoding='utf-8'))
        self.assertEqual(sorted(k.split('/')[1] for k in manifest), sorted([self.OLD, self.NEW]))


if __name__ == '__main__':
    unittest.main()
