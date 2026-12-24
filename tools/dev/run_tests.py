#!/usr/bin/env python3
"""リポジトリの試験を1つの入口から回す（RF-0-1、2026-12-13）。標準ライブラリだけで動く。

    python tools/dev/run_tests.py                 # ふだんの組（Python・ファームのg++・node）
    python tools/dev/run_tests.py --all           # 重いもの（再生の試験台・Android）も
    python tools/dev/run_tests.py --only python --match video_collect
    python tools/dev/run_tests.py --json outputs/refactor_baseline_20261213/result.json

組（--only で選ぶ。複数は , で区切る）:
  python   追跡している test_*.py のうち unittest のもの。ファイルごとに、そのフォルダーを作業場所にして
           `python -m unittest <名前>` で回す（多くの試験が自分のフォルダーを sys.path に入れて読み合うため、
           1本ずつ別のプロセスにする）。本体・自宅のサーバー（Linux）で動くフォルダー（LINUX_DIRS）の試験は、
           WSL の /root/ecocap-venv（fastapi・msgpack・pydantic 入り。本体の Docker と同じく EcoCapture-Web/vendor を
           PYTHONPATH に入れる）で回す。WSL かその環境が無ければ Windows の Python で回す。
           2026-12-24に websockets==15.0.1（5Bと同じ版。test_live_bridge）と setuptools<81（pkg_resources が
           入っている版。test_hardware のSDの試験）を足した。環境を作り直すときはこれも pip で入れる
  cpp      firmware/ecologger_v2/tests/test_*.cpp を WSL の g++ で組んで回す（各ファイルの頭の書き方と同じ）
  node     EcoCapture-Web/test_map.cjs
  replay   firmware/ecologger_v2/tests/host/test_replay.py（WSLのg++とSUGOのSD drive_logs/ が要る。数分かかる）
  android  android-logger の :app と :operate の testDebugUnitTest（Android Studio の jbr が要る）
  fwsize   本体のSTM32のファームを build_pc.sh で組み、静的集計が起動を確かめた上限（FW_LIMIT）を超えたら落とす
           （~/arduino-unoq の組み立ての道具が要る。書き込みはしない）
  eol      .gitattributes で LF と決めたファイル（.sh・.py など本体へ写すもの）が、作業ツリーで CRLF になっていないか
既定は eol,python,cpp,node。--all で全部。道具が無い組は「飛ばした」と理由を出す（落ちた扱いにしない）。

手で回すもの（引数や機器が要るので、ここでは回さない）は最後に一覧で出す。
"""
import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
EXCLUDE = re.compile(r'^(archive/|outputs/|\.claude/)|/vendor/|pymcuprog|^pic18f26q84_blink\.X/')
# 引数・機器・画面が要るので自動では回さないもの（理由つき）
MANUAL = {
    'firmware/ecologger_v2/tests/test_sd_full_fat.py': 'test_sd_full が書き出したカードの像を引数に取る',
    'firmware/ecologger_v2/tests/host/test_replay.py': '--only replay（または --all）で回す',
}
JBR = Path(r'C:\Program Files\Android\Android Studio\jbr')
# Linux の上で動くもの（本体の Docker・本体の systemd・5B）。fcntl・os.getuid・SIGSTOP・unix ソケットを使う
LINUX_DIRS = ('EcoCapture-Web/', 'RaceCapture-UNOQ/', 'tools/home_telemetry/')
WSL_VENV = '/root/ecocap-venv/bin/python'
ENV = {**os.environ, 'PYTHONIOENCODING': 'utf-8'}  # 窓でなく管へ書くとき cp932 で落ちる道具があるため
_wsl_ok = None


def wsl_python():
    global _wsl_ok
    if _wsl_ok is None:
        _wsl_ok = bool(shutil.which('wsl')) and run(['wsl', '-e', 'test', '-x', WSL_VENV], REPO, 60)[0] == 0
    return _wsl_ok


def tracked():
    out = subprocess.run(['git', 'ls-files'], cwd=REPO, capture_output=True, text=True, check=True).stdout
    return [p for p in out.splitlines() if not EXCLUDE.search(p)]


