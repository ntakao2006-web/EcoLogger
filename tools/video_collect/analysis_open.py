"""「走行を見る」の走行の行から、解析アプリ（別のリポジトリ ecologger-analysis、SP-10）で開く（SP-10-8、2026-11-14）。

    1. その走行を ecorun の形に書き出す（tools/analysis_export/export_session.py）。置き場は drive_logs/sessions/<走行のid>.ecorun。
       動画も入れるときは <走行のid>_video.ecorun（動画はキーフレームの所で切って写すので、走行の長さぶんの大きさになる）。
       書き出しが走行記録より新しく、書き出しに入っているコースの線が今のコースの設定（tools/setups/courses/<コース>.json）と
       同じなら、書き出し直さない。線が違えば書き出し直す（現地で直した線が、回収のあとでスマホから5B経由でPCの写しへ降りてきたとき。
       2026-12-04、作手の前）。測位はシールドのSD（v2_sd）にその時間の解があればそこから取る
       （10Hz全部の解）。SDは別の日に回収したカードに残っていることがあるので（SUGO 11/8 の解は 11/11 に回収したSD）、
       その走行のフォルダーのSD、その日より後に回収したSDの順に、書き出しの道具へ渡す（道具が時間の合うものを選ぶ）。
    2. 解析アプリを起こし、書き出した走行を渡す。解析アプリがもう開いていれば、アプリの側でそちらへ渡して窓を前に出す。

解析アプリの場所（上から順に探す）：
    環境変数 ECOLOGGER_ANALYSIS                       exe か、リポジトリのフォルダー
    %USERPROFILE%\\.ecologger\\analysis_app.txt          1行目に、exe か、リポジトリのフォルダー
    %USERPROFILE%\\.ecologger\\EcoLogger-Analysis\\      配る zip を広げた所（EcoLogger-Analysis.exe）
    このリポジトリの隣の EcoLogger-Analysis\\          開発の手元（.venv があればそのソースを、無ければ dist の exe を）
%LOCALAPPDATA% は Claude のアプリから動かしたときだけ振り替えられるので使わない（CLAUDE.md）。

解析アプリを起こすとき、%USERPROFILE%\\.ecologger\\courses_dir.txt にこのリポジトリのコースの設定のフォルダーを書く。
解析アプリはそこからコースの設定を読み、直した線を書き戻す（SP-10-45。本体へ入れるのはこのアプリの「コースと線」）。
"""
import os
import shutil
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
COURSES = REPO / 'tools' / 'setups' / 'courses'
EXPORTER = REPO / 'tools' / 'analysis_export' / 'export_session.py'
APP_NAME = 'EcoLogger-Analysis'
VIDEO_MB_PER_MIN = 76.0          # 焼き込み動画の大きさの目安（SUGO 11/8：443MB／5分48秒）
RELEASES = 'https://github.com/ntakao2006-web/ecologger-analysis/releases'
NOT_FOUND = (f'解析アプリが見つかりません。{RELEASES} から zip（{APP_NAME}-<版>-win64.zip）を落として %USERPROFILE%\\.ecologger\\ に広げるか、'
             '%USERPROFILE%\\.ecologger\\analysis_app.txt の1行目に exe かリポジトリのフォルダーを書いてください')


def _from_place(p):
    """exe・リポジトリのフォルダー・zip を広げたフォルダーから、起こし方 (argv, cwd) を作る。使えなければ None"""
    p = Path(p).expanduser()
    if p.is_file() and p.suffix.lower() == '.exe':
        return [str(p)], str(p.parent)
    if not p.is_dir():
        return None
    venv = p / '.venv' / 'Scripts' / 'pythonw.exe'
    if venv.is_file() and (p / 'ecoanalysis' / '__init__.py').is_file():
        return [str(venv), '-m', 'ecoanalysis'], str(p)
    for exe in (p / f'{APP_NAME}.exe', p / 'dist' / APP_NAME / f'{APP_NAME}.exe'):
        if exe.is_file():
            return [str(exe)], str(exe.parent)
    return None


