"""走行映像の回収アプリ（Collect-Video.cmd）。Ver.2（UNO Q）の焼き込み録画を、ネットを使わずにPCへ吸い出す。

ダブルクリックするとPCのブラウザに画面が開く（PCの中だけで動く。止めるときは黒い窓を閉じる）。
  - 本体とのつなぎ方：普段はUSB直結（adb。ドックを外し本体のUSB-CをPCへ。約37MB/s）。見つからなければ
    予備にテザリング越しのssh（`ssh unoq`。約1.4MB/sなので短い区間だけ）
  - 本体の動画を走行ごと（GoProと同じく1回の録画＝1つの走行、10分ごとの章）に一覧し、状態（未回収・回収済み・
    録画中・今の走行・保護）、本体の空きと、あと何分録れるか（video_store.py の消し方で消せる分も足す）を出す
  - 吸い出すと1本ごとに、本体とPCで中身が同じか（SHA-256）を確かめ、同じなら本体に「回収済み」の印（<章>.ts.ok）を付ける。
    本体は空きが足りなくなると回収済みから消す（録画・EcoCaptureとも。手順書5-17）
  - 「本体から消す」で消せるのは、印があり、PCの写しをもう一度確かめて同じだったものだけ。PCのファイルは自動では消さない
  - 保存先は drive_logs/v2_video/<走行>/（章の .ts・.csv と、続けて再生する <走行>.m3u8）。一覧は index.json
  - 「1本につなげる」：章を画質を落とさずに1つの .ts へ（時刻の .csv もつなげる）
  - 控え：別のフォルダ（外付けのディスク等）か ssh:<ホスト>:<フォルダ>（家の5B等）へもう1部写し、SHA-256で確かめる
  - 本体の走行記録（logs/）も、動画と一緒に古い順に消える側として数え、走行を保護するとその時間の走行記録も保護する
  - SDカード（シールドのSD、PCのカードリーダーに挿す）：確かめる・回収・空にする・フォーマット（sd_card.py）

  python video_collect.py                  # 画面を開く
  python video_collect.py --collect-all    # 画面なしで未回収をすべて吸い出す（Collect-Logs.cmd から使う）
"""
import argparse
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import threading
import time
import urllib.parse
import urllib.request
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

# 本体から集める・PCに置く・消す・まとめる部品は collect_core.py へ移した（2026-12-13、RF-4）。
# ほかのファイル・試験が vc.<名前> で使うので、前と同じ名前でここからも全部出す
from collect_core import (  # noqa: E402,F401
    REPO, DATA_DIR, API_PORT, JST, MARGIN, LOG_BYTES_PER_MIN, PAGE, LINES_JS, SETTINGS_JS, REPORT_JS, ANALYSIS_VIEW_JS,
    LIST_SCRIPT, vs, collect_logs, find_adb, load_manifest, save_manifest, sd_card,
    AdbLink, Link, SshLink, find_link, free_port, q,
    parse_utc, DeviceState, list_device, sha256_file, PcStore, fmt_jst, group_sessions, log_start, logs_during, describe,
    Job, pull, device_sha, write_marker, write_playlist, collect, delete_on_device, set_keep, _pts_in, ts_pts_range,
    join_session, backup, USB_STEPS, evict_risk, summarize_result, collect_everything, COLLECT_HISTORY, keep_job_log,
    collect_phones)