def wsl_path(p):
    p = Path(p).resolve()
    return '/mnt/' + p.drive[0].lower() + p.as_posix()[2:]


def run(cmd, cwd, timeout, env=None):
    t = time.time()
    try:
        r = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, encoding='utf-8',
                           errors='replace', timeout=timeout, env=env or ENV)
        return r.returncode, r.stdout + r.stderr, time.time() - t
    except subprocess.TimeoutExpired as e:
        out = (e.stdout or b'') + (e.stderr or b'')
        if isinstance(out, bytes):
            out = out.decode('utf-8', 'replace')
        return None, out + f'\n[{timeout}秒で打ち切った]', time.time() - t
    except FileNotFoundError as e:
        return None, str(e), time.time() - t


def unittest_counts(text):
    ran = re.findall(r'^Ran (\d+) tests?', text, re.M)
    n = int(ran[-1]) if ran else 0
    skipped = sum(int(x) for x in re.findall(r'skipped=(\d+)', text))
    return n, skipped


def suite_python(files, args):
    for f in files:
        if not re.search(r'(^|/)test_[^/]*\.py$', f) or f in MANUAL:
            continue
        src = (REPO / f).read_text(encoding='utf-8', errors='replace')
        if 'unittest' not in src:
            yield {'suite': 'python', 'name': f, 'status': 'manual', 'note': 'unittest ではない'}
            continue
        p = REPO / f
        where = 'windows'
        if f.startswith(LINUX_DIRS) and wsl_python():
            where = 'wsl'
            sh = (f"cd '{wsl_path(p.parent)}' && PYTHONPATH='{wsl_path(REPO / 'EcoCapture-Web/vendor')}' "
                  f"PYTHONIOENCODING=utf-8 PYTHONDONTWRITEBYTECODE=1 {WSL_VENV} -m unittest {p.stem}")
            code, out, sec = run(['wsl', '-e', 'sh', '-c', sh], REPO, args.timeout)
        else:
            code, out, sec = run([sys.executable, '-m', 'unittest', p.stem], p.parent, args.timeout)
        n, skipped = unittest_counts(out)
        note = ''
        if code is None:
            status = 'timeout' if '打ち切った' in out else 'error'
        else:
            status = 'pass' if code == 0 else 'fail'
        missing = re.findall(r"ModuleNotFoundError: No module named '([\w.]+)'", out)
        if status == 'fail' and missing and n <= 1 and 'failures=' not in out:
            status, note = 'skip', f'{where}に {missing[0]} が無い'
        yield {'suite': 'python', 'name': f, 'status': status, 'tests': n, 'skipped': skipped, 'where': where,
               'note': note, 'seconds': round(sec, 1), 'tail': '' if status == 'pass' else out[-1500:]}


def suite_cpp(files, args):
    if not shutil.which('wsl'):
        yield {'suite': 'cpp', 'name': '(全部)', 'status': 'skip', 'note': 'wsl が無い'}
        return
    base = REPO / 'firmware/ecologger_v2'
    for f in files:
        if not re.fullmatch(r'firmware/ecologger_v2/tests/test_[^/]*\.cpp', f):
            continue
        stem = Path(f).stem
        rel = Path(f).relative_to('firmware/ecologger_v2').as_posix()
        sh = (f"cd '{wsl_path(base)}' && g++ -std=c++17 -O1 -Wall -o /tmp/rt_{stem} {rel} "
              f"&& /tmp/rt_{stem}")
        code, out, sec = run(['wsl', '-e', 'sh', '-c', sh], REPO, args.timeout)
        status = 'pass' if code == 0 else ('timeout' if code is None else 'fail')
        yield {'suite': 'cpp', 'name': f, 'status': status, 'seconds': round(sec, 1),
               'tail': '' if status == 'pass' else out[-1500:]}


