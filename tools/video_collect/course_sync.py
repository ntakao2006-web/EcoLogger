"""保存してある線（コースの設定）を自宅のサーバー（ROCK 5B）の1か所に置き、PCの写しを自分で合わせる（SP-14-6、2026-12-03。SPEC.md 7-7・7-8）。

- 線の置き場は5Bの live_bridge.py（tools/home_telemetry/）の1か所。PCの tools/setups/courses/<id>.json はその写しで、
  EcoLoggerアプリが動いている間、2分ごとに合わせる。解析アプリで直した線（PCのファイルが変わる）は5Bへ上げ、
  スマホで直した線（5Bが変わる）はPCへ降ろす。両方で変わっていたら5Bのほうを取り、PCの分は控えに残す。
- 本体に入っている線（EcoLoggerが本体から読んだ・入れて読み直した線）も5Bへ知らせる。5Bの地図と周回表がそれを描く。
- 5Bへの書き込みは、合言葉から作った別の鍵（store_key）で署名する。5Bは本体へ命令できる合言葉そのものを持たない。
- 5Bのアドレスは %USERPROFILE%\\.ecologger\\remote_command.json の中継のURLから作る（pit_links.py と同じ。リポジトリに書かない）。
- 何をしたかは %USERPROFILE%\\.ecologger\\course_sync.json に残す（前に合わせたときの中身の印。どちらが変わったかを見分ける）。
"""
import hashlib
import hmac
import json
import shutil
import threading
import time
import urllib.request
from datetime import datetime
from pathlib import Path
from urllib.parse import quote

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
COURSES = REPO / 'tools' / 'setups' / 'courses'
STATE = Path.home() / '.ecologger' / 'course_sync.json'
BACKUPS = Path.home() / '.ecologger' / 'course_backups'
EVERY_S = 120          # コースの設定を合わせる間隔
LINE_CHECK_S = 10      # 本体の線が変わったかを見る間隔（ネットへは変わったときだけ）


def store_key(secret_hex):
    """5Bへの書き込みの鍵（live_bridge.store_key と同じ）"""
    return hmac.new(bytes.fromhex(secret_hex), b'ecologger-5b-store', hashlib.sha256).hexdigest()


def store_sig(key_hex, t, kind, text):
    return hmac.new(bytes.fromhex(key_hex), f'{t}|{kind}|{text}'.encode('utf-8'), hashlib.sha256).hexdigest()


def digest(data):
    """中身の印（書き方の違い・キーの順は見ない）"""
    return hashlib.sha256(json.dumps(data, sort_keys=True, ensure_ascii=False, separators=(',', ':')).encode()).hexdigest()[:16]


class Remote:
    """5Bの線の置き場。local は remote_command.json の中身（url・secret）"""

    def __init__(self, local, timeout=15):
        import pit_links
        if not local.get('secret'):
            raise ValueError('PCに合言葉がありません。本体をつないで「合言葉の準備」を1回してください')
        self.root, self.room = pit_links.base(local)
        self.key = store_key(local['secret'])
        self.timeout = timeout

    def get(self, path):
        with urllib.request.urlopen(self.root + '/live' + path, timeout=self.timeout) as r:
            return json.loads(r.read())

    def courses(self):
        return self.get('/courses')['courses']

    def line(self):
        return self.get('/line?room=' + quote(self.room))['line']

    def write(self, kind, body):
        sys_path = str(REPO / 'tools' / 'remote_command')
        import sys
        if sys_path not in sys.path:
            sys.path.insert(0, sys_path)
        import remote_command_pc
        t = int(time.time() * 1000)
        text = json.dumps(body, ensure_ascii=False, separators=(',', ':'))
        url = ('wss:' if self.root.startswith('https') else 'ws:') + self.root.split(':', 1)[1] + \
            '/live/ws?room=' + quote(self.room) + '&kind=store'
        ws = remote_command_pc.WebSocket(url, timeout=self.timeout)
        try:
            ws.send_json({'type': 'store', 'kind': kind, 't': t, 'body': text, 'by': 'pc',
                          'sig': store_sig(self.key, t, kind, text), 'ref': f'pc{t}'})
            while True:
                msg = json.loads(ws.receive())
                if isinstance(msg, dict) and 'store' in msg:
                    return msg['store']
        finally:
            ws.close()