# ---------------------------------------------------------------- 画面（127.0.0.1だけ）
class App:
    def __init__(self, pc, ssh_host='unoq', link=None, sd_drives=None):
        self.pc, self.ssh_host, self.sd_drives = pc, ssh_host, sd_drives
        self.sd = {'cards': [], 'checked': {}}  # PCに挿したSDカード、確かめた結果
        self.link, self.state, self.error, self.job, self.listed_at = link, None, '', None, 0
        self.now, self.watcher = None, None  # 「いまの様子」（now_status.Watcher が置く。見張りを動かしていなければ None）
        self.ops = None                      # 「いまの様子」の操作（app_ops.Ops）
        self.usb_blocked = False             # テザリングでつないだ本体が、USBでつなげない状態か
        self.runs_cache = (0, [])            # 「走行を見る」の一覧（作った時刻, 一覧）
        self.runs_lock = threading.Lock()
        self.runs_file = None                # 解析アプリが読む走行の一覧の置き場（build_app が ~/.ecologger/logger_runs.json にする。None なら書かない）
        self.keep = None                     # 周の動画を残す作業の様子（lap_keep）
        self.analysis = None                 # レポートの解析を流す作業の様子（report_run）
        self.ecorun = None                   # 解析アプリで開く作業の様子（analysis_open）
        self.lock = threading.Lock()

    def refresh(self):
        try:
            if self.link is None:
                self.link = find_link(self.ssh_host)
            self.state = list_device(self.link) if self.link else None
            self.usb_blocked = False
            if self.state and self.link.kind != 'USB':
                # ドックをつないだまま起動した本体は、あとでPCへつないでもUSBでつながらない（/sys/class/udc が空）
                self.usb_blocked = self.link.run('ls /sys/class/udc 2>/dev/null | wc -l', timeout=20).strip() == '0'
            self.error = '' if self.link else 'UNO Qが見つからない（ドックを外し、本体のUSB-CをPCへ直接つないで起動する）'
        except (OSError, subprocess.SubprocessError, ValueError) as exc:
            self.link, self.state, self.error = None, None, f'本体を読めない: {exc}'
        self.listed_at = time.time()

    def snapshot(self):
        if self.ops:
            self.ops.expire()
        with self.lock:
            st, pc = self.state, self.pc
            free_pc = shutil.disk_usage(pc.root).free
            device = None
            if st:
                device = {'link': self.link.label(), 'kind': self.link.kind, 'free': st.free, 'minutes_left': round(st.minutes_left()),
                          'videos_uncollected': sum(1 for c in st.store.chapters if not c.active and not
                                                    ((e := pc.find(c.name, c.size, st.marker_sha(c))) and pc.present(e) and c.collected)),
                          'recording': st.store.alive, 'recording_file': st.store.active_file, 'current_session': st.store.current_session,
                          'logs_bytes': sum(g.size for g in st.store.logs), 'logs_files': len(st.store.logs),
                          'logs_collected': sum(1 for g in st.store.logs if g.collected), 'logs_recording': st.store.active_log,
                          'deleted': list(reversed(st.deleted))[:100], 'has_dir': st.has_dir,
                          'evict': evict_risk(st), 'usb_blocked': self.usb_blocked}
            return {'device': device, 'error': self.error, 'sessions': describe(st, pc) if st else [],
                    'pc': {'root': str(pc.root), 'free': free_pc, 'backup': pc.settings.get('backup', ''),
                           'not_backed_up': sum(1 for e in pc.index.values() if pc.settings.get('backup') and
                                                pc.settings['backup'] not in e.get('backup', {}))},
                    'job': self.job.snapshot() if self.job else None, 'listed_at': self.listed_at, 'sd': self.sd,
                    'now': self.now, 'course': self.course_view(), 'sync': getattr(self, 'course_sync', None), 'time': time.time(), 'keep': self.keep, 'analysis': self.analysis,
                    'ecorun': self.ecorun}

    def course_view(self):
        """「コースと線」の段に出すもの（course_lines.py。PCのコースの設定と、本体から読んだ線）"""
        import course_lines
        try:
            return course_lines.view(self)
        except (OSError, ValueError, ImportError) as exc:
            return {'error': f'コースの設定を読めません: {exc}', 'connected': False, 'via': '', 'device': None, 'courses': []}

    def runs(self):
        """回収した走行の一覧（run_index.py。ファイルは動かさず、走行記録と同じ時刻の動画を結ぶ）。
        索引を覚えているので2回目からは速いが、画面が続けて聞いても5秒は同じ結果を返す"""
        import run_index
        with self.runs_lock:
            made, runs = self.runs_cache
            if time.time() - made > 5:
                try:
                    runs = run_index.build(self.pc.root.parent)
                except (OSError, ValueError) as exc:
                    return {'runs': [], 'root': str(self.pc.root.parent), 'error': f'一覧を作れない: {exc}'}
                self.runs_cache = (time.time(), runs)
                if self.runs_file:   # 解析アプリの「ロガーの走行」へ（SP-14-5）
                    import analysis_open
                    analysis_open.write_runs(self.pc.root.parent, runs, run_index.course_names(), self.runs_file)
            return {'runs': runs, 'root': str(self.pc.root.parent), 'error': '', 'courses': run_index.course_names()}

    def export_new(self, job):
        """回収のあと、最近の走行を解析用に書き出す（動画なし。解析アプリの「ロガーの走行」からすぐ開けるように。SP-14-5）。
        書き出せなくても回収は済んでいるので、【要確認】に出すだけ"""
        import analysis_open
        self.runs_cache = (0.0, [])
        root = self.pc.root.parent
        targets = analysis_open.auto_targets(root, self.runs()['runs'])
        if not targets:
            return
        job.log(f'── 解析用の書き出し（{len(targets)}本）')
        job.phase('本', len(targets))     # 進みは本数で（バイトではない）
        for i, run in enumerate(targets):
            if job.cancel:
                raise InterruptedError
            job.step, job.done, job.file = f'解析用の書き出し {i + 1}/{len(targets)}', i, run['id']
            try:
                analysis_open.export(root, run, False, on_line=lambda line: setattr(job, 'file', f"{run['id']}：{line[:80]}"))
                job.log(f"解析用に書き出した：{run['id']}")
            except RuntimeError as exc:
                job.problems.append(f"解析用の書き出し {run['id']}：{exc}（解析アプリの「ロガーの走行」から開くときに、もう一度書き出します）")
        job.done = len(targets)
        self.runs_cache = (0.0, [])
        self.runs()

    def run_laps(self, run_id):
        """走行1本の、周ごとの表（run_laps.py）。初めて開く走行は、走行記録を全部読むので数十秒かかる"""
        import run_laps
        run = next((r for r in self.runs()['runs'] if r['id'] == run_id), None)
        if not run:
            raise KeyError(run_id)
        warn = {}
        try:   # 警告のしきい値は車の設定から（いまは車を1台しか持っていないので、あるものを使う）
            sys.path.insert(0, str(REPO / 'tools' / 'setups'))
            import setups
            dash = setups.load('vehicle', setups.names('vehicle')[0])['dash']
            warn = {'OilTemp': dash['oil_warn'], 'WaterTemp': dash['water_warn']}
        except (ImportError, IndexError, KeyError, ValueError):
            pass
        return {'id': run_id, 'warn': warn, **run_laps.cached(self.pc.root.parent, run, warn)}

    def report(self, run_id, body=None):
        """レポートの決めごと（report_ops.py）。body が無ければ案と前に保存したものを返し、あれば確かめて保存する"""
        import report_ops
        run = next((r for r in self.runs()['runs'] if r['id'] == run_id), None)
        if not run:
            raise KeyError(run_id)
        table = self.run_laps(run_id)
        root = self.pc.root.parent
        if body is None:
            others = [{'id': r['id'], 'start': r['start'], 'minutes': r['minutes'], 'laps': r.get('laps')}
                      for r in self.runs()['runs'] if r.get('day') == run.get('day') and r['id'] != run_id and r.get('laps')]
            return {**report_ops.view(root, run, table), 'others': others}
        return report_ops.save(root, run, table, body)

    def report_data(self, run_id):
        """解析の結果の表（report_ops.results）"""
        import report_ops
        run = next((r for r in self.runs()['runs'] if r['id'] == run_id), None)
        if not run:
            raise KeyError(run_id)
        return report_ops.results(self.pc.root.parent, run)

    def report_run(self, run_id):
        """保存した決めごとで解析を流す（report_ops.run_analysis）。数分かかるので裏で動かし、様子は self.analysis に置く"""
        import report_ops
        if self.analysis and self.analysis.get('running'):
            raise RuntimeError('ほかの解析を流している途中です。終わってからもう一度押してください')
        runs = self.runs()['runs']
        run = next((r for r in runs if r['id'] == run_id), None)
        if not run:
            raise KeyError(run_id)
        vehicle = None
        try:
            sys.path.insert(0, str(REPO / 'tools' / 'setups'))
            import setups
            vehicle = setups.names('vehicle')[0]
        except (ImportError, IndexError):
            pass
        root = self.pc.root.parent
        report_ops.analysis_config(root, run, (report_ops.view(root, run, {'laps': []})['saved']), runs, vehicle)   # 流せない理由は、すぐ返す
        self.analysis = {'running': True, 'run': run_id, 'started': time.time()}

        def work():
            try:
                result = report_ops.run_analysis(root, run, runs, vehicle)
                self.analysis = {**self.analysis, 'running': False, 'ok': True, **result}
            except Exception as exc:  # noqa: BLE001  画面に出す
                self.analysis = {**self.analysis, 'running': False, 'ok': False, 'error': str(exc) or type(exc).__name__}
        threading.Thread(target=work, daemon=True).start()

    def analysis_open(self, run_id, video):
        """走行を ecorun に書き出して（書き出し済みなら飛ばす）解析アプリで開く（analysis_open.py）。書き出しは数十秒〜数分なので裏で"""
        import analysis_open
        if self.ecorun and self.ecorun.get('running'):
            raise RuntimeError('ほかの走行を書き出している途中です。終わってからもう一度押してください')
        run = next((r for r in self.runs()['runs'] if r['id'] == run_id), None)
        if not run:
            raise KeyError(run_id)
        if video and run.get('video') == 'none':
            raise RuntimeError('この走行には動画がありません')
        app = analysis_open.find_app()
        if not app:   # すぐ返す（裏で走らせてから気づかない）
            raise RuntimeError(analysis_open.NOT_FOUND)
        self.ecorun = {'running': True, 'run': run_id, 'video': bool(video), 'started': time.time(), 'line': '準備しています'}

        def line(text):
            self.ecorun = {**self.ecorun, 'line': text[:200]}

        def work():
            try:
                result = analysis_open.open_run(self.pc.root.parent, run, bool(video), on_line=line, app=app)
                self.ecorun = {**self.ecorun, 'running': False, 'ok': True, **result}
            except Exception as exc:  # noqa: BLE001  画面に出す
                self.ecorun = {**self.ecorun, 'running': False, 'ok': False, 'error': str(exc) or type(exc).__name__}
        threading.Thread(target=work, daemon=True).start()

    def lap_clip(self, run_id, index):
        """周の表の index 番目の周の動画を、ブラウザで見られる形にして返す（lap_clip.py。初めては数秒〜十数秒）"""
        import lap_clip
        run = next((r for r in self.runs()['runs'] if r['id'] == run_id), None)
        laps = self.run_laps(run_id)['laps'] if run else []
        if not run or not 0 <= index < len(laps):
            raise KeyError(run_id)
        return lap_clip.make(self.pc.root.parent, run, index, laps[index])

    def lap_keep(self, run_id, index, clean):
        """周の動画を名前を付けて残す（clean なら公開用も）。公開用は数分かかるので裏で作り、様子は self.keep に置く"""
        import lap_clip
        if self.keep and self.keep.get('running'):
            raise RuntimeError('ほかの周の動画を作っている途中です。終わってからもう一度押してください')
        run = next((r for r in self.runs()['runs'] if r['id'] == run_id), None)
        laps = self.run_laps(run_id)['laps'] if run else []
        if not run or not 0 <= index < len(laps):
            raise KeyError(run_id)
        lap = laps[index]
        self.keep = {'running': True, 'run': run_id, 'n': index, 'clean': bool(clean), 'started': time.time(),
                     'name': f"{lap['lap']}周目"}

        def work():
            try:
                result = lap_clip.keep(self.pc.root.parent, run, index, lap, clean=clean)
                audio = result.pop('audio', None) or {}
                self.keep = {**self.keep, 'running': False, 'ok': True, **result,
                             'audio': {k: float(v) for k, v in audio.items() if isinstance(v, (int, float))}}
            except Exception as exc:  # noqa: BLE001  画面に出す
                self.keep = {**self.keep, 'running': False, 'ok': False, 'error': str(exc) or type(exc).__name__}
            except SystemExit as exc:   # 1周の動画の道具が理由つきで止まったとき
                self.keep = {**self.keep, 'running': False, 'ok': False, 'error': str(exc)}
        threading.Thread(target=work, daemon=True).start()

    def clip_path(self, name):
        """/media/<名前> で流す動画の場所（周の動画の置き場の中の .mp4 だけ）"""
        import lap_clip
        folder = (self.pc.root.parent / lap_clip.CLIP_DIR).resolve()
        path = (folder / name).resolve()
        if path.parent != folder or path.suffix != '.mp4' or not path.is_file():
            raise KeyError(name)
        return path

    def find_sd(self):
        self.sd['cards'] = sd_card.find_cards(self.sd_drives)
        drives = {c['drive'] for c in self.sd['cards']}
        self.sd['checked'] = {d: r for d, r in self.sd['checked'].items() if d in drives}

    def sd_job(self, name, drive, fn):
        """SDの作業。終わったらカードを探し直し、確かめ直す"""
        def work(job):
            try:
                fn(job)
            finally:
                if Path(drive.rstrip('\\') + '\\').exists():
                    self.sd['checked'][drive] = sd_card.check(drive, self.pc.root.parent, job)
                self.find_sd()
        if drive not in {c['drive'] for c in self.sd['cards']}:
            raise RuntimeError('そのSDカードが見つからない（「カードを探す」を押す）')
        self.start(name, work)

    def start(self, name, fn):
        with self.lock:
            if self.job and self.job.running:
                raise RuntimeError('ほかの作業の途中')
            job = self.job = Job(name)

        def work():
            try:
                fn(job)
                job.log(f'{name}：終わり')
            except InterruptedError:
                job.log(f'{name}：止めた')
            except Exception as exc:  # 画面に出す（窓にも）
                job.problems.append(str(exc))
                job.log(f'{name}：失敗 {exc}')
            finally:
                with self.lock:
                    self.refresh()
                job.running = False
        threading.Thread(target=work, daemon=True).start()

    def need_device(self):
        if not self.state:
            raise RuntimeError('本体がつながっていない')
        return self.link, self.state

    def action(self, path, body):
        groups = body.get('sessions')
        if path.startswith('/api/op/'):
            if not self.ops:
                raise RuntimeError('この開き方では操作できません（EcoLogger-App.cmd から開く）')
            return self.ops.action(path, body)
        if path == '/api/everything':
            def everything(job):
                job.step = '本体とSDカードを探す'
                with self.lock:  # 押す直前につないだ本体・挿したカードも拾う
                    self.link = None
                    self.refresh()
                    self.find_sd()
                    link = self.link if self.state else None
                collect_everything(link, self.pc, job, self.sd_drives, self.usb_blocked)
                job.step = '本体を数え直す'
                job.phase('本')
                with self.lock:   # 上の段（まだPCに無いもの・消え始めるまで）を、書き出しの前に回収したあとの数へ
                    self.link = None
                    self.refresh()
                self.export_new(job)
            self.start('回収', everything)
        elif path == '/api/phone':
            self.start('スマホから回収', lambda job: collect_phones(self.pc, job))
        elif path == '/api/refresh':
            with self.lock:
                self.link = None
                self.refresh()
        elif path == '/api/collect':
            link, state = self.need_device()
            self.start('吸い出し', lambda job: collect(link, state, self.pc, groups, job))
        elif path == '/api/delete':
            link, state = self.need_device()
            self.start('本体から消す', lambda job: delete_on_device(link, state, self.pc, groups, job))
        elif path == '/api/keep':
            link, state = self.need_device()
            g = next(s for s in describe(state, self.pc) if s['id'] == body['session'])
            with self.lock:
                set_keep(link, g['members'], bool(body.get('on')), g['logs'])
                self.refresh()
        elif path == '/api/join':
            self.start('1本につなげる', lambda job: join_session(self.pc, body['session'], job))
        elif path == '/api/backup':
            self.start('控えへ写す', lambda job: backup(self.pc, job))
        elif path == '/api/settings':
            with self.lock:
                self.pc.settings['backup'] = str(body.get('backup', '')).strip()
                self.pc.save_settings()
        elif path == '/api/cancel':
            if self.job:
                self.job.cancel = True
        elif path == '/api/sd/find':
            self.find_sd()
        elif path == '/api/sd/check':
            self.sd_job('SDを確かめる', body['drive'], lambda job: None)
        elif path == '/api/sd/collect':
            self.sd_job('SDから回収', body['drive'], lambda job: sd_card.collect(body['drive'], self.pc.root.parent, job))
        elif path == '/api/sd/empty':
            self.sd_job('SDを空にする', body['drive'], lambda job: sd_card.empty(body['drive'], self.pc.root.parent, job))
        elif path == '/api/sd/format':
            self.sd_job('SDをフォーマット', body['drive'], lambda job: sd_card.format_card(body['drive'], self.pc.root.parent, job))
        elif path == '/api/now/lte':
            if not self.watcher:
                raise RuntimeError('見張りが動いていない')
            if (self.now.get('lte') or {}).get('running'):
                raise RuntimeError('いま聞いている途中')
            self.now['lte'] = {'running': True}
            threading.Thread(target=self.watcher.ask_lte, daemon=True).start()
        elif path == '/api/report_run':
            self.report_run(str(body.get('id')))
        elif path == '/api/report_save':
            return self.report(str(body.get('id')), body)
        elif path == '/api/analysis_open':
            self.analysis_open(str(body.get('id')), bool(body.get('video')))
        elif path == '/api/analysis_app':   # 線を直すのは解析アプリだけ（SP-14-4）。走行を渡さずに開く
            import analysis_open
            analysis_open.open_app()
        elif path == '/api/lap_keep':
            self.lap_keep(str(body.get('id')), int(body.get('n', -1)), bool(body.get('clean')))
        elif path == '/api/pit_open':
            import pit_links
            pit_links.open_page(str(body.get('key')))   # 開けない理由は ValueError で画面へ（409）
        elif path == '/api/open':
            folder = self.pc.root / body.get('session', '')
            folder = folder if folder.is_dir() else self.pc.root
            if body.get('path'):  # 「回収する」の保存先（drive_logs の中だけ）
                p = Path(body['path']).resolve()
                if p.is_dir() and p.is_relative_to(self.pc.root.parent.resolve()):
                    folder = p
            if hasattr(os, 'startfile'):
                os.startfile(folder)
        else:
            raise KeyError(path)