def find_app(home=None, repo=REPO, env=None):
    """解析アプリの起こし方 (argv, cwd, どこで見つけたか)。見つからなければ None"""
    home = Path(home or Path.home())
    env = os.environ if env is None else env
    places = []
    if env.get('ECOLOGGER_ANALYSIS'):
        places.append((env['ECOLOGGER_ANALYSIS'], '環境変数 ECOLOGGER_ANALYSIS'))
    txt = home / '.ecologger' / 'analysis_app.txt'
    try:
        line = txt.read_text(encoding='utf-8').strip().splitlines()[0].strip().strip('"')
        if line:
            places.append((line, str(txt)))
    except (OSError, IndexError):
        pass
    places.append((home / '.ecologger' / APP_NAME, f'%USERPROFILE%\\.ecologger\\{APP_NAME}'))
    places.append((Path(repo).parent / APP_NAME, f'リポジトリの隣の {APP_NAME}'))
    for place, where in places:
        got = _from_place(place)
        if got:
            return got[0], got[1], where
    return None


def session_dir(drive_logs, run, video):
    return Path(drive_logs) / 'sessions' / f'{run["id"]}{"_video" if video else ""}.ecorun'


def log_path(drive_logs, run):
    return Path(drive_logs) / run['log']


def line_changed(out, cid, folder=None):
    """書き出しに入っているコースの線が、今のコースの設定と違えば True。コースが分からない・設定が無ければ False（書き出し直しても同じため）"""
    if not cid:
        return False
    import json
    import run_index
    now = run_index.course_block(cid, folder or COURSES)
    if now is None:
        return False
    try:
        was = json.loads((Path(out) / 'session.json').read_text(encoding='utf-8')).get('course')
    except (OSError, ValueError, AttributeError):
        return True
    dump = lambda x: json.dumps(x, sort_keys=True, ensure_ascii=False)   # noqa: E731
    return dump(was) != dump(now)


def export_rev(exporter=EXPORTER):
    """書き出しの道具の作りの版（export_session.EXPORT_REV）。道具を読み込まずに、ファイルの行から読む（pandas を起こさない）"""
    import re
    try:
        m = re.search(r'^EXPORT_REV\s*=\s*(\d+)', Path(exporter).read_text(encoding='utf-8'), re.M)
    except OSError:
        return 1
    return int(m.group(1)) if m else 1


def written_rev(out):
    """書き出しを作った道具の版（session.json の created_by の rev。書いていない前の版は 1）"""
    import json
    import re
    try:
        by = json.loads((Path(out) / 'session.json').read_text(encoding='utf-8')).get('created_by') or ''
    except (OSError, ValueError, AttributeError):
        return 0
    m = re.search(r'rev(\d+)', str(by))
    return int(m.group(1)) if m else 1


def is_fresh(out, csv, cid=None, folder=None, check_rev=True):
    """書き出しが走行記録より新しく、書き出しの道具の版が今と同じで、コースの線も今の設定と同じなら True（書き出し直さない）。
    道具の版は、車の軸の姿勢と「生データ」の印を足したとき（SP-20、2026-12-06）に入れた：前の版の書き出しは書き出し直す。
    check_rev=False は版を見ない（回収のあとの自動の書き出し用。版が古いだけの走行は、解析アプリで開くときに書き出し直す）"""
    meta = Path(out) / 'session.json'
    try:
        if meta.stat().st_mtime < Path(csv).stat().st_mtime:
            return False
    except OSError:
        return False
    if check_rev and written_rev(out) < export_rev():
        return False
    return not line_changed(out, cid, folder)


def sd_folders(drive_logs, csv, limit=6):
    """測位を探すSDのフォルダー：その走行の v2_sd、その日以後に回収した v2_sd（日の古い順）。走行記録は drive_logs/<日>/runNN_*/v2_emmc/"""
    csv = Path(csv)
    own = csv.parent.parent / 'v2_sd'
    day = csv.parent.parent.parent.name
    out = [own] if own.is_dir() else []
    for sd in sorted(Path(drive_logs).glob('*/run*/v2_sd')):
        if sd.is_dir() and sd.parent.parent.name >= day and sd.resolve() != own.resolve():
            out.append(sd)
    return out[:limit]