def suite_node(files, args):
    node = shutil.which('node')
    for f in files:
        if not f.endswith('.cjs') or not re.search(r'(^|/)test_', f):
            continue
        if not node:
            yield {'suite': 'node', 'name': f, 'status': 'skip', 'note': 'node が無い'}
            continue
        p = REPO / f
        code, out, sec = run([node, p.name], p.parent, args.timeout)
        status = 'pass' if code == 0 else ('timeout' if code is None else 'fail')
        yield {'suite': 'node', 'name': f, 'status': status, 'seconds': round(sec, 1),
               'tail': '' if status == 'pass' else out[-1500:]}


def suite_replay(files, args):
    f = 'firmware/ecologger_v2/tests/host/test_replay.py'
    if not shutil.which('wsl'):
        yield {'suite': 'replay', 'name': f, 'status': 'skip', 'note': 'wsl が無い'}
        return
    if not (REPO / 'drive_logs').is_dir():
        yield {'suite': 'replay', 'name': f, 'status': 'skip', 'note': 'drive_logs/ が無い（リポジトリに入らない走行記録）'}
        return
    code, out, sec = run([sys.executable, str(REPO / f)], REPO, max(args.timeout, 1800))
    status = 'pass' if code == 0 else ('timeout' if code is None else 'fail')
    yield {'suite': 'replay', 'name': f, 'status': status, 'seconds': round(sec, 1),
           'tail': out[-1500:] if status != 'pass' else out[-300:]}


def suite_android(files, args):
    root = REPO / 'android-logger'
    if not (JBR / 'bin').is_dir():
        yield {'suite': 'android', 'name': 'android-logger', 'status': 'skip', 'note': f'{JBR} が無い'}
        return
    # gradlew.bat はフルパスで呼ぶ（NoDefaultCurrentDirectoryInExePath があると cmd がいまのフォルダーを探さない）
    cmd = ['cmd', '/c', str(root / 'gradlew.bat'), '--no-daemon', '-q', ':app:testDebugUnitTest', ':operate:testDebugUnitTest']
    code, out, sec = run(cmd, root, max(args.timeout, 1800), env={**ENV, 'JAVA_HOME': str(JBR)})
    status = 'pass' if code == 0 else ('timeout' if code is None else 'fail')
    yield {'suite': 'android', 'name': 'android-logger :app :operate', 'status': status,
           'seconds': round(sec, 1), 'tail': '' if status == 'pass' else out[-2000:]}


def suite_eol(files, args):
    # 本体の更新は作業ツリーから写すので、CRLF の .sh は本体で動かない（2026-09-01 に踏んだ。2026-12-13 は書き換えの道具で17本）
    code, out, sec = run(['git', 'ls-files', '--eol'], REPO, 60)
    bad = [line.split('\t')[-1] for line in out.splitlines() if 'w/crlf' in line and 'eol=lf' in line]
    yield {'suite': 'eol', 'name': '改行（LFと決めたファイル）', 'status': 'fail' if code or bad else 'pass',
           'seconds': round(sec, 1), 'note': f'CRLFのもの {len(bad)}本' if bad else 'すべてLF',
           'tail': '\n'.join(bad[:50]) or out[-500:] if code or bad else ''}


FW_LIMIT = 130365  # 起動を確かめた静的集計の最大（firmware/ecologger_v2/README.md）。130,601 B は起動しなかった


