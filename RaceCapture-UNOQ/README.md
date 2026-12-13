# Ver.2本体（UNO Q）のLinux側：画面と見守り

HDMIの車載画面（EcoCapture DASH）と、その土台・見守り役です。値を読む・記録する・送るのは`../EcoCapture-Web/`。
本体の置き場は`/opt/logger-v2-racecapture/`、入れる前の写しは本体の`/home/arduino/RaceCapture-UNOQ/`（フォルダーの名前は古いまま。SP-9-7）。

**公式のRaceCaptureアプリと、値をその形（RCP）に変える部品は2026-12-13に本体から外しました**（`task_spec_rebuild_breakdown.md` SP-7-3）。
ファイルと、その頃の説明は`../archive/racecapture_app/`にあります。

## 画面の土台（2026-12-13に名前を変えた）

| ファイル | 役割 |
|---|---|
| `ecologger-display.service`・`xorg.conf` | HDMIの画面（Xorg `:2`、GPU描画）。DASHと起動画像はこの上に出る。前の名前は`racecapture-display` |
| `display_watch.sh`・`ecologger-display-watch.service` | モニターやドックが戻ったら、HDMIの出し方を設定し直す（SP-7-4。ドックのケーブルを1〜2秒抜き挿ししても、手を出さずにDASHが戻る）。前は`display_transport.sh`・`racecapture-vnc`で、HDMIが無い間は公式アプリの画面をUSBでPCのブラウザへ出す役もしていた |
| `hdmi_display.py` | HDMIの出し方を決める。1920×1080・60Hzを最優先し（2026-10-21交換後の基板では、ドック経由だと1280×720で映らず、1080p60で映った）、無ければ1280×800・1280×720などで、4K等の重い出し方は選ばない。HD7Hは出力を一度切ってから出し直さないと映らない |
| `install-display.sh` | rootで実行。上の一式を入れる。`--migrate`は公式アプリが残っている本体から、そのユニットと`/opt/racecapture`を`~/racecapture_app_removed_<日付>/`へ移す（消さない） |

入れる順番は`install-display.sh` → `install-dash.sh` → `install-splash.sh`。

## 見守り

突然の電源断やハードリセットに備え、`logger-v2-incident-monitor` が30秒ごとに温度、メモリ、ストレージ、記録状態、主要サービス状態を `/var/lib/logger-v2-incident/current.json` へ原子的に保存します。正常停止時は終了マーカーを保存し、次回起動でマーカーが無ければ前回ブート末尾のjournalと利用可能なpstoreを `incidents/` に退避します。保存件数は直近10件に制限しています。走行ログやSDカードは変更しません。

`arduino-router-serial` は `/dev/ttyGS0` が無い間、エラー終了せず静かに待機します。USB gadgetが後から現れれば自動的にsocatへ切り替わるため、従来の約3秒周期の再起動ループとjournal汚染を避けつつ、シリアルMonitor機能は維持します。

## EcoCapture DASH（車載画面、2026-11-04）

SUGO 120分耐久向けに、HDMIにはRaceCaptureアプリの代わりに見るだけの専用画面を出します（`task_sugo_20261108_breakdown.md` SG-2-6）。
出すのは今の周・ベスト比・前周と前周比（ピットを通った周は「PIT」）・ベスト・周・経過・時刻と、記録／GNSS／油温センサーの表示です。油温・水温は警告のときだけ出します：油温120℃（水温110℃）を超えたら中段が赤い帯になって温度を大きく出し、警報を1回鳴らします。
ふつうのピットは「今の周」の下の青い札（止まっている間は「PIT IN」、動き出すと「PIT OUT」）です。