def console_python(exe=None):
    """書き出しの道具を動かす Python。pythonw.exe（デスクトップのアイコンから起こしたEcoLogger）なら、隣の python.exe にする。
    pythonw には黒い窓（コンソール）が無いので、CREATE_NO_WINDOW で起こしても効かず、動画つきの書き出しで道具が章ごとに呼ぶ
    ffmpeg・ffprobe が、そのたびに新しい黒い窓を開いていた（2026-12-10 ユーザー「動画をインポートする際にターミナルのウィンドウが出てくる」）。
    python.exe なら CREATE_NO_WINDOW で隠れた窓を持って動き、ffmpeg・ffprobe もその窓を借りるので出ない"""
    py = Path(exe or sys.executable)
    if py.name.lower() == 'pythonw.exe' and py.with_name('python.exe').is_file():
        return str(py.with_name('python.exe'))
    return str(py)


def export_argv(csv, out, video, sds=(), python=None):
    argv = [python or console_python(), '-u', str(EXPORTER), str(csv), '--out', str(out)]   # -u：進み具合の行を溜めずに渡す
    for sd in sds:
        argv += ['--sd', str(sd)]
    if video:
        argv.append('--video')
    return argv


def video_mb(run):
    return round((run.get('video_minutes') or 0) * VIDEO_MB_PER_MIN)


def run_export(argv, on_line=None, timeout=3600):
    """書き出しの道具を動かし、出力の行を on_line へ渡す。失敗したら RuntimeError（最後の数行つき）"""
    env = {**os.environ, 'PYTHONIOENCODING': 'utf-8'}
    flags = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
    p = subprocess.Popen(argv, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding='utf-8', errors='replace',
                         env=env, cwd=str(REPO), creationflags=flags)
    lines = []
    try:
        for line in p.stdout:
            line = line.rstrip()
            if line:
                lines.append(line)
                if on_line:
                    on_line(line)
        p.wait(timeout)
    except subprocess.TimeoutExpired:
        p.kill()
        raise RuntimeError('書き出しが終わらない（1時間）')
    finally:
        p.stdout.close()
    if p.returncode:
        raise RuntimeError('書き出しに失敗：' + ' / '.join(lines[-3:])[:400])
    return lines


def tell_courses_dir(home=None, repo=REPO):
    """解析アプリへ、コースの設定のフォルダーを知らせる（~/.ecologger/courses_dir.txt。同じなら書かない）"""
    txt = Path(home or Path.home()) / '.ecologger' / 'courses_dir.txt'
    want = str(Path(repo) / 'tools' / 'setups' / 'courses') + '\n'
    try:
        if txt.is_file() and txt.read_text(encoding='utf-8') == want:
            return
        txt.parent.mkdir(parents=True, exist_ok=True)
        txt.write_text(want, encoding='utf-8')
    except OSError:
        pass                     # 知らせられなくても、解析アプリは隣のリポジトリを探す


