# SP-7-3 公式のRaceCaptureアプリを本体から外した記録（2026-12-13）

停車中、テザリングのssh。rootはEcoCaptureの像（`ecocapture-web:0.2.0`）からnsenter。

## 控え

- 本体 `~/sp7-3_backup_20261213/`、PC `Documents\UNOQ_fw_backup\2026-12-13-sp7-3\`（SHA-256照合済み）
  - `etc-units.tar`：入れ替える前のユニット10本（公式アプリの7本、DASH・起動画像・見守り役）
  - `opt-logger-v2-racecapture.tar`：`/opt/logger-v2-racecapture`
  - `home-RaceCapture-UNOQ.tar`：本体の`~/RaceCapture-UNOQ`（入れる前の写し）。同じものを`~/RaceCapture-UNOQ.pre-sp7-3-20261213/`にも残した
  - `unit-files-before.txt`・`units-active-before.txt`・`wants-before.txt`：入れ替える前のサービスの一覧
  - `sudoers-ecocapture-dash`（本体のほうだけ）
- 外したユニットと`/opt/racecapture`・公式アプリ用のファイルは`~/racecapture_app_removed_20261213/{units,opt}/`へ移しただけ。戻し方は`archive/racecapture_app/README.md`

## 入れたもの

`install-display.sh --migrate` → `install-dash.sh` → `install-splash.sh`、`incident_monitor.py`を入れて見守り役を起動し直した。

## 確かめたこと（UTC）

| とき | 見たこと |
|---|---|
| 01:37 入れる前 | 受信99.1 Hz、`dropped` 352、SDの待ち行列の取りこぼし0、SDのエラー0、MCUのリセット0 |
| 01:38 入れ替え | Xorg（`ecologger-display`）とDASHが起動し直し、01:38:45にDASHが立ち上がった |
| 01:39〜01:40 | 受信96.5〜97.8 Hz、`dropped` 1,243で止まった（増えたのは入れ替えの最中だけ）、SDの取りこぼし0、ブリッジのエラー0 |
| 01:41:20 | `systemctl reboot`（ドックはつないだまま） |
| 01:42:20 起動から約1分 | 止まったサービス0。`ecologger-display`・`ecologger-display-watch`・`ecocapture-dash`・`ecologger-video`・`logger-v2-incident-monitor`・`ecocapture-mcu-supervisor`・`arduino-router`・`ecocapture-boot-check`が動いた。HDMIは`connected`で、`:2`にDASHの窓（1920×1080） |
| 01:42:29〜59 | 受信99.6〜100.6 Hz、`dropped` 955から増えない（起動直後の分）、SD・IMU・MCUのリセット0。LTEは送り始め（`first_frame`）、録画とeMMCの記録は新しいファイルで始まった |

- 入れ替えの最中（01:38:19〜36）のeMMCの記録で、行番号が63・35・415・95…と飛び、合わせて約900行欠けた。Linuxの受け取りが遅れた分で、STM32のSDの側は`sd_queue_dropped` 0（待ち行列の最大6,285）。
- `dash_switch.sh status`は`ecocapture-dash: active (power-on: enabled)`で、PCのEcoLoggerアプリが読む形のまま。`arduino`のsudoの許しはDASHの4つだけになった。
- 本体の`/`の空きは635 MB→1,018 MB。`/home/arduino`は別の区画なので、`/opt/racecapture`を`~/racecapture_app_removed_20261213/`へ移した時点で`/`の371 MBは空いていた。
- そのあとユーザーの了承（「消してよい」）で、移した`opt/racecapture`（371 MB）を消した。`/home/arduino`（録画・記録の区画）の空きが1.4 GBになった。`/`は1,018 MBのまま。ユニットと小さなファイル（2.2 MB）は戻し方のために残してある。

## 確かめていないこと

- ドックの抜き挿しでDASHを映し直すか。`display_watch.sh`は12/12の`display_transport.sh`からVNCの枝を除いただけで、PCの試験8件は通る。
- `tools/sugo_setup/dash_check.py --install`と、レンズのプレビュー（`tools/lens_view/`）を新しい形で動かすこと。
