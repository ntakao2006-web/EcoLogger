"""PCのアプリ（EcoLogger）の「ピットの画面」の段：自宅のサーバー（ROCK 5B）の画面への入口（SP-14-2、2026-12-03）。

5Bの画面（ピットの表紙・地図・周回表・G-G・時計・Grafana）のアドレスは、どこにあるか見失いやすいので、ここから開く。
アドレスは、PCの %USERPROFILE%\\.ecologger\\remote_command.json にある中継のURL（「合言葉の準備」で本体から写したもの）から作る。
公開のリポジトリにはアドレスを書かない（v2_hardware_overview.html と同じ決まり）。画面にもホスト名だけを出し、全体は出さない。
開くのはPCのふだんのブラウザー（アプリの窓の中ではない。スマホと同じ画面をそのまま大きく見るため）。
"""
import sys
import webbrowser
from pathlib import Path
from urllib.parse import quote, urlparse

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / 'tools' / 'remote_command'))

NO_URL = ('5Bのアドレスが、まだPCにありません。本体をUSBかテザリングでつないで、「いまの様子」の'
          '「詳しい操作・合言葉」→「合言葉の準備」を1回してください（本体が使っている中継のアドレスを写します）')

# (名前, 題, 説明, 'live' か 'grafana', ページ)
PAGES = [
    ('home', 'ピットの表紙', 'スマホの操作アプリと同じページ。いまの要点・LTEの操作・ほかの画面への入口', 'live', 'home'),
    ('map', '地図', '車のいまの位置と通った跡。地図に描いた線・メモは、見ている全員に同じものが出ます', 'live', 'map'),
    ('laps', '周回表', '周ごとのタイム・区間・最高速・温度', 'live', 'laps'),
    ('gg', 'G-G', 'この周のGと前の周', 'live', 'gg'),
    ('clock', '時計', 'エコランの残り時間と周回', 'live', 'clock'),
    ('tsukude', 'Grafana：作手', '周回表・地図・G・油温水温・測位・遅れを1画面に（オートランド作手）', 'grafana', 'tsukude-live'),
    ('sugo', 'Grafana：SUGO', '同じく、スポーツランドSUGOの画面', 'grafana', 'sugo-live'),
    ('ecorun', 'Grafana：エコラン', 'エコランカーの画面', 'grafana', 'ecorun-live'),
]


def base(local):
    """(https://<ホスト>, ルーム)。作れなければ ValueError"""
    u = urlparse(local.get('url') or '')
    room = u.path.rstrip('/').rsplit('/', 1)[-1]
    if u.scheme not in ('ws', 'wss') or not u.hostname or not room:
        raise ValueError(NO_URL)
    return f"{'https' if u.scheme == 'wss' else 'http'}://{u.netloc}", room


def url_of(local, key):
    """ページ key のアドレス。知らない key は KeyError"""
    page = next((p for p in PAGES if p[0] == key), None)
    if page is None:
        raise KeyError(key)
    root, room = base(local)
    if page[3] == 'grafana':
        return f'{root}/grafana/d/{page[4]}'
    return f'{root}/live/{page[4]}?room={quote(room)}'


def view(local):
    """画面に出すもの：{'ok', 'host', 'room', 'pages': [{key, title, note}], 'error'}（アドレスの全体は入れない）"""
    pages = [{'key': k, 'title': t, 'note': n, 'kind': kind} for k, t, n, kind, _ in PAGES]
    try:
        root, room = base(local)
    except ValueError as exc:
        return {'ok': False, 'error': str(exc), 'pages': pages}
    return {'ok': True, 'host': urlparse(root).hostname, 'room': room, 'pages': pages}


def load_local():
    import remote_command_pc
    return remote_command_pc.load_local()


def open_page(key, local=None, opener=webbrowser.open):
    """ページ key をPCのブラウザーで開く。開けないときは ValueError（理由）"""
    opener(url_of(load_local() if local is None else local, key))
