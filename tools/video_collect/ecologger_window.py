"""EcoLoggerアプリ（PC）を、ブラウザのタブでなく専用の窓で開く（SP-14-1、2026-12-03）。

デスクトップのアイコン「EcoLogger」から pythonw で動かす（黒い窓は出さない）。中身は今のページ（video_collect.py）と同じ。
    - もうEcoLoggerアプリが動いていれば（「走行ログ・動画を回収する」などで開いた分も）、その画面を窓で開くだけ。
      窓を閉じても、動いているほうは止めない。
    - 動いていなければ、この中で画面の裏を動かして窓で開き、窓を閉じたら止める。回収などの途中なら、閉じる前に確かめる。
    - この窓がもう開いていれば、2つ目は作らず、開いている窓を前に出して終わる（同じ作業場所を2つの窓で使えないため。
      ~/.ecologger/window.json に開いている窓のプロセスの番号を置く）。
    - 窓を作れない（pywebview か WebView2 ランタイムが無い）ときは、今までどおり黒い窓つきでブラウザに開く。
窓には、解析アプリと同じ pywebview（BSDライセンス）と Microsoft Edge WebView2 ランタイムを使う。
"""
import ctypes
import json
import os
import subprocess
import sys
import threading
from ctypes import wintypes
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import video_collect as vc  # noqa: E402

TITLE = 'EcoLogger'
PORT = 8791
STORAGE = Path.home() / '.ecologger' / 'webview'     # 窓（WebView2）の作業場所。%LOCALAPPDATA% は使わない（CLAUDE.md）
LOCK = Path.home() / '.ecologger' / 'window.json'    # 開いている窓のプロセスの番号
LAUNCHER = Path.home() / '.ecologger' / 'ecologger_app.json'   # 起こし方（解析アプリが使う。SP-14-4）
ICON = HERE / 'icons' / 'ecologger.ico'              # 窓の左上とタスクバーの絵（デスクトップのアイコンと同じ）
APP_ID = 'EcoLogger.App'                             # タスクバーで pythonw とまとめられないための名前。デスクトップのアイコンにも同じものを付ける（desktop_icons.py）
WEBVIEW2_KEYS = ('{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}', '{2CD8A007-E189-409D-A2C8-9AF4EF3C72AA}',
                 '{0D50BFEC-CD6A-4F9A-964C-C7416E3ACB10}', '{65C35B14-6C1D-4122-AC46-7148CC9D6497}')


def has_webview2():
    """WebView2 ランタイムが入っているか（解析アプリと同じレジストリの所を見る）"""
    try:
        import winreg
    except ImportError:
        return False
    for root, prefix in ((winreg.HKEY_CURRENT_USER, r'SOFTWARE\Microsoft\EdgeUpdate\Clients'),
                         (winreg.HKEY_LOCAL_MACHINE, r'SOFTWARE\WOW6432Node\Microsoft\EdgeUpdate\Clients'),
                         (winreg.HKEY_LOCAL_MACHINE, r'SOFTWARE\Microsoft\EdgeUpdate\Clients')):
        for key in WEBVIEW2_KEYS:
            try:
                with winreg.OpenKey(root, rf'{prefix}\{key}') as k:
                    pv, _ = winreg.QueryValueEx(k, 'pv')
                if pv and str(pv) != '0.0.0.0':
                    return True
            except OSError:
                continue
    return False


def window_of(pid):
    """プロセス pid が持つ、名前が TITLE の窓（無ければ None）"""
    if not pid or os.name != 'nt':
        return None
    user32 = ctypes.windll.user32
    found = []
    proc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    def each(hwnd, _):
        owner = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(owner))
        if owner.value == pid and user32.IsWindowVisible(hwnd):
            buf = ctypes.create_unicode_buffer(256)
            user32.GetWindowTextW(hwnd, buf, 256)
            if buf.value == TITLE:
                found.append(hwnd)
                return False
        return True

    user32.EnumWindows(proc(each), 0)
    return found[0] if found else None


def raise_open_window():
    """この窓がもう開いていれば前に出して True"""
    try:
        pid = int(json.loads(LOCK.read_text(encoding='utf-8'))['pid'])
    except (OSError, ValueError, KeyError, TypeError):
        return False
    hwnd = window_of(pid)
    if not hwnd:
        return False
    user32 = ctypes.windll.user32
    user32.ShowWindow(hwnd, 9)          # SW_RESTORE（しまってあれば戻す）
    user32.SetForegroundWindow(hwnd)
    return True