def suite_fwsize(files, args):
    name = 'firmware/ecologger_v2（静的集計）'
    tools = Path(os.environ.get('ARDUINO_UNOQ', Path.home() / 'arduino-unoq'))
    bash = shutil.which('sh')
    if not (tools / 'bin').is_dir() or not bash:
        yield {'suite': 'fwsize', 'name': name, 'status': 'skip', 'note': f'{tools} か sh が無い'}
        return
    import tempfile
    with tempfile.TemporaryDirectory() as tmp:
        src = REPO / 'firmware/ecologger_v2'
        code, out, sec = run([bash, str(src / 'build_pc.sh'), str(src), tmp], REPO, max(args.timeout, 900))
        audit = Path(tmp) / 'build' / 'image-audit.json'
        if code != 0 or not audit.is_file():
            yield {'suite': 'fwsize', 'name': name, 'status': 'fail', 'seconds': round(sec, 1), 'tail': out[-1500:]}
            return
        d = json.loads(audit.read_text(encoding='utf-8'))
    total, image = d['static_allocated_bytes'], d['image_bytes']
    ok = total <= FW_LIMIT and d['partition_remaining_bytes'] >= 0
    yield {'suite': 'fwsize', 'name': name, 'status': 'pass' if ok else 'fail', 'seconds': round(sec, 1),
           'note': f'静的集計 {total:,} B（上限 {FW_LIMIT:,} B まで {FW_LIMIT - total:,} B）・像 {image:,} B・{d["image_sha256"][:8]}',
           'static_bytes': total, 'image_bytes': image, 'image_sha256': d['image_sha256']}


SUITES = {'python': suite_python, 'cpp': suite_cpp, 'node': suite_node,
          'replay': suite_replay, 'android': suite_android, 'fwsize': suite_fwsize, 'eol': suite_eol}
DEFAULT = ['eol', 'python', 'cpp', 'node']
MARK = {'pass': '○', 'fail': '×', 'error': '×', 'timeout': '×', 'skip': '－', 'manual': '手'}


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--only', help='回す組（python,cpp,node,replay,android）')
    ap.add_argument('--all', action='store_true', help='重い組も全部回す')
    ap.add_argument('--match', help='名前にこの文字を含むものだけ')
    ap.add_argument('--timeout', type=int, default=600, help='1本あたりの秒（既定600）')
    ap.add_argument('--json', help='結果をこのファイルへJSONで書く')
    ap.add_argument('-v', '--verbose', action='store_true', help='落ちたものの出力の終わりを出す')
    args = ap.parse_args()
    names = list(SUITES) if args.all else (args.only.split(',') if args.only else DEFAULT)
    for n in names:
        if n not in SUITES:
            ap.error(f'知らない組: {n}')
    files = tracked()
    if args.match:
        files = [f for f in files if args.match in f]
    results, t0 = [], time.time()
    for n in names:
        for r in SUITES[n](files, args):
            results.append(r)
            extra = f" {r.get('tests', '')}件" if r.get('tests') else ''
            note = f"（{r['note']}）" if r.get('note') else ''
            print(f"{MARK[r['status']]} [{r['suite']}] {r['name']}{extra}{note}", flush=True)
            if args.verbose and r.get('tail') and r['status'] not in ('pass', 'skip', 'manual'):
                print('    ' + r['tail'].strip().replace('\n', '\n    '))
    for f, why in MANUAL.items():
        if (not args.match or args.match in f) and not (f.endswith('test_replay.py') and 'replay' in names):
            results.append({'suite': 'manual', 'name': f, 'status': 'manual', 'note': why})
    count = {}
    for r in results:
        count[r['status']] = count.get(r['status'], 0) + 1
    bad = [r for r in results if r['status'] in ('fail', 'error', 'timeout')]
    print(f"\n通った {count.get('pass', 0)}・落ちた {len(bad)}・飛ばした {count.get('skip', 0)}・"
          f"手で回す {count.get('manual', 0)}（{time.time() - t0:.0f}秒）")
    for r in bad:
        print(f"  × {r['name']}")
    if args.json:
        # 公開リポジトリへ置くので、PCのユーザー名が入るパスを伏せる
        hide = [(str(REPO), '<repo>'), (wsl_path(REPO), '<repo>'), (str(Path.home()), '~'),
                ('/mnt/c' + Path.home().as_posix()[2:], '~')]
        for r in results:
            for k in ('tail', 'note'):
                for a, b in hide:
                    if r.get(k):
                        r[k] = r[k].replace(a, b)
        out = Path(args.json)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps({'python': sys.version.split()[0], 'suites': names, 'results': results},
                                  ensure_ascii=False, indent=1) + '\n', encoding='utf-8')
    return 1 if bad else 0


if __name__ == '__main__':
    raise SystemExit(main())