def load_state(path=STATE):
    try:
        d = json.loads(Path(path).read_text(encoding='utf-8'))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def save_state(state, path=STATE):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix('.tmp')
    tmp.write_text(json.dumps(state, ensure_ascii=False, indent=1), encoding='utf-8')
    tmp.replace(path)


def local_courses(folder):
    """{id: (設定, ファイル)}。名前とidが合わないもの・読めないものは扱わない"""
    found = {}
    for p in sorted(Path(folder).glob('*.json')):
        try:
            d = json.loads(p.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            continue
        if isinstance(d, dict) and d.get('id') == p.stem and isinstance(d.get('line'), dict):
            found[p.stem] = (d, p)
    return found


def write_course(folder, setting):
    p = Path(folder) / f"{setting['id']}.json"
    tmp = p.with_suffix('.json.tmp')
    tmp.write_text(json.dumps(setting, ensure_ascii=False, indent=1) + '\n', encoding='utf-8')
    tmp.replace(p)
    return p


def sync(folder, remote, state, now_ms=None, backups=BACKUPS):
    """PCの写しと5Bを合わせる。{'up': [...], 'down': [...], 'conflict': [...], 'phone': [{id, updated}]}。state を書き換える"""
    now_ms = int(time.time() * 1000) if now_ms is None else now_ms
    local = local_courses(folder)
    there = {c['id']: c for c in remote.courses()}
    seen = state.setdefault('courses', {})
    out = {'up': [], 'down': [], 'conflict': [], 'phone': []}
    for cid in sorted(set(local) | set(there)):
        mine, theirs, base = local.get(cid), there.get(cid), seen.get(cid) or {}
        lh = digest(mine[0]) if mine else None
        rh = digest(theirs['setting']) if theirs else None
        if lh == rh:
            seen[cid] = {'hash': lh, 'updated': theirs['updated']}
        elif mine and (not theirs or rh == base.get('hash')):      # PCだけで変わった（解析アプリで直した）
            updated = max(now_ms, int(theirs['updated']) + 1 if theirs else 0)
            r = remote.write('course', {'setting': mine[0], 'updated': updated})
            if r.get('ok'):
                seen[cid] = {'hash': lh, 'updated': updated}
                out['up'].append(cid)
            elif r.get('error') != 'older':
                raise RuntimeError(f'5Bが受け取りませんでした（{cid}：{r.get("error")}）')
        else:                                                       # 5Bで変わった（スマホで直した）か、両方で変わった
            if mine and lh != base.get('hash'):                     # 両方：PCの分を控えてから5Bのほうを取る
                Path(backups).mkdir(parents=True, exist_ok=True)
                shutil.copy2(mine[1], Path(backups) / f'{cid}-{datetime.now():%Y%m%d-%H%M%S}.json')
                out['conflict'].append(cid)
            write_course(folder, theirs['setting'])
            seen[cid] = {'hash': rh, 'updated': theirs['updated']}
            out['down'].append(cid)
        if theirs and theirs.get('put') and theirs.get('by') == 'phone' and seen.get(cid, {}).get('hash') == rh:
            out['phone'].append({'id': cid, 'name': theirs['setting'].get('name') or cid, 'updated': theirs['updated']})
    return out


def body_line(app):
    """EcoLoggerが知っている本体の線（{line, at, via}）。分からなければ None"""
    now = getattr(app, 'now', None) or {}
    c = now.get('course')
    if not isinstance(c, dict) or not isinstance(c.get('line'), dict):
        return None
    via = 'LTE' if c.get('sent') else (now.get('via') or '')
    return {'line': {k: v for k, v in c['line'].items() if k != 'set_at'}, 'at': int((c.get('read_at') or time.time()) * 1000), 'via': via}


def push_line(remote, app, state):
    """本体の線が前に知らせたものと違えば5Bへ。知らせたら True"""
    known = body_line(app)
    if not known:
        return False
    h = digest(known['line'])
    if state.get('line') == h:
        return False
    import course_lines as cl
    r = remote.write('line', {**known, 'course': cl.match(known['line'])})
    if r.get('ok') or r.get('error') == 'older':
        state['line'] = h
        return bool(r.get('ok'))
    raise RuntimeError(f'5Bが本体の線を受け取りませんでした（{r.get("error")}）')


def clear_phone(remote, app, folder, phone):
    """スマホが「本体へ入れて」と頼んだ線（put）のうち、本体の線がもうそれと同じものは、頼みを下ろす（5Bへ put なしで書き直す）。
    残りを返す（EcoLoggerの「スマホで直した線があります → 本体へ入れる」に出す）"""
    known = body_line(app)
    if not phone or not known:
        return phone
    import course_lines as cl
    name, left = cl.match(known['line']), []
    for p in phone:
        if name and name == p['name']:
            try:
                setting = json.loads((Path(folder) / f"{p['id']}.json").read_text(encoding='utf-8'))
                if remote.write('course', {'setting': setting, 'updated': int(p['updated']) + 1}).get('ok'):
                    continue
            except (OSError, ValueError):
                pass
        left.append(p)
    return left


def run_once(app, folder=COURSES, state_path=STATE, remote=None, courses=True):
    """1回合わせる。app.course_sync に結果を置く"""
    import course_lines as cl
    st = load_state(state_path)
    view = dict(getattr(app, 'course_sync', None) or {})
    try:
        if remote is None:
            remote = Remote(cl_local())
        if courses:
            done = sync(folder, remote, st)
            if done['down']:
                cl._courses = (0, [])        # 画面のコースの一覧を読み直させる
                refresh_runs(app)
            view.update(ok=True, error='', at=time.time(), last=done, phone=done['phone'])
        pushed = push_line(remote, app, st)
        if view.get('phone'):
            view['phone'] = clear_phone(remote, app, folder, view['phone'])
        if pushed:
            view['line_at'] = time.time()
        if courses or pushed:
            view.update(ok=True, error='')
    except Exception as exc:  # noqa: BLE001 （5Bに届かない・合言葉が無い：次の回にまた試す）
        view.update(ok=False, error=str(exc), at=time.time())
    finally:
        save_state(st, state_path)
    app.course_sync = view
    return view


def refresh_runs(app):
    """線が降りてきたら、解析アプリの「ロガーの走行」の一覧（logger_runs.json）を書き直させる。書き出しの線が今の線と違う走行は
    「書き出していない」になり、解析アプリで開くときに今の線で書き出し直す（analysis_open.is_fresh。2026-12-04）"""
    if not hasattr(app, 'runs'):
        return
    try:
        app.runs_cache = (0.0, [])
        app.runs()
    except Exception:  # noqa: BLE001 （一覧が作れなくても合わせることは済んでいる）
        pass


def cl_local():
    import sys
    p = str(REPO / 'tools' / 'remote_command')
    if p not in sys.path:
        sys.path.insert(0, p)
    import remote_command_pc
    return remote_command_pc.load_local()


def start(app):
    """EcoLoggerアプリの裏で合わせ続ける（本物のアプリだけ。dev_app・試験からは動かさない）"""
    app.course_sync_wake = threading.Event()

    def loop():
        last = 0.0
        while True:
            full = time.time() - last >= EVERY_S or app.course_sync_wake.is_set()
            app.course_sync_wake.clear()
            if full:
                last = time.time()
                run_once(app)
            else:
                try:
                    st = load_state()
                    known = body_line(app)
                    if known and st.get('line') != digest(known['line']):
                        run_once(app, courses=False)
                except Exception:  # noqa: BLE001
                    pass
            app.course_sync_wake.wait(LINE_CHECK_S)
    threading.Thread(target=loop, name='course_sync', daemon=True).start()