def open_old_way(tab):
    """今までどおり、黒い窓つきでブラウザに開く（窓を作れないとき）"""
    py = Path(sys.executable)
    if py.name.lower() == 'pythonw.exe':
        py = py.with_name('python.exe')
    flags = getattr(subprocess, 'CREATE_NEW_CONSOLE', 0)
    subprocess.Popen([str(py), str(HERE / 'video_collect.py'), '--tab', tab], cwd=str(HERE), creationflags=flags,
                     env={**os.environ, 'PYTHONIOENCODING': 'utf-8'})


def remember_launcher(where=LAUNCHER):
    """解析アプリがEcoLoggerを起こすときの起こし方を書いておく（SP-14-4。解析アプリの logger.py が読む）"""
    py = Path(sys.executable)
    if py.name.lower() == 'python.exe' and py.with_name('pythonw.exe').is_file():
        py = py.with_name('pythonw.exe')
    try:
        where.parent.mkdir(parents=True, exist_ok=True)
        where.write_text(json.dumps({'argv': [str(py), str(HERE / 'ecologger_window.py')], 'cwd': str(HERE)}, ensure_ascii=False),
                         encoding='utf-8')
    except OSError:
        pass


def set_app_id(app_id=APP_ID):
    """このプロセスをタスクバーで「EcoLogger」として扱わせる（2026-12-07）。
    付けないと pythonw.exe の1つとまとめられ、タスクバーに Python の絵が出る。窓を作る前に呼ぶ"""
    if os.name != 'nt':
        return False
    try:
        return ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(app_id) == 0
    except (AttributeError, OSError):
        return False


def hide_child_consoles(has_console=None):
    """黒い窓を持たずに動いているとき（デスクトップのアイコン＝pythonw）、裏で呼ぶ ssh・adb などに窓を出させない。
    放っておくと、本体を探す・読むたびに（数秒ごとに）黒い窓が開いては閉じる（2026-12-04）。
    やめた操作メニューの archive/ecologger_menu/ecologger_menu.py と同じやり方。窓を出すと決めて呼ぶもの（CREATE_NEW_CONSOLE）はそのまま"""
    if os.name != 'nt' or getattr(subprocess.Popen, 'no_window', False):
        return
    if has_console is None:
        has_console = bool(ctypes.windll.kernel32.GetConsoleWindow())
    if has_console:      # 黒い窓から動かしたときは、呼んだものもその窓を借りるので出ない
        return
    base = subprocess.Popen

    class NoWindowPopen(base):
        no_window = True

        def __init__(self, *args, **kwargs):
            if not kwargs.get('creationflags'):
                kwargs['creationflags'] = subprocess.CREATE_NO_WINDOW
            super().__init__(*args, **kwargs)

    subprocess.Popen = NoWindowPopen


def main(argv=None):
    hide_child_consoles()
    remember_launcher()
    tab = (argv or sys.argv[1:] or ['now'])[0].lstrip('-') or 'now'
    tab = {'lines': 'now', 'runs': 'collect'}.get(tab, tab)   # 2026-12-03 に畳んだ段（SP-14-2）
    if tab not in ('now', 'collect', 'pit', 'settings'):
        tab = 'now'
    try:
        import webview
    except ImportError:
        webview = None
    if webview is None or not has_webview2():
        open_old_way(tab)
        return 0
    if raise_open_window():
        return 0
    set_app_id()

    url = vc.running_app(PORT)
    app = server = None
    if not url:
        app = vc.build_app()
        server = vc.make_server(app, PORT)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        url = f'http://127.0.0.1:{server.server_port}/'
    win = webview.create_window(TITLE, url + f'#{tab}', width=1280, height=900, min_size=(800, 600))

    def closing():
        """回収などの途中なら、閉じる前に確かめる（閉じると止まる）"""
        why = vc.busy_text(app) if app else ''
        if not why:
            return True
        return win.create_confirmation_dialog(TITLE, f'{why}。閉じると止まります。閉じますか？')

    win.events.closing += closing
    STORAGE.mkdir(parents=True, exist_ok=True)
    try:
        LOCK.write_text(json.dumps({'pid': os.getpid()}), encoding='utf-8')
    except OSError:
        pass
    try:
        webview.start(gui='edgechromium', private_mode=False, storage_path=str(STORAGE),   # 窓を閉じるまで戻らない
                      icon=str(ICON) if ICON.is_file() else None)   # 渡さないと pythonw.exe の絵（pywebview の winforms が使う）
    finally:
        try:
            if json.loads(LOCK.read_text(encoding='utf-8')).get('pid') == os.getpid():
                LOCK.unlink()
        except (OSError, ValueError):
            pass
        if server:
            server.shutdown()
    return 0


if __name__ == '__main__':
    sys.exit(main())
