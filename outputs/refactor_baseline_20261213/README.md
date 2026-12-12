# リファクタリングの前の試験の基準（2026-12-13）

`python tools/dev/run_tests.py --all --json outputs/refactor_baseline_20261213/result.json` の結果（RF-0-2）。
リファクタリングの各手は、この表より悪くならないことを確かめてから入れる。
`result.json` の中のPCのパスは `<repo>`・`~` に伏せてある。

- 測った版：FW-1・FW-2-1のあと（`a54b4a6`のころ）。Androidの組は道具の直し（`gradlew.bat`をフルパスで呼ぶ）のあとに回し直して差し替えた
- 結果：通った 70・落ちた 2・飛ばした 3・手で回す 3（約8分）
- ファームの大きさ（`--only fwsize`）はこのあと足した組。FW-3-4のあとで静的集計 61,932 B

## 落ちた・飛ばしたもの（どれもリファクタリングの前からで、コードの誤りではないと見ている）

| 試験 | 結果 | 理由 |
|---|---|---|
| `EcoCapture-Web/test_hardware.py` | 落ちた（30件のうち1件） | WSLの環境に`pkg_resources`（setuptools）が無く、同梱の`pyfatfs`が読み込めない。本体の像の中では通る |
| `tools/sugo_setup/test_install_sectors.py` | 落ちた（4件のうち1件） | 試験の中で本体の`test_dash_model`の写しを`python3`で回す段がWindowsで3件エラー（推測：Windowsの`python3`の違い）。`sugo_setup`はもう使わない道具（案-PC-21） |
| `EcoCapture-Web/test_voice_agent.py` | 飛ばした | WSLの環境に`numpy`が無い |
| `RaceCapture-UNOQ/test_prefetch_kanto.py` | 飛ばした | WSLの環境に`gi`（GTK）が無い |
| `tools/home_telemetry/test_live_bridge.py` | 飛ばした | WSLの環境に`websockets`が無い（案-PC-8で計算の部分を分ければ回る） |
| 手で回す3本 | — | 引数か本体が要るもの（`run_tests.py`の`MANUAL`） |

## 夜の作業のあと（2026-12-13 2時ごろ、`after_night.json`）

`python tools/dev/run_tests.py --all`：通った72・落ちた2・飛ばした3・手で回す3。落ちた2本と飛ばした3本は上の基準と同じもの（環境の都合）。基準から増えたのは改行の組（`eol`）・ファームの大きさ（`fwsize`、静的集計43,784 B）・`tools/home_telemetry/test_store_key.cjs`で、`tools/ecologger_menu/test_ecologger_menu.py`は`archive/`へ移したので数に入らない。この回のあとに足した`EcoCapture-Web/test_build_public.py`と、直した`tools/setups`・`tools/video_collect`・`tools/collect_logs`・`tools/remote_command`の試験も別に回して全部通った。
