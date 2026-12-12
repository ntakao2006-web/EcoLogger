"""EcoLoggerアプリ（video_collect.py）の、本体から集める・PCに置く・消す・まとめる部品（HTTPと画面は知らない）。2026-12-13にvideo_collect.pyから移した（RF-4）"""
import hashlib
import json
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / 'EcoCapture-Web'))
sys.path.insert(0, str(REPO / 'tools' / 'collect_logs'))
import video_store as vs  # noqa: E402
import collect_logs  # noqa: E402
from collect_logs import find_adb, load_manifest, save_manifest  # noqa: E402
import sd_card  # noqa: E402

DATA_DIR = '/home/arduino/ecocapture-v2-data'
API_PORT = 8080            # 本体のEcoCapture
JST = timezone(timedelta(hours=9))
MARGIN = 1 << 30           # PCの空きはこれだけ残す
LOG_BYTES_PER_MIN = 5e6    # 走行記録（EcoCaptureのログ）は記録中に約0.3GB/hずつ増える（2026-11-03の実測）
PAGE = Path(__file__).with_name('video_collect.html')
LINES_JS = Path(__file__).with_name('course_lines.js')
SETTINGS_JS = Path(__file__).with_name('settings.js')
REPORT_JS = Path(__file__).with_name('report.js')
ANALYSIS_VIEW_JS = Path(__file__).with_name('analysis_view.js')

# 本体で動かす一覧のスクリプト。D・LOGS・BOOTF は Link が先頭に付ける
LIST_SCRIPT = r'''
echo "BOOT|$(cat "$BOOTF" 2>/dev/null)"
echo "UP|$(cut -d' ' -f1 /proc/uptime)"
echo "NOW|$(date +%s)"
echo "FREE|$(df -B1 --output=avail "$D/.." 2>/dev/null | tail -1 | tr -d ' ')"
if cd "$LOGS" 2>/dev/null; then
  for f in LOG_* DEMO_*; do [ -f "$f" ] && [ ! -L "$f" ] && stat -c 'G|%n|%s|%.9Y' "$f"; done
  for f in .recording LOG_*.csv.ok DEMO_*.csv.ok; do [ -f "$f" ] && [ ! -L "$f" ] && { echo "U|$f"; head -c 4096 "$f" | sed 's/^/|/'; echo; }; done
fi
cd "$D" 2>/dev/null || exit 0
echo "DIR|"
for f in * .recording; do [ -f "$f" ] && [ ! -L "$f" ] && stat -c 'F|%n|%s|%.9Y' "$f"; done
for f in .recording *.session *.ts.ok; do [ -f "$f" ] && [ ! -L "$f" ] && { echo "T|$f"; head -c 4096 "$f" | sed 's/^/|/'; echo; }; done
for f in *.csv; do [ -f "$f" ] && echo "C|$f|$(sed -n 2p "$f")|$(tail -n 1 "$f")"; done
[ -f deleted.log ] && tail -n 300 deleted.log | sed 's/^/L|/'
exit 0
'''


# 本体とのつなぎ（USB → テザリングを自分で探す）は共通の部品へ移した（2026-11-13、SP-3-2）。ここからも同じ名前で使える
from unoq_link import AdbLink, Link, SshLink, find_link, free_port, q  # noqa: E402,F401


# ---------------------------------------------------------------- 本体の一覧
def parse_utc(text):
    try:
        return datetime.strptime(text[:19], '%Y-%m-%dT%H:%M:%S').replace(tzinfo=timezone.utc).timestamp() + float('0' + text[19:23])
    except (ValueError, TypeError):
        return None


class DeviceState:
    def __init__(self, text):
        self.boot = self.uptime = ''
        self.free = self.now = 0
        self.has_dir = False
        entries, texts, self.csv, self.deleted, self.sizes = {}, {}, {}, [], {}
        log_entries, log_texts = {}, {}
        current = None
        for line in text.splitlines():
            if current is not None and line.startswith('|'):
                current[0][current[1]] += line[1:] + '\n'
                continue
            current = None
            tag, _, rest = line.partition('|')
            if tag == 'BOOT':
                self.boot = rest.strip()
            elif tag == 'UP':
                self.uptime = float(rest or 0)
            elif tag == 'NOW':
                self.now = int(rest or 0)
            elif tag == 'FREE':
                self.free = int(rest) if rest.strip().isdigit() else 0
            elif tag == 'DIR':
                self.has_dir = True
            elif tag == 'F':
                name, size, mtime = rest.rsplit('|', 2)
                entries[name] = (int(size), int(round(float(mtime) * 1e9)))
                self.sizes[name] = int(size)
            elif tag in ('T', 'U'):
                current = (texts if tag == 'T' else log_texts, rest)
                current[0][rest] = ''
            elif tag == 'C':
                name, first, last = rest.split('|', 2)
                f, l = first.split(','), last.split(',')
                self.csv[name[:-4]] = (parse_utc(f[2]) if len(f) > 2 else None, f[3] if len(f) > 3 else '',
                                       parse_utc(l[2]) if len(l) > 2 else None)
            elif tag == 'G':
                name, size, mtime = rest.rsplit('|', 2)
                log_entries[name] = (int(size), int(round(float(mtime) * 1e9)))
            elif tag == 'L':
                self.deleted.extend(vs.parse_log(rest))
        self.store = vs.Store(entries, texts, self.boot, self.uptime or 0, log_entries, log_texts, self.now or None)
        self.chapters = {c.name: c for c in self.store.chapters}
        self.markers = {}
        for name, body in texts.items():
            if name.endswith('.ts.ok'):
                tok = body.split()
                if len(tok) >= 2:
                    self.markers[name[:-3]] = (tok[0], tok[1])

    def marker_sha(self, chapter):
        m = self.markers.get(chapter.name)
        return m[1] if m and m[0] == str(chapter.size) else None

    def minutes_left(self):
        return self.store.minutes_left(self.free, other_bytes_per_min=LOG_BYTES_PER_MIN)


