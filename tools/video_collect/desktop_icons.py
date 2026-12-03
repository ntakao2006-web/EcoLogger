"""デスクトップに「EcoLogger」と「EcoLogger Analysis」のアイコンを置く（SP-14-1・14-3、2026-12-03）。

    python tools/video_collect/desktop_icons.py      （Make-Desktop-Icons.cmd から）

- EcoLogger：EcoLoggerアプリ（今のページ）を専用の窓で開く（ecologger_window.py を pythonw で。黒い窓は出さない）
- EcoLogger Analysis：解析アプリを走行なしで開く（場所は analysis_open.find_app と同じ順に探す）
同じ名前のアイコンがあれば置き直す。リポジトリを動かした・Pythonを入れ直した・解析アプリを置き直したときは、もう一度動かす。
操作メニューの「EcoLogger Ver.2」のアイコンは残す（やめるのは SP-14-2）。
"""
import os
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import analysis_open  # noqa: E402

ICONS = HERE / 'icons'

PS = r'''
$ErrorActionPreference = 'Stop'
$lnk = Join-Path ([Environment]::GetFolderPath('Desktop')) ($env:EL_NAME + '.lnk')
$s = (New-Object -ComObject WScript.Shell).CreateShortcut($lnk)
$s.TargetPath = $env:EL_TARGET
$s.Arguments = $env:EL_ARGS
$s.WorkingDirectory = $env:EL_CWD
$s.IconLocation = $env:EL_ICON + ',0'
$s.Description = $env:EL_DESC
$s.Save()
Write-Output $lnk
'''


def pythonw():
    """このPythonの pythonw.exe（黒い窓を出さない）"""
    p = Path(sys.executable)
    w = p.with_name('pythonw.exe')
    return w if w.is_file() else p


def _quote(a):
    return f'"{a}"' if (' ' in a or not a) else a


def shortcuts(app=None, python=None):
    """置くアイコンの一覧 [{name, target, args, cwd, icon, desc}] と、置けなかったものの説明の一覧"""
    out, skipped = [], []
    out.append({'name': 'EcoLogger', 'target': str(python or pythonw()), 'args': _quote(str(HERE / 'ecologger_window.py')),
                'cwd': str(HERE), 'icon': str(ICONS / 'ecologger.ico'),
                'desc': 'EcoLoggerアプリ：いまの様子・コースと線・回収・走行を見る・設定'})
    app = analysis_open.find_app() if app is None else app
    if app:          # () は「見つからなかった」（試験用）
        argv, cwd, _where = app
        out.append({'name': 'EcoLogger Analysis', 'target': argv[0], 'args': ' '.join(_quote(a) for a in argv[1:]),
                    'cwd': cwd, 'icon': str(ICONS / 'analysis.ico'), 'desc': 'EcoLogger Analysis：解析・コースと線とコース図を直す'})
    else:
        skipped.append('EcoLogger Analysis：' + analysis_open.NOT_FOUND)
    return out, skipped


def make(item):
    env = {**os.environ, 'EL_NAME': item['name'], 'EL_TARGET': item['target'], 'EL_ARGS': item['args'],
           'EL_CWD': item['cwd'], 'EL_ICON': item['icon'], 'EL_DESC': item['desc']}
    r = subprocess.run(['powershell', '-NoProfile', '-ExecutionPolicy', 'Bypass', '-Command', PS], env=env,
                       capture_output=True, text=True, encoding='utf-8', errors='replace')
    if r.returncode:
        raise RuntimeError((r.stderr or r.stdout).strip()[-300:])
    return r.stdout.strip()


def main():
    analysis_open.tell_courses_dir()          # 単独で開いた解析アプリも、このリポジトリのコースの設定を読む
    items, skipped = shortcuts()
    for it in items:
        print(f'置きました：{make(it)}')
    for s in skipped:
        print(f'置けませんでした：{s}')
    return 1 if skipped else 0


if __name__ == '__main__':
    sys.exit(main())