def make_server(app, port):
    class Handler(BaseHTTPRequestHandler):
        def send(self, code, body, ctype='application/json; charset=utf-8'):
            data = body if isinstance(body, bytes) else json.dumps(body, ensure_ascii=False).encode()
            self.send_response(code)
            self.send_header('Content-Type', ctype)
            self.send_header('Cache-Control', 'no-store')
            self.send_header('Content-Length', str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def host_ok(self):
            return self.headers.get('Host', '') in (f'127.0.0.1:{self.server.server_port}', f'localhost:{self.server.server_port}')

        def send_file(self, path, ctype):
            """ファイルを流す。動画の早送り・巻き戻しのために、途中から（Range）にも応える"""
            size = path.stat().st_size
            start, end = 0, size - 1
            m = re.fullmatch(r'bytes=(\d*)-(\d*)', self.headers.get('Range', '') or '')
            if m and (m.group(1) or m.group(2)):
                if m.group(1):
                    start, end = int(m.group(1)), min(int(m.group(2)) if m.group(2) else size - 1, size - 1)
                else:
                    start = max(0, size - int(m.group(2)))
                if start > end:
                    self.send_response(416)
                    self.send_header('Content-Range', f'bytes */{size}')
                    self.end_headers()
                    return
                self.send_response(206)
                self.send_header('Content-Range', f'bytes {start}-{end}/{size}')
            else:
                self.send_response(200)
            self.send_header('Content-Type', ctype)
            self.send_header('Accept-Ranges', 'bytes')
            self.send_header('Content-Length', str(end - start + 1))
            self.end_headers()
            try:
                with open(path, 'rb') as f:
                    f.seek(start)
                    left = end - start + 1
                    while left > 0 and (chunk := f.read(min(1 << 20, left))):
                        self.wfile.write(chunk)
                        left -= len(chunk)
            except (ConnectionError, OSError):
                pass   # 見るのをやめた・先へ飛んだ

        def do_GET(self):
            if not self.host_ok():
                return self.send(403, {'error': 'host'})
            if self.path.startswith('/media/'):
                try:
                    return self.send_file(app.clip_path(urllib.parse.unquote(self.path[len('/media/'):])), 'video/mp4')
                except KeyError:
                    return self.send(404, {'error': 'not found'})
            if self.path.startswith('/api/clip?'):
                import lap_clip
                q = urllib.parse.parse_qs(self.path.split('?', 1)[1])
                try:
                    return self.send(200, app.lap_clip(q['id'][0], int(q['n'][0])))
                except (KeyError, ValueError, IndexError):
                    return self.send(404, {'error': 'その周が見つからない'})
                except (lap_clip.NoVideo, lap_clip.NoFfmpeg, OSError, subprocess.SubprocessError) as exc:
                    return self.send(409, {'error': str(exc)})
            if self.path == '/':
                return self.send(200, PAGE.read_bytes(), 'text/html; charset=utf-8')
            if self.path == '/course_lines.js':   # 「コースと線」の段のJS（画面が大きいので分けてある）
                return self.send(200, LINES_JS.read_bytes(), 'text/javascript; charset=utf-8')
            if self.path == '/report.js':         # 「走行を見る」のレポートの下書きのJS（同じく分けてある）
                return self.send(200, REPORT_JS.read_bytes(), 'text/javascript; charset=utf-8')
            if self.path == '/analysis_view.js':  # 解析の結果を見る所のJS
                return self.send(200, ANALYSIS_VIEW_JS.read_bytes(), 'text/javascript; charset=utf-8')
            if self.path.startswith('/api/report_data?id='):
                try:
                    return self.send(200, app.report_data(urllib.parse.unquote(self.path.split('=', 1)[1])))
                except KeyError:
                    return self.send(404, {'error': 'その走行が見つからない'})
                except (OSError, ValueError) as exc:
                    return self.send(409, {'error': str(exc)})
            if self.path.startswith('/api/report?id='):
                try:
                    return self.send(200, app.report(urllib.parse.unquote(self.path.split('=', 1)[1])))
                except KeyError:
                    return self.send(404, {'error': 'その走行が見つからない'})
                except (OSError, ValueError) as exc:
                    return self.send(409, {'error': f'走行記録を読めない: {exc}'})
            if self.path == '/settings.js':       # 「設定」の段のJS（同じく分けてある）
                return self.send(200, SETTINGS_JS.read_bytes(), 'text/javascript; charset=utf-8')
            if self.path == '/api/state':
                return self.send(200, app.snapshot())
            if self.path == '/api/pit':
                import pit_links
                return self.send(200, json.dumps(pit_links.view(pit_links.load_local()), ensure_ascii=False).encode())
            if self.path == '/api/runs':
                return self.send(200, app.runs())
            if self.path.startswith('/api/run?id='):
                try:
                    return self.send(200, app.run_laps(urllib.parse.unquote(self.path.split('=', 1)[1])))
                except KeyError:
                    return self.send(404, {'error': 'その走行が見つからない'})
                except (OSError, ValueError) as exc:
                    return self.send(409, {'error': f'走行記録を読めない: {exc}'})
            self.send(404, {'error': 'not found'})

        def do_POST(self):
            # ほかのページから押されないように、この画面だけが付ける印と、127.0.0.1あての名前を確かめる
            raw = self.rfile.read(min(int(self.headers.get('Content-Length') or 0), 1 << 20))
            if not self.host_ok() or self.headers.get('X-Video-Collect') != '1':
                return self.send(403, {'error': '操作の印が無い'})
            try:
                body = json.loads(raw or b'{}')
                result = app.action(self.path, body)   # 返すものがある操作（線の確認など）は、返事に入れる
                self.send(200, {**(result if isinstance(result, dict) else {}), 'ok': True})
            except KeyError:
                self.send(404, {'error': 'not found'})
            except (RuntimeError, OSError, StopIteration, ValueError) as exc:
                self.send(409, {'error': str(exc) or type(exc).__name__})

        def log_message(self, *args):
            pass

    try:
        return OnlyServer(('127.0.0.1', port), Handler)
    except OSError:
        return OnlyServer(('127.0.0.1', 0), Handler)


class OnlyServer(ThreadingHTTPServer):
    """同じ番号で2つ目が待てないようにする。Windowsは「使い回し可」にすると、
    もう開いている回収アプリと同じ番号で2つ目も待ててしまい、画面の読み込みやボタンが
    回収中でない方へ届く（2026-11-11、SDの回収中に2つ目を開いて起きた）"""
    allow_reuse_address = False

    def server_bind(self):
        if hasattr(socket, 'SO_EXCLUSIVEADDRUSE'):
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()


def running_app(port):
    """この番号で回収アプリがもう開いていれば、そのURL"""
    url = f'http://127.0.0.1:{port}/'
    try:
        with urllib.request.urlopen(url + 'api/state', timeout=3) as r:
            state = json.loads(r.read())
    except (OSError, ValueError):
        return None
    return url if isinstance(state, dict) and 'job' in state and 'sd' in state else None


def serve(app, port, open_browser=True, tab=''):
    server = make_server(app, port)
    url = f'http://127.0.0.1:{server.server_port}/' + (f'#{tab}' if tab else '')
    print(f'回収アプリ: {url} （止めるときはこの窓を閉じる）')
    if open_browser:
        webbrowser.open(url)
    server.serve_forever()


def collect_cli(out, log=print, ssh_host=None):
    """画面なしで未回収をすべて吸い出す（Collect-Logs.cmd から。USBのときだけ）。取った本数を返す"""
    link = find_link(ssh_host, log)
    if not link:
        log('  USBでつないだUNO Qが見つかりません（動画はUSBのときだけ回収。ドックを外してPCへ直接つなぐ）。')
        return 0
    pc = PcStore(out)
    state = list_device(link)
    job = Job('吸い出し')
    job.log = lambda text: log('  v2_video: ' + text)
    n = collect(link, state, pc, None, job)
    for problem in job.problems:
        log(f'  【要確認】{problem}')
    after = list_device(link)
    log(f'  v2_video: 本体の空き {after.free / 1e9:.1f}GB、あと約{after.minutes_left():.0f}分録れる（回収済みは本体が空きの要るときに消す）')
    return n


def main(argv=None):
    parser = argparse.ArgumentParser(description='Ver.2の走行映像をPCへ吸い出す（ネット不要）')
    parser.add_argument('--out', type=Path, default=REPO / 'drive_logs' / 'v2_video')
    parser.add_argument('--ssh', default='unoq', help='USBで見つからないときに使うsshの名前（空でsshを使わない）')
    parser.add_argument('--port', type=int, default=8791)
    parser.add_argument('--no-browser', action='store_true')
    parser.add_argument('--collect-all', action='store_true', help='画面なしで未回収をすべて吸い出す')
    parser.add_argument('--tab', choices=['now', 'collect', 'pit', 'settings', 'lines', 'runs'], default='now', help='開いたときに出す段（既定は「いまの様子」）')
    args = parser.parse_args(argv)
    if args.collect_all:
        try:
            collect_cli(args.out, ssh_host=args.ssh or None)
            return 0
        except (OSError, RuntimeError, subprocess.SubprocessError) as exc:
            print(f'【要確認】{exc}')
            return 1
    url = running_app(args.port)
    if url:
        print(f'回収アプリはもう開いています。その画面を開きます: {url}')
        print('（回収中ならそのまま続いています。この窓は閉じてかまいません）')
        if not args.no_browser:
            webbrowser.open(url + f'#{args.tab}')
        return 0
    app = build_app(args.out, args.ssh or None)
    serve(app, args.port, not args.no_browser, args.tab)
    return 0


def build_app(out=None, ssh_host='unoq'):
    """画面の裏（App）を作り、本体を探し始める。専用の窓（ecologger_window.py）からも使う"""
    app = App(PcStore(out or REPO / 'drive_logs' / 'v2_video'), ssh_host)
    import analysis_open
    app.runs_file = analysis_open.RUNS_FILE   # 解析アプリの「ロガーの走行」が読む（SP-14-5）
    app.find_sd()
    # 本体は裏で探し続ける（ロガーが無くても画面はすぐ開く。つながったら自分で読み始める。2026-11-13、SP-3-3）
    import now_status
    import app_ops
    app.watcher = now_status.Watcher(app)
    app.ops = app_ops.Ops(app)
    app.watcher.start()
    import course_sync
    course_sync.start(app)    # 保存してある線を5Bの1か所と合わせ、本体の線を5Bへ知らせる（SP-14-6）
    return app


def busy_text(app):
    """いま途中の作業（閉じると止まるもの）の説明。無ければ空"""
    if app.job and app.job.running:
        return f'「{app.job.name}」の途中です'
    for attr, what in (('ecorun', '解析アプリで開くための書き出し'), ('analysis', 'レポートの解析'), ('keep', '周の動画を残す作業')):
        st = getattr(app, attr, None)
        if isinstance(st, dict) and st.get('running'):
            return f'{what}の途中です'
    return ''


if __name__ == '__main__':
    sys.exit(main())