def list_device(link):
    return DeviceState(link.run(LIST_SCRIPT, timeout=60))


# ---------------------------------------------------------------- PCの保存先
def sha256_file(path, cancel=None):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        while chunk := f.read(8 << 20):
            if cancel and cancel():
                raise InterruptedError
            h.update(chunk)
    return h.hexdigest()


class PcStore:
    """drive_logs/v2_video/。index.json：章の名前 → 大きさ・SHA-256・置いた場所・控え。drive_logs/collected.json にも書く
    （Collect-Logs.cmd がもう一度取らないように）"""
    def __init__(self, root):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        self.index_path = self.root / 'index.json'
        self.manifest_path = self.root.parent / 'collected.json'
        self.settings_path = self.root / 'settings.json'
        try:
            self.index = json.loads(self.index_path.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            self.index = {}
        try:
            self.settings = json.loads(self.settings_path.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            self.settings = {}

    def save(self):
        temp = self.index_path.with_suffix('.tmp')
        temp.write_text(json.dumps(self.index, ensure_ascii=False, indent=1), encoding='utf-8')
        temp.replace(self.index_path)

    def save_settings(self):
        self.settings_path.write_text(json.dumps(self.settings, ensure_ascii=False, indent=1), encoding='utf-8')

    def path(self, entry):
        return self.root / entry['path']

    def find(self, name, size, sha=None):
        """PCにある写し（名前と大きさ、または中身のSHA-256が同じもの。GNSSで名前が変わった章も見つける）"""
        e = self.index.get(name)
        if e and e['size'] == size and (sha is None or e['sha256'] == sha):
            return e
        if sha:
            return next((e for e in self.index.values() if e['sha256'] == sha and e['size'] == size), None)
        return None

    def present(self, entry):
        p = self.path(entry)
        return p.is_file() and p.stat().st_size == entry['size']

    def older_copy(self, name, size):
        """Collect-Logs.cmd が前に run フォルダへ取った写し（collected.json）"""
        rel = load_manifest(self.manifest_path).get(f'v2_video/{name}/{size}')
        if rel:
            p = self.root.parent / rel.replace('\\', '/')
            if p.is_file() and p.stat().st_size == size:
                return p
        return None

    def add(self, name, size, sha, path, session):
        self.index[name] = {'size': size, 'sha256': sha, 'path': path.relative_to(self.root).as_posix(), 'session': session,
                            'collected_utc': datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ'),
                            'backup': self.index.get(name, {}).get('backup', {})}
        self.save()
        manifest = load_manifest(self.manifest_path)
        manifest[f'v2_video/{name}/{size}'] = str(path.relative_to(self.root.parent))
        save_manifest(self.manifest_path, manifest)


# ---------------------------------------------------------------- 走行ごとの見え方
def fmt_jst(t, with_date=True):
    if t is None:
        return '?'
    return datetime.fromtimestamp(t, JST).strftime('%m/%d %H:%M' if with_date else '%H:%M')


def group_sessions(state):
    """走行ごとにまとめる。前の形（1本ずつ別の名前）の動画は、時刻が続いているものを1つにまとめて見せる"""
    by = {}
    for c in state.store.chapters:
        by.setdefault(c.session, []).append(c)
    groups = []
    for sid in sorted(by, key=lambda s: (state.csv.get(by[s][0].name[:-3], (None,))[0] or by[s][0].mtime, s)):
        chs = sorted(by[sid], key=lambda c: (c.number, c.name))
        legacy = chs[0].number == 0
        prev = groups[-1] if groups else None
        if legacy and prev and prev['legacy']:
            last = state.csv.get(prev['chapters'][-1].name[:-3], (None, '', None))[2]
            first = state.csv.get(chs[0].name[:-3], (None, '', None))[0]
            if last is not None and first is not None and 0 <= first - last <= 5:
                prev['chapters'] += chs
                prev['members'].append(sid)
                continue
        groups.append({'id': sid, 'members': [sid], 'legacy': legacy, 'chapters': chs})
    return groups


def log_start(name):
    m = re.match(r'^(?:LOG|DEMO)_(\d{8}T\d{6})Z_', name)
    return datetime.strptime(m.group(1), '%Y%m%dT%H%M%S').replace(tzinfo=timezone.utc).timestamp() if m else None


def logs_during(state, start, end):
    """その時間に記録していた走行記録の名前（保護するときに一緒に保護する）"""
    if start is None or end is None:
        return []
    return [g.name for g in state.store.logs if log_start(g.name) is not None and log_start(g.name) <= end and g.mtime >= start]


def describe(state, pc):
    """画面に出す一覧"""
    out = []
    deleted = {r['name'] for r in state.deleted}
    for g in group_sessions(state):
        chapters, total, counts = [], 0, {}
        for c in g['chapters']:
            sha = state.marker_sha(c)
            entry = pc.find(c.name, c.size, sha) if pc else None
            on_pc = bool(entry and pc.present(entry))
            st = c.state
            if st == 'collected' and not on_pc:
                st = 'collected_elsewhere'  # 印はあるがこのPCには無い（別のPCで回収した等）
            elif st in ('uncollected', 'current', 'kept') and on_pc:
                st = 'on_pc_unmarked'  # PCにはあるが本体に印が無い（吸い出すと確かめて印を付ける）
            counts[st] = counts.get(st, 0) + 1
            total += c.size
            t = state.csv.get(c.name[:-3], (None, '', None))
            chapters.append({**c.as_dict(), 'state': st, 'on_pc': on_pc, 'start': fmt_jst(t[0]), 'end': fmt_jst(t[2], False),
                             'seconds': (t[2] - t[0] + 1) if t[0] is not None and t[2] is not None else None})
        first = state.csv.get(g['chapters'][0].name[:-3], (None, '', None))
        last = state.csv.get(g['chapters'][-1].name[:-3], (None, '', None))
        missing = []
        if not g['legacy']:
            have = {c.number for c in g['chapters']}
            missing = [n for n in range(1, max(have) + 1) if n not in have]
        out.append({
            'id': g['id'], 'members': g['members'], 'legacy': g['legacy'],
            'title': f'{fmt_jst(first[0])}〜{fmt_jst(last[2], False)}', 'clock': first[1],
            'seconds': sum(ch['seconds'] or 0 for ch in chapters), 'bytes': total, 'counts': counts,
            'kept': any(c.kept for c in g['chapters']), 'current': any(c.current for c in g['chapters']),
            'logs': logs_during(state, first[0], last[2]),
            'chapters': chapters,
            'missing': [{'number': n, 'deleted': any(re.fullmatch(re.escape(g['id']) + rf'_0*{n}\.ts', d) for d in deleted)}
                        for n in missing],
            'pc_folder': str(pc.root / g['id']) if pc else '',
        })
    return out


# ---------------------------------------------------------------- 仕事（吸い出し・消す・保護・つなげる・控え）
class Job:
    def __init__(self, name, total=0):
        self.name, self.total, self.done = name, total, 0
        self.file, self.started, self.running, self.cancel = '', time.time(), True, False
        self.messages, self.problems = [], []
        self.step, self.result = '', None  # 「回収する」の今の段と、終わったときのまとめ
        self.unit, self.phase_at = 'bytes', self.started  # done・total の数え方（'bytes' か、'本' などの数）と、今の段の始まり

    def phase(self, unit='bytes', total=0):
        """段が替わった：数え方と総量を決め直し、進み・速さ・残りの時間を数え直す（前の段の数を持ち越さない。2026-12-04）"""
        self.unit, self.total, self.done, self.file, self.phase_at = unit, total, 0, '', time.time()

    def log(self, text):
        self.messages.append(f'{datetime.now():%H:%M:%S} {text}')
        del self.messages[:-200]

    def snapshot(self):
        el = time.time() - self.phase_at
        rate = self.done / el if el > 1 and self.done else 0
        return {'name': self.name, 'running': self.running, 'done': self.done, 'total': self.total, 'file': self.file,
                'unit': self.unit, 'rate': rate, 'eta': (self.total - self.done) / rate if rate else None, 'messages': self.messages[-40:],
                'problems': self.problems, 'step': self.step, 'result': self.result}


def pull(link, remote, dest, size, job, base_done):
    """remote を dest（.partで受けてから置き換える）へ。進み具合は受けているファイルの大きさで見る"""
    part = dest.with_name(dest.name + '.part')
    part.unlink(missing_ok=True)
    err = tempfile.TemporaryFile()
    proc = subprocess.Popen(link.pull_argv(remote, part), stdout=subprocess.DEVNULL, stderr=err)
    limit = time.time() + 300 + size / (link.speed / 4)
    try:
        while proc.poll() is None:
            time.sleep(0.3)
            job.done = base_done + (part.stat().st_size if part.exists() else 0)
            if job.cancel or time.time() > limit:
                proc.kill()
                proc.wait()
                raise InterruptedError if job.cancel else TimeoutError(f'{remote} の吸い出しが終わらない')
        if proc.returncode:
            err.seek(0)
            raise OSError(f'{remote} を吸い出せない: {err.read().decode("utf-8", "replace").strip()[:200]}')
        got = part.stat().st_size if part.exists() else -1
        if got != size:
            raise OSError(f'{remote} の大きさが合わない（本体 {size}、PC {got}）')
        return part
    except BaseException:
        if proc.poll() is None:
            proc.kill()
        part.unlink(missing_ok=True)
        raise
    finally:
        err.close()


def device_sha(link, name):
    out = link.run(f'cd "$D" && sha256sum -- {q(name)}', timeout=600)
    return out.split()[0] if out.split() else ''


def write_marker(link, name, size, sha):
    utc = datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')
    link.run(f'cd "$D" && [ "$(stat -c %s -- {q(name)})" = {size} ] && printf "%s %s %s\\n" {size} {sha} {utc} > {q(name + ".ok.tmp")}'
             f' && mv -- {q(name + ".ok.tmp")} {q(name + ".ok")}', timeout=30)


def write_playlist(folder, session):
    names = sorted(p.name for p in folder.glob('*.ts') if not p.name.endswith('_all.ts'))
    if names:
        (folder / f'{session}.m3u8').write_text('#EXTM3U\n' + ''.join(f'{n}\n' for n in names), encoding='utf-8')


def collect(link, state, pc, group_ids, job):
    """選んだ走行（Noneはすべて）の未回収の章を吸い出し、確かめて印を付ける。印があってもこのPCに無いものも取る"""
    todo = []
    for g in group_sessions(state):
        if group_ids is not None and g['id'] not in group_ids:
            continue
        for c in g['chapters']:
            if c.active:
                job.log(f'{c.name} は録画中なので取らない')
                continue
            entry = pc.find(c.name, c.size, state.marker_sha(c))
            if entry and pc.present(entry) and c.collected:
                continue
            todo.append((g['id'], c, entry if entry and pc.present(entry) else None))
    need = sum(c.size for _, c, e in todo if not e)
    job.total = need
    free = shutil.disk_usage(pc.root).free
    if need + MARGIN > free:
        raise OSError(f'PCの空きが足りない（要る {need / 1e9:.1f}GB＋余裕1GB、空き {free / 1e9:.1f}GB）')
    done = 0
    for gid, c, entry in todo:
        if job.cancel:
            raise InterruptedError
        job.file = c.name
        folder = pc.root / gid
        folder.mkdir(parents=True, exist_ok=True)
        dest = folder / c.name
        csv = c.name[:-3] + '.csv'
        old = None if entry else pc.older_copy(c.name, c.size)
        if entry or old:  # PCにはある：本体の中身と同じか確かめて印だけ付ける（GNSSで名前が変わった章・前に Collect-Logs.cmd で取ったもの）
            src = pc.path(entry) if entry else old
            job.log(f'{c.name}：PCにある写し（{src}）と本体を比べる')
            sha_pc = entry['sha256'] if entry else sha256_file(old, lambda: job.cancel)
            if device_sha(link, c.name) != sha_pc:
                raise OSError(f'{c.name}：本体とPCで中身が違う')
            if old:  # run フォルダの写しはそのまま残し、走行のフォルダへも写す
                shutil.copy2(old, dest)
                if old.with_suffix('.csv').is_file():
                    shutil.copy2(old.with_suffix('.csv'), folder / csv)
            else:
                dest = src
        else:
            job.log(f'{c.name}（{c.size / 1e6:.0f}MB）を吸い出す')
            part = pull(link, f'{link.video_dir}/{c.name}', dest, c.size, job, done)
            result = {}
            t = threading.Thread(target=lambda: result.setdefault('sha', device_sha(link, c.name)))
            t.start()
            try:
                sha_pc = sha256_file(part, lambda: job.cancel)
            finally:
                t.join()
            if result.get('sha') != sha_pc:
                part.unlink(missing_ok=True)
                raise OSError(f'{c.name}：本体とPCで中身が違う（もう一度吸い出す）')
            part.replace(dest)
            done += c.size
            if csv in state.sizes:
                try:
                    pull(link, f'{link.video_dir}/{csv}', folder / csv, state.sizes[csv], job, done).replace(folder / csv)
                except (OSError, TimeoutError) as exc:
                    job.problems.append(f'{csv}：{exc}')
        pc.add(c.name, c.size, sha_pc, dest, gid)
        write_marker(link, c.name, c.size, sha_pc)
        write_playlist(folder, gid)
        job.log(f'{c.name}：本体とPCで同じ（SHA-256 {sha_pc[:12]}…）。本体に回収済みの印を付けた')
    if pc.settings.get('backup'):
        backup(pc, job)
    return len(todo)


def delete_on_device(link, state, pc, group_ids, job):
    """回収済みの印があり、PCの写しをもう一度確かめて同じだった章だけを本体から消す（deleted.log に by=pc で書く）"""
    picks = []
    for g in group_sessions(state):
        if group_ids is not None and g['id'] not in group_ids:
            continue
        for c in g['chapters']:
            sha = state.marker_sha(c)
            entry = pc.find(c.name, c.size, sha) if sha else None
            if c.collected and entry and pc.present(entry):
                picks.append((g, c, entry))
    job.total = sum(c.size for _, c, _ in picks)
    ok, sessions = [], set()
    for g, c, entry in picks:
        if job.cancel:
            raise InterruptedError
        job.file = c.name
        if sha256_file(pc.path(entry), lambda: job.cancel) != entry['sha256']:
            job.problems.append(f'{c.name}：PCの写しが変わっている（消さない）')
            continue
        ok.append(c)
        sessions.add(c.session)
        job.done += c.size
    if not ok:
        return 0
    lines = ['cd "$D" || exit 1', 'B=$(cut -c1-8 "$BOOTF" 2>/dev/null)',
             'del() { [ "$(stat -c %s -- "$1" 2>/dev/null)" = "$2" ] && [ -f "$1.ok" ] || { echo "SKIP|$1"; return; }; '
             'rm -f -- "$1" "${1%.ts}.csv" "$1.ok" && printf "%s\\tpc\\t%s\\t%s\\tcollected\\t%s\\n" '
             '"$(date -u +%Y-%m-%dT%H:%M:%SZ)" "$1" "$2" "$B" >> deleted.log && echo "DEL|$1"; }']
    lines += [f'del {q(c.name)} {c.size}' for c in ok]
    for s in sorted(sessions):  # その走行の章が無くなったら .session・.keep も消す
        lines.append(f'n=0; for f in {q(s)}_*.ts {q(s)}.ts; do [ -e "$f" ] && n=1; done; '
                     f'[ $n = 1 ] || rm -f -- {q(s + ".session")} {q(s + ".keep")}')
    out = link.run('\n'.join(lines) + '\n', timeout=120)
    removed = [l[4:] for l in out.splitlines() if l.startswith('DEL|')]
    for l in out.splitlines():
        if l.startswith('SKIP|'):
            job.problems.append(f'{l[5:]}：本体で大きさか印が変わっていたので消さなかった')
    job.log(f'本体から {len(removed)} 本消した（{sum(c.size for c in ok if c.name in removed) / 1e9:.1f}GB）')
    return len(removed)


def set_keep(link, members, on, logs=()):
    """走行（とその時間の走行記録）を保護する・やめる"""
    cmds = ['cd "$D" || exit 1'] + [(f': > {q(s + ".keep")}' if on else f'rm -f -- {q(s + ".keep")}') for s in members]
    cmds += [(f': > "$LOGS"/{q(n + ".keep")}' if on else f'rm -f -- "$LOGS"/{q(n + ".keep")}') for n in logs]
    link.run('\n'.join(cmds) + '\n', timeout=30)


# MPEG-TSの映像の最初と最後のPTS（90kHz）。録画は188バイトのパケットだけを書く（overlay_rec.c の ts_frame）
def _pts_in(buf):
    found = []
    for i in range(0, len(buf) - 187, 188):
        p = buf[i:i + 188]
        if p[0] != 0x47 or not p[1] & 0x40:
            continue
        off = 4 + (1 + p[4] if p[3] & 0x20 else 0)
        if off + 14 > 188 or p[off:off + 3] != b'\x00\x00\x01' or p[off + 3] != 0xe0 or not p[off + 7] & 0x80:
            continue
        b = p[off + 9:off + 14]
        found.append((b[0] >> 1 & 7) << 30 | b[1] << 22 | (b[2] >> 1) << 15 | b[3] << 7 | b[4] >> 1)
    return found


def ts_pts_range(path):
    size = path.stat().st_size
    with open(path, 'rb') as f:
        head = _pts_in(f.read(1 << 18))
        f.seek(max(0, size - (2 << 20)) // 188 * 188)
        tail = _pts_in(f.read())
    return (head[0], tail[-1]) if head and tail else (None, None)


def join_session(pc, group_id, job):
    """走行の章を1つの .ts へ（画質はそのまま、つなぐだけ）。時刻の .csv も、つないだ動画の中の秒に直してつなぐ"""
    folder = pc.root / group_id
    parts = sorted(p for p in folder.glob('*.ts') if not p.name.endswith('_all.ts'))
    if not parts:
        raise OSError('PCにこの走行の章が無い（先に吸い出す）')
    total = sum(p.stat().st_size for p in parts)
    if total + MARGIN > shutil.disk_usage(folder).free:
        raise OSError('PCの空きが足りない')
    job.total = total
    out_ts, out_csv = folder / f'{group_id}_all.ts', folder / f'{group_id}_all.csv'
    tmp = out_ts.with_name(out_ts.name + '.part')
    rows, offset, base_pts, base_off, prev_end, jumps = [], 0.0, None, 0.0, None, 0
    with open(tmp, 'wb') as w:
        for k, p in enumerate(parts):
            first, last = ts_pts_range(p)
            if first is not None:
                if base_pts is None or prev_end is None or first <= prev_end:  # 録画をやり直した所（PTSが戻る）
                    if base_pts is not None:
                        jumps += 1
                    base_pts, base_off = first, offset
                offset = base_off + (first - base_pts) / 90000
                prev_end = last
            csv = p.with_suffix('.csv')
            if csv.is_file():
                for line in csv.read_text(encoding='utf-8').splitlines()[1:]:
                    f = line.split(',')
                    if len(f) >= 5:
                        rows.append(f'{p.stem},{f[0]},{offset + float(f[1]):.3f},{f[2]},{f[3]},{f[4]}')
            with open(p, 'rb') as r:
                while chunk := r.read(8 << 20):
                    if job.cancel:
                        raise InterruptedError
                    w.write(chunk)
                    job.done += len(chunk)
            if last is not None and first is not None:
                offset += (last - first) / 90000 + 1 / 30
    tmp.replace(out_ts)
    out_csv.write_text('chapter,frame,video_s,utc,clock,host_utc\n' + ''.join(r + '\n' for r in rows), encoding='utf-8')
    job.log(f'{out_ts.name}（{len(parts)}本、{total / 1e9:.1f}GB）にした' +
            (f'。録画をやり直した所が{jumps}か所あり、再生ソフトによってはそこで時間の表示が飛ぶ' if jumps else ''))
    return out_ts


def backup(pc, job):
    """控え（別のフォルダか ssh:<ホスト>:<フォルダ>）へまだ写していない章を写し、SHA-256で確かめる"""
    target = (pc.settings.get('backup') or '').strip()
    if not target:
        raise OSError('控えの写し先が決まっていない')
    todo = [(n, e) for n, e in sorted(pc.index.items()) if target not in e.get('backup', {}) and pc.present(e)]
    job.total, job.done = sum(e['size'] for _, e in todo), 0
    m = re.fullmatch(r'ssh:([^:]+):(.+)', target)
    if not m:
        try:
            free = shutil.disk_usage(Path(target).anchor or target).free
        except OSError:
            raise OSError(f'控えの写し先 {target} が見つからない（ディスクをつないだか）')
        if job.total + MARGIN > free:
            raise OSError(f'控えの写し先の空きが足りない（要る {job.total / 1e9:.1f}GB、空き {free / 1e9:.1f}GB）')
    for name, e in todo:
        if job.cancel:
            raise InterruptedError
        job.file = name
        src = pc.path(e)
        if m:
            host, base = m.groups()
            rdir = f'{base.rstrip("/")}/{e["session"]}'
            subprocess.run(['ssh', '-o', 'BatchMode=yes', host, f'mkdir -p {q(rdir)}'], check=True, capture_output=True, timeout=60)
            subprocess.run(['scp', '-q', '-o', 'BatchMode=yes', str(src), f'{host}:{rdir}/{name}.part'], check=True,
                           capture_output=True, timeout=300 + e['size'] / 2e6)
            out = subprocess.run(['ssh', '-o', 'BatchMode=yes', host, f'sha256sum {q(rdir + "/" + name + ".part")}'],
                                 check=True, capture_output=True, text=True, timeout=600).stdout.split()
            if not out or out[0] != e['sha256']:
                raise OSError(f'{name}：控えの中身が違う')
            subprocess.run(['ssh', '-o', 'BatchMode=yes', host, f'mv {q(rdir + "/" + name + ".part")} {q(rdir + "/" + name)}'],
                           check=True, capture_output=True, timeout=60)
            csv = src.with_suffix('.csv')
            if csv.is_file():
                subprocess.run(['scp', '-q', '-o', 'BatchMode=yes', str(csv), f'{host}:{rdir}/{csv.name}'], capture_output=True, timeout=120)
        else:
            dest = Path(target) / e['path']
            dest.parent.mkdir(parents=True, exist_ok=True)
            part = dest.with_name(dest.name + '.part')
            shutil.copyfile(src, part)
            if sha256_file(part, lambda: job.cancel) != e['sha256']:
                part.unlink(missing_ok=True)
                raise OSError(f'{name}：控えの中身が違う')
            part.replace(dest)
            csv = src.with_suffix('.csv')
            if csv.is_file():
                shutil.copyfile(csv, dest.with_suffix('.csv'))
            write_playlist(dest.parent, e['session'])
        e.setdefault('backup', {})[target] = datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')
        pc.save()
        job.done += e['size']
    job.log(f'控え（{target}）へ {len(todo)} 本写して確かめた')
    return len(todo)


USB_STEPS = 'ドックを外し、本体のUSB-CをPCへ直接つなぐ（つないだまま本体の電源を入れ直す）'


def evict_risk(state):
    """まだ回収していない動画・走行記録が、本体の入れ替わりで消えそうか。
    本体は空きが要るとき、回収済みを先に消し、それが尽きると回収していない古いものを消す（録画中・保護は消さない）。
    {'count', 'bytes', 'safe_minutes'}：あと何分録ると、回収していないものが消え始めるか。心配が無ければ None"""
    store = state.store
    at_risk = [i for i in store.items if not i.collected and not i.active and not i.kept]
    if not at_risk:
        return None
    room = state.free - vs.MIN_FREE_MB * 1048576 + store.deletable_bytes()
    risk_bytes = sum(i.size for i in at_risk)
    total = state.minutes_left()
    safe = total * max(0, room - risk_bytes) / room if room > 0 else 0
    return {'count': len(at_risk), 'bytes': risk_bytes, 'safe_minutes': round(safe)}


def summarize_result(result, link_kind, state, problems, usb_blocked=False):
    """「回収する」の結果を、取れたもの・取れなかったもの・次にすること、に分ける（`SPEC.md` 4章 C-2）。
    result に got（文の一覧）・missed（[{what, why}]）・next（文の一覧）・level（'ok' 取れた／'none' 取るものが無かった／'warn' 取れなかったものがある）を足す"""
    got = [f'{label} {result[key]} 本' for key, label in (('logs', '走行記録'), ('videos', '動画'), ('sd', 'SDカードの記録')) if result.get(key)]
    missed, nxt = [], []
    usb = USB_STEPS + ' → もう一度「回収する」'
    if link_kind is None:
        missed.append({'what': '本体の走行記録と動画', 'why': '本体がつながっていない'})
        nxt.append(usb)
    elif link_kind != 'USB':
        left = sum(1 for c in state.store.chapters if not c.collected and not c.active) if state else None
        if left is None or left:
            missed.append({'what': '本体の動画' + (f' {left} 本' if left else ''), 'why': 'テザリングでは遅すぎるので、動画はUSBのときだけ取る'})
            nxt.append(('この本体は、ドックをつないだまま起動したので、いまはUSBでつながりません。' if usb_blocked else '') + usb)
    if state:
        if state.store.active_file:
            missed.append({'what': 'いま録画している動画 1 本', 'why': '録画の途中のものは取らない'})
        if state.store.active_log:
            missed.append({'what': 'いま記録している走行記録 1 本', 'why': '記録の途中のものは取らない'})
        if state.store.active_file or state.store.active_log:
            nxt.append('録画・記録の途中の分は、本体の電源を入れ直すと取れるようになります（入れ直してから、もう一度「回収する」）')
    for text in problems:
        missed.append({'what': text.split('：', 1)[0], 'why': text.split('：', 1)[-1]})
    if problems:
        nxt.append('失敗したものは、つなぎ直してもう一度「回収する」（取れたものは取り直しません）')
    if not result.get('sd') and any('SDカードは挿さっていなかった' in n for n in result.get('notes', [])):
        nxt.append('SDカードの控えも取るなら：USBを抜いてロガーの電源を切り、SDカードを抜いてPCのカードリーダーへ → もう一度「回収する」')
    risk = evict_risk(state) if state else None
    if risk:
        nxt.append(f"本体に、まだ回収していないものが {risk['count']} 本残っています。このまま録り続けると、あと約{risk['safe_minutes']}分で古い順に消え始めます。走る前に回収してください")
    result.update(got=got, missed=missed, next=nxt, level='warn' if missed else 'ok' if got else 'none')
    return result


def collect_everything(link, pc, job, sd_drives=None, usb_blocked=False):
    """「回収する」ボタン：つながっているものから、まだPCに無いものをすべて取る。どれも消さない。
      - 本体の走行記録（eMMC）：Collect-Logs.cmd と同じ（EcoCaptureのAPIから。取ったら本体に回収済みの印）
      - 本体の動画：USBのときだけ（テザリングでは1本約9分かかる）。回収済みの印を付け、本体が空きの要るときに消す
      - PCに挿したSDカード（Ver.2のEL*.BIN、Ver.1のlogs）：写してSHA-256で確かめる。カードからは消さない
    本体の走行記録とSDは同じ run フォルダ（drive_logs/<日付>/runNN_<時刻>/）へ。1つ失敗しても残りは続ける"""
    root = pc.root.parent  # drive_logs
    run = collect_logs.Run(root)
    result = {'logs': 0, 'videos': 0, 'sd': 0, 'folder': '', 'video_folder': str(pc.root), 'notes': []}

    def step(name, fn):
        job.step = name
        job.phase()
        job.log(f'── {name}')
        try:
            fn()
        except InterruptedError:
            raise
        except Exception as exc:  # 次の段へ進む（画面の【要確認】に出す）
            job.problems.append(f'{name}：{exc}')
            job.log(f'{name}：失敗 {exc}')

    def logs():
        manifest_path = root / 'collected.json'
        manifest, before = load_manifest(manifest_path), run.count
        try:
            with link.api_url() as url:
                for name, why in collect_logs.collect_emmc(run, manifest, url, job.log):  # 1本ずつ。失敗しても次へ進む（TS-5-6）
                    job.problems.append(f'本体の走行記録 {name}：写せなかった（{why}）')
        finally:
            save_manifest(manifest_path, {**load_manifest(manifest_path), **manifest})
            result['logs'] = run.count - before

    def videos():
        result['videos'] = collect(link, list_device(link), pc, None, job)

    def card(drive):
        result['sd'] += sd_card.collect(drive, root, job, run=run)

    def old_cards(sources):
        manifest_path = root / 'collected.json'
        manifest, before = load_manifest(manifest_path), run.count
        try:
            for _, drive, files in sources:
                collect_logs.collect_sd(run, manifest, 'v1_sd', files, job.log)
        finally:
            save_manifest(manifest_path, {**load_manifest(manifest_path), **manifest})
            result['sd'] += run.count - before

    if link:
        step('本体の走行記録', logs)
        if link.kind == 'USB':
            step('本体の動画', videos)
        else:
            result['notes'].append('動画はUSBのときだけ取る（テザリングでは遅すぎる）。今回は取っていない')
    else:
        result['notes'].append('本体がつながっていないので、本体の走行記録と動画は取っていない')
    cards = [c for c in sd_card.find_cards(sd_drives) if c['files']]
    for c in cards:
        step(f'SDカード {c["drive"]}', lambda d=c['drive']: card(d))
    drives = sd_drives if sd_drives is not None else collect_logs.candidate_drives()
    v1 = [s for s in collect_logs.find_sources(drives) if s[0] == 'v1_sd']
    if v1:
        step('Ver.1のSDカード', lambda: old_cards(v1))
    if not cards and not v1:
        result['notes'].append('SDカードは挿さっていなかった')
    job.step = ''
    result['folder'] = str(run.path) if run.path.is_dir() else ''
    state = None
    if link:
        try:
            state = list_device(link)   # 取ったあとの本体（残ったもの・録画中のもの）
        except (OSError, subprocess.SubprocessError, ValueError):
            pass
    summarize_result(result, link.kind if link else None, state, list(job.problems), usb_blocked)
    job.result = result
    job.log(f'回収した：走行記録 {result["logs"]} 本・動画 {result["videos"]} 本・SDカード {result["sd"]} 本')
    keep_job_log(root, job)
    return result


COLLECT_HISTORY = 'collect_history.log'


def keep_job_log(root, job):
    """「回収する」の経過と【要確認】を drive_logs/collect_history.log に足す（画面の経過は閉じると消える。
    12/5の16:09の回収で何が失敗したかを後から読めなかった。TS-5-6）。drive_logs は git に入れない"""
    lines = [f'==== {datetime.fromtimestamp(job.started):%Y-%m-%d %H:%M:%S} {job.name}', *job.messages,
             *(f'【要確認】{p}' for p in job.problems), '']
    try:
        with open(Path(root) / COLLECT_HISTORY, 'a', encoding='utf-8') as f:
            f.write('\n'.join(lines) + '\n')
    except OSError:
        pass


def collect_phones(pc, job):
    """スマホ（Androidロガー、USBの「ファイル転送」）の EL_*.csv を取る（Collect-Logs.cmd と同じ）"""
    root = pc.root.parent
    run = collect_logs.Run(root)
    manifest_path = root / 'collected.json'
    manifest = load_manifest(manifest_path)
    try:
        with tempfile.TemporaryDirectory() as staging:
            phones = collect_logs.stage_phones(Path(staging), job.log)
            if not phones:
                job.log('スマホのログは見つからなかった（USBを「ファイル転送」にしてつなぐ）')
            for device, files in phones:
                collect_logs.collect_sd(run, manifest, 'phone', files, job.log)
    finally:
        save_manifest(manifest_path, {**load_manifest(manifest_path), **manifest})
    job.result = {'logs': 0, 'videos': 0, 'sd': 0, 'phone': run.count, 'folder': str(run.path) if run.count else '',
                  'video_folder': str(pc.root), 'notes': []}
    job.log(f'スマホから {run.count} 本回収した')
    return run.count