| ファイル | 役割 |
|---|---|
| `ecocapture_dash.py` | 画面（Python＋GTK、Xorg `:2`）。`--demo`で作り物の走行、`--state warn`等で決まった画面（送信の印は`--state sendwait`・`sendoff`）、`--sound warn`で音だけ |
| `Oswald-wght.ttf`・`OFL-Oswald.txt` | 数字の書体（Oswald、SIL OFL 1.1）とそのライセンス。`ecocapture_dash.py`の隣に置くと、DASHが自分で読み込む（本体のシステムには入れない。無ければDejaVu Sansで出る） |
| `dash_model.py` | 表示する中身の計算（GTKなし）。試験は`python -m unittest test_dash_model` |
| `ecocapture-dash.service` | 自動起動（`ecologger-display`の上） |
| `install-dash.sh` | rootで実行。DASHを入れて、今と次の電源ONからDASHにする |
| `dash_switch.sh` | `dash`（`--boot`で電源ON時も）と`status`。PCのEcoLoggerアプリが使う。`ecocapture-dash.sudoers`で`arduino`から使える（公式アプリへ切り替える`racecapture`は2026-12-13に外した） |
| `boot_splash.py`・`ecocapture-splash.service` | 起動画像（2026-12-03）。表示の土台が立ち上がってからDASHが出るまで、黒地に「EcoLogger V2」を出し、下の管理画面を止めておく。隣に`boot_logo.png`を置くと文字の代わりにその画像。DASHが電源ONの画面のときだけ動く。`--snapshot out.png`で絵を書き出せる |
| `install-splash.sh` | rootで実行。起動画像を入れ、起動の設定に`quiet`を足してLinuxの文字を消し、tty1のログイン待ちを止める（次の電源ONから）。`--undo`で全部戻す |
| `audio_card_check.py`・`ecocapture-audio-check.service`・`install-audio-check.sh` | 起動のたびにモニターへの音の出口（`ArduinoImolaHPH`）があるかを見て、無ければ音声DSP（`adsp`）を動かし直す（2026-12-11、SP-12-3。12/10の2回の起動で出口が作られず、警告音が鳴らなかった）。起動から90秒は自然にできるのを待ち、そのあと最大2回動かし直す。結果は`/run/ecocapture-audio.json`と記録。`--check`は読むだけ。`install-audio-check.sh`はrootで実行。試験は`python -m unittest test_audio_card_check` |

警告の温度・音の出し方は`~/.config/ecocapture-dash.json`で変えられます（`dash_model.py`の`DEFAULTS`。送信の印が「未送信」になるまでの秒数は`send_stale_s`、既定5。例：`{"oil_warn": 120, "water_warn": 110, "sound": {"device": "default", "volume": 0.8}}`）。
ベスト比は、ベストの周の軌跡を`~/.cache/ecocapture-dash/lapref.json`に残し、DASHを起動し直しても続きから使います。

**2026-11-19に見た目を作り直しました（`task_spec_rebuild_breakdown.md` SP-12。本体へはまだ入れていません）。** 枠と見出しの札をやめ、色は回転数バー・ベスト比・警告だけです。上から、回転数バー（40目盛り）と右端に回転数・速度、中央にベスト比（ピットの周はここに青で「PIT IN／PIT OUT」）、前周・今の周・ベスト（警告のときはこの段が赤い帯）、周・経過・時刻、いちばん下にロガーの灯（記録・録画・送信・GNSS・油温油圧）。ギアは出しません。見本は`docs/design/dash_mock_simple_20261119.html`、画面は`ecocapture_dash.py`の`paint()`が1枚の描画面に描きます（`python3-gi-cairo`が要ります）。

PCでは、WSLで`python3 ecocapture_dash.py --state warn --size 1280x800 --snapshot out.png`のように絵をPNGへ書き出して見た目を確かめられます（窓もXも要りません。`--flash-dark`で点滅の暗い側）。窓で見るなら`GDK_BACKEND=x11 python3 ecocapture_dash.py --state warn --size 1920x1080`。

本体での確かめ方と入れ方は`tools/sugo_setup/dash_check.py`（PCから`ssh unoq`で動かす）：

| コマンド | すること |
|---|---|
| `python dash_check.py` | 入れずに確かめる。本体の`/tmp`で試験・全部の状態の描画・本物の走行データでの1枚・30秒の負荷・HDMIへの音の出口を無音で開ける。画像は`outputs/dash_check_<日時>/` |
| `python dash_check.py --sound warn --volume 0.3` | モニターをつないで、HDMIから警告音（2音の警報、約2秒）を1回鳴らす。3秒数えてから鳴る |
| `python dash_check.py --install` | 本体へ入れて、今と次の電源ONからDASHにする（rootはEcoCaptureのDockerイメージからnsenter） |

音は、本体のサウンドの4番目の出口（`plughw:CARD=ArduinoImolaHPH,DEV=3`、内部の経路`SEC_MI2S_RX Audio Mixer MultiMedia4`）から、映像変換チップANX7625のI2Sを通ってHDMIへ出す作りです（デバイスツリーの`sound/hdmi-i2s-dai-link`、2026-11-04に確認）。DASHは起動時にこの経路をつなぎ直します。PipeWireはこのサウンドを使っていません。
