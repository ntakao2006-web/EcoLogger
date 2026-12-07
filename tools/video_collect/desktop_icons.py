"""デスクトップに「EcoLogger」と「EcoLogger Analysis」のアイコンを置く（SP-14-1・14-3、2026-12-03）。

    python tools/video_collect/desktop_icons.py      （Make-Desktop-Icons.cmd から）

- EcoLogger：EcoLoggerアプリ（今のページ）を専用の窓で開く（ecologger_window.py を pythonw で。黒い窓は出さない）
- EcoLogger Analysis：解析アプリを走行なしで開く（場所は analysis_open.find_app と同じ順に探す）
同じ名前のアイコンがあれば置き直す。リポジトリを動かした・Pythonを入れ直した・解析アプリを置き直したときは、もう一度動かす。
置くたびに、操作メニューの古いアイコン「EcoLogger Ver.2」があれば ~/.ecologger/old_shortcuts へ移す（操作メニューは SP-14-2 でやめた。消さずに移すだけ）。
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
if ($env:EL_APPID) {
  # タスクバーで、動いている窓（SetCurrentProcessExplicitAppUserModelID）とこのアイコンを同じアプリとして扱わせる。
  # WScript.Shell では付けられないので、ショートカットのプロパティ（System.AppUserModel.ID）へ直に書く
  Add-Type -TypeDefinition @"
using System;
using System.Runtime.InteropServices;
public static class ElAppId {
  [StructLayout(LayoutKind.Sequential, Pack = 4)]
  public struct PROPERTYKEY { public Guid fmtid; public uint pid; }
  [StructLayout(LayoutKind.Sequential)]
  public struct PROPVARIANT { public ushort vt; public ushort r1, r2, r3; public IntPtr p; public IntPtr p2; }
  [ComImport, Guid("886D8EEB-8CF2-4446-8D02-CDBA1DBDCF99"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
  public interface IPropertyStore {
    void GetCount(out uint c);
    void GetAt(uint i, out PROPERTYKEY k);
    void GetValue(ref PROPERTYKEY k, out PROPVARIANT v);
    void SetValue(ref PROPERTYKEY k, ref PROPVARIANT v);
    void Commit();
  }
  [DllImport("shell32.dll", CharSet = CharSet.Unicode, PreserveSig = false)]
  static extern void SHGetPropertyStoreFromParsingName(string path, IntPtr pbc, int flags, ref Guid iid,
      [MarshalAs(UnmanagedType.Interface)] out IPropertyStore ps);
  public static void Set(string lnk, string id) {
    Guid iid = new Guid("886D8EEB-8CF2-4446-8D02-CDBA1DBDCF99");
    IPropertyStore ps;
    SHGetPropertyStoreFromParsingName(lnk, IntPtr.Zero, 2, ref iid, out ps);
    PROPERTYKEY k = new PROPERTYKEY(); k.fmtid = new Guid("9F4C2855-9F79-4B39-A8D0-E1D42DE1D5F3"); k.pid = 5;
    PROPVARIANT v = new PROPVARIANT(); v.vt = 31; v.p = Marshal.StringToCoTaskMemUni(id);
    try { ps.SetValue(ref k, ref v); ps.Commit(); }
    finally { Marshal.FreeCoTaskMem(v.p); Marshal.ReleaseComObject(ps); }
  }
}
"@
  # 置いた直後はエクスプローラーが絵を読みに開いていて書けないことがある（0x80070020）ので、少し待ってやり直す
  for ($i = 0; ; $i++) {
    try { [ElAppId]::Set($lnk, $env:EL_APPID); break }
    catch { if ($i -ge 20) { throw }; Start-Sleep -Milliseconds 250 }
  }
}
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
                'cwd': str(HERE), 'icon': str(ICONS / 'ecologger.ico'), 'app_id': 'EcoLogger.App',   # ecologger_window.APP_ID
                'desc': 'EcoLoggerアプリ：いまの様子・回収・ピットの画面・設定'})
    app = analysis_open.find_app() if app is None else app
    if app:          # () は「見つからなかった」（試験用）
        argv, cwd, _where = app
        out.append({'name': 'EcoLogger Analysis', 'target': argv[0], 'args': ' '.join(_quote(a) for a in argv[1:]),
                    'cwd': cwd, 'icon': str(ICONS / 'analysis.ico'),
                    'app_id': 'EcoLogger.Analysis', 'desc': 'EcoLogger Analysis：解析・コースと線とコース図を直す'})
    else:
        skipped.append('EcoLogger Analysis：' + analysis_open.NOT_FOUND)
    return out, skipped


def make(item):
    env = {**os.environ, 'EL_NAME': item['name'], 'EL_TARGET': item['target'], 'EL_ARGS': item['args'],
           'EL_CWD': item['cwd'], 'EL_ICON': item['icon'], 'EL_DESC': item['desc'],
           'EL_APPID': item.get('app_id', '')}
    r = subprocess.run(['powershell', '-NoProfile', '-ExecutionPolicy', 'Bypass', '-Command', PS], env=env,
                       capture_output=True, text=True, encoding='utf-8', errors='replace')
    if r.returncode:
        raise RuntimeError((r.stderr or r.stdout).strip()[-300:])
    return r.stdout.strip()


OLD_NAME = 'EcoLogger Ver.2.lnk'                     # 操作メニュー（SP-14-2 でやめた）
OLD_KEEP = Path.home() / '.ecologger' / 'old_shortcuts'


def desktop():
    """デスクトップのフォルダー（OneDriveへ移してあっても、アイコンを置く PS と同じ所）"""
    try:
        import ctypes
        buf = ctypes.create_unicode_buffer(260)
        if ctypes.windll.shell32.SHGetFolderPathW(None, 0x10, None, 0, buf) == 0 and buf.value:   # CSIDL_DESKTOPDIRECTORY
            return Path(buf.value)
    except (AttributeError, OSError):
        pass
    return Path.home() / 'Desktop'


def put_away_old(where=None, keep=OLD_KEEP):
    """操作メニューの古いアイコンを keep へ移す（消さない）。移したら移した先、無ければ None"""
    old = (where or desktop()) / OLD_NAME
    if not old.is_file():
        return None
    keep.mkdir(parents=True, exist_ok=True)
    dest = keep / OLD_NAME
    if dest.exists():
        dest.unlink()
    old.replace(dest)
    return dest


def main():
    analysis_open.tell_courses_dir()          # 単独で開いた解析アプリも、このリポジトリのコースの設定を読む
    items, skipped = shortcuts()
    for it in items:
        print(f'置きました：{make(it)}')
    moved = put_away_old()
    if moved:
        print(f'操作メニューのアイコン「EcoLogger Ver.2」をデスクトップから外しました（{moved} に置いてあります）')
    for s in skipped:
        print(f'置けませんでした：{s}')
    return 1 if skipped else 0


if __name__ == '__main__':
    sys.exit(main())