def launch(app, out):
    """解析アプリを、このアプリと切り離して起こす（このアプリを閉じても解析アプリは残る）"""
    argv, cwd, _ = app
    tell_courses_dir()
    flags = getattr(subprocess, 'DETACHED_PROCESS', 0) | getattr(subprocess, 'CREATE_NEW_PROCESS_GROUP', 0)
    subprocess.Popen(argv + [str(out)], cwd=cwd, creationflags=flags, close_fds=True,
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def open_app(app=None):
    """走行を渡さずに解析アプリを開く（「いまの様子」の「線を直す」から。線を直すのは解析アプリだけ。SP-14-4）。
    開いていれば、その窓を前に出すだけ。見つからなければ RuntimeError"""
    app = app or find_app()
    if not app:
        raise RuntimeError(NOT_FOUND)
    argv, cwd, _ = app
    tell_courses_dir()
    flags = getattr(subprocess, 'DETACHED_PROCESS', 0) | getattr(subprocess, 'CREATE_NEW_PROCESS_GROUP', 0)
    subprocess.Popen(argv, cwd=cwd, creationflags=flags, close_fds=True,
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def export(drive_logs, run, video, on_line=None, python=None):
    """走行を ecorun に書き出す（書き出しが新しければ飛ばす）。(書き出した所, 書き出したか)。できなければ RuntimeError"""
    csv = log_path(drive_logs, run)
    if not csv.is_file():
        raise RuntimeError(f'走行記録が無い：{run["log"]}')
    out = session_dir(drive_logs, run, video)
    exported = False
    if not is_fresh(out, csv, run.get('course')):
        need = video_mb(run) * 1.2e6 if video else 0
        free = shutil.disk_usage(drive_logs).free
        if need > free:
            raise RuntimeError(f'PCの空きが足りません（動画に約{need / 1e9:.1f}GB要るのに、空きは{free / 1e9:.1f}GB）。動画なしで開いてください')
        sds = sd_folders(drive_logs, csv)
        try:
            run_export(export_argv(csv, out, video, sds, python), on_line)
        except RuntimeError:
            if not sds:
                raise
            if on_line:
                on_line('SDを読むところで止まったので、本体の記録の測位で書き出し直します')
            run_export(export_argv(csv, out, video, (), python), on_line)
        exported = True
    return out, exported


def open_run(drive_logs, run, video, on_line=None, app=None, python=None):
    """走行を書き出して（要るときだけ）解析アプリで開く。{out, exported, sd, app, where}"""
    app = app or find_app()
    if not app:
        raise RuntimeError(NOT_FOUND)
    out, exported = export(drive_logs, run, video, on_line, python)
    launch(app, out)
    return {'out': str(out), 'exported': exported, 'gnss': gnss_source(out), 'where': app[2]}


AUTO_DAYS = 7          # 回収のあと自動で書き出すのは、終わってからこの日数までの走行（古い走行をまとめて書き出さない）
AUTO_MIN_MINUTES = 3   # これより短い走行（車庫で電源を入れただけ等）は書き出さない


def auto_targets(drive_logs, runs, now=None, days=AUTO_DAYS):
    """回収のあと自動で書き出す走行（動画なし）：最近で、まだ書き出していないか、書き出しが古い（走行記録・コースの線）もの。
    書き出しの道具の版が古いだけの走行は選ばない（版を上げた次の回収で、最近7日の全部を書き出し直して回収が長くなった。2026-12-07）。
    その走行は解析アプリの一覧で「書き出していない」になり、開くときに書き出し直す"""
    import time
    now = time.time() if now is None else now
    out = []
    for run in runs:
        if run.get('end', 0) < now - days * 86400 or (run.get('minutes') or 0) < AUTO_MIN_MINUTES:
            continue
        csv = log_path(drive_logs, run)
        if csv.is_file() and not is_fresh(session_dir(drive_logs, run, False), csv, run.get('course'), check_rev=False):
            out.append(run)
    return out


def run_entry(drive_logs, run, names=None):
    """解析アプリの「ロガーの走行」に出す1行（~/.ecologger/logger_runs.json。SP-14-5）"""
    csv = log_path(drive_logs, run)
    done = {}
    for video in (False, True):
        out = session_dir(drive_logs, run, video)
        done[video] = str(out) if csv.is_file() and is_fresh(out, csv, run.get('course')) else None
    return {'id': run['id'], 'day': run.get('day'), 'start': run.get('start'), 'end': run.get('end'), 'minutes': run.get('minutes'),
            'laps': run.get('laps'), 'course': run.get('course'), 'course_name': (names or {}).get(run.get('course')) or run.get('course'),
            'video': run.get('video'), 'video_minutes': run.get('video_minutes'), 'ecorun': done[False], 'ecorun_video': done[True]}


RUNS_FILE = Path.home() / '.ecologger' / 'logger_runs.json'


def write_runs(drive_logs, runs, names=None, where=None):
    """回収した走行の一覧を、解析アプリが読む所へ書く（中身が同じなら書かない）"""
    import json
    where = Path(where or RUNS_FILE)
    data = {'format': 1, 'root': str(drive_logs), 'runs': [run_entry(drive_logs, r, names) for r in runs]}
    text = json.dumps(data, ensure_ascii=False, indent=1)
    try:
        if where.is_file() and where.read_text(encoding='utf-8') == text:
            return
        where.parent.mkdir(parents=True, exist_ok=True)
        tmp = where.with_suffix('.tmp')
        tmp.write_text(text, encoding='utf-8')
        tmp.replace(where)
    except OSError:
        pass


def gnss_source(out):
    """書き出した走行の測位の出どころ（'sd'・'logger'。読めなければ ''）"""
    import json
    try:
        return (json.loads((Path(out) / 'session.json').read_text(encoding='utf-8')).get('gnss') or {}).get('source', '')
    except (OSError, ValueError):
        return ''
