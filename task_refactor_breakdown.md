# リファクタリング（動きを変えずに作りを直す）の分解

> 2026-12-13起票（ユーザー「その順で進めて」）。番号は`RF-x`（リポジトリ全体）と`FW-x`（本体のSTM32のファーム）。
> 系統の一覧は`ARCHITECTURE.md` 5章冒頭「タスクの置き場所」。

## 前提（守ること）

- **動きは変えない。** 先にいまの動きを試験で押さえ、試験が通ったまま直す（`task_spec_rebuild_breakdown.md`の決まりと同じ）
- **本体（UNO Q）・自宅のサーバー（5B）・スマホへ入れるものは、PCで作って試験まで。** 入れるのはユーザーの了承のあと、控えを取ってから（`v2_firmware_backup_20261110.md`）
- Ver.1（凍結）・`vendor/`・`circuit/`は触らない
- SP-9-3（Ver.1を別リポジトリへ）・SP-9-7（RaceCaptureの名前を外す）と重ねない。ここはその段取り
- 4章の過去の記述は直さず、置き場所を変えたら「いまの姿」の読み替えの表へ1行足す

## なぜSTM32を先にするか（2026-12-13、PCで組んで測った）

本体はスケッチを128 KiBの枠（LLEXTのヒープ）へ読み込む。「静的集計」はその枠に入るコード＋データの合計で、
いまの版（master `0231701`、UART1のNMEAを止めた版）は **130,340 B**。起動を確かめた130,365 Bまで **25 B** しか無い。
この枠のせいで、UTCへの直し（SP-17）・IMUの動作モードの読み取り（SP-35）・BNO055のエラーの値の読み取り（SP-38-1）をあきらめてきた。

| 中身 | 大きさ |
|---|---|
| SDの待ち行列（`sd_logger.h`の`sdQueue`） | 65,536 B |
| スレッドのスタック4本（Bridge 4,096・SD 4,096・CAN1 1,536・LTE 1,024） | 10,752 B |
| そのほかの入れ物（Bridgeの受け取り3,168・CAN1 2,176・LTE受信2,048・512 B×5 ほか） | 約14,000 B |
| 自前のコード | 約17,700 B |
| Bridge・RPC・msgpackのライブラリのコード | 約16,200 B |
| 文字列・Arduino・C++の標準 | 約4,700 B |
| 定数ほか | 約2,900 B |

土台のファーム（`arduino:zephyr@0.52.0`）の`malloc`は`CONFIG_COMMON_LIBC_MALLOC_ARENA_SIZE=-1`で、
カーネルの終わり（`_end`=0x20055EE8）からSRAMの終わり（0x200C0000）まで、**この枠と別に約424 KiB**ある。
スケッチの`malloc`は土台の`malloc`（`syms-dynamic.ld`）へつながる。行とCANの待ち行列（計9 KiB）は12/7（SP-21-1）からここで取っていて、本体で動いている。

## 作業

- [ ] RF-0 **試験を1つのコマンドで回す**（PCだけ）
  - [ ] RF-0-1 散らばった試験（Pythonの`test_*.py`約100本・WSLのg++の試験・再生の試験台・`test_map.cjs`・Androidの単体試験）を1つの入口から回す道具を作る。重いもの・道具が無いと回らないものは飛ばして、飛ばした理由を出す
  - [ ] RF-0-2 いま通るもの・落ちるものを基準として記録する（`outputs/refactor_baseline_<日付>/`）

- [ ] FW-1 **SDの待ち行列（64 KiB）を枠の外（`malloc`）へ移す**（PCで試験まで。本体は了承のあと）
  - [x] FW-1-1 `sdQueue`を`setup()`の頭で1回だけ`malloc`で取る。計算（`&65535`）は変えない。取れなかったらSDの記録を始めず状態に出す。2026-12-13の試し（リポジトリの外の写し）で静的集計130,340 B→64,820 B、コード+16 B
  - [x] FW-1-2 PCで組んで大きさを記録し、WSLのg++の試験と再生の試験台を全段通す（2026-12-13済み。静的集計130,340 B→**64,860 B**、コード+56 B。`sizeof(sdQueue)`が指し先では4になる落とし穴を定数`SD_QUEUE_BYTES`で避けた。再生の試験台PASS・g++の試験4本通過。詳細は`firmware/ecologger_v2/README.md`）
  - [ ] FW-1-3 （本体・了承のあと）控えを取って書き、起動・SDの記録・`sd_queue_max`・LTE・録画が続くことを確かめる

- [ ] FW-2 **`logger_impl.h`（約28 KB・225行）を役割ごとのファイルに分ける**（PCだけ）
  - [x] FW-2-1 IMU・GNSS・CAN1とOBD・CAN2・Bridgeの受け口・状態・`setup`/`loop`に分ける。書き方だけ変え、組んだ像が1バイトまで同じかで確かめる（同じなら本体に書かなくてよい）（2026-12-13済み。①長い行（最長2,339字）を改行と字下げだけで割り、②`logger_impl.h`の行を順番のまま11のファイルへ移した。ふだんの像（`6b7178b8…`）も、作業台用（`LOGGER_BENCH_FORMAT`＋`LOGGER_STALL_TEST`、`7cf72bd1…`）も分ける前と1バイトまで同じ。再生の試験台PASS・g++の試験4本通過。本体へ入れるときは増えたファイルも送る）
  - [ ] FW-2-2 `README.md`（日付順の追記で長い）を「いまの仕様」と「経緯」に分ける

- [ ] FW-3 **（要るときだけ）さらに小さくする**
  - [ ] FW-3-1 スレッドのスタックを`k_thread_stack_alloc`で枠の外へ（約10 KiB）
  - [ ] FW-3-2 `Bridge.call`の戻りの型をそろえてライブラリのコードを減らす（型ごとに約360 B）
  - [ ] FW-3-3 スタックの使った量を測って（`k_thread_stack_space_get`）大きさを見直す
  - [ ] FW-3-4 使っていないライブラリのMonitorとHCIを読み込まない（`BRIDGE_MONITOR_H`・`BRIDGE_HCI_H`を先に定義して中身を飛ばす。どちらも作るだけでは何も登録せず、`begin()`は呼んでいない）
    - [x] FW-3-4-1 PCで組んで試験（2026-12-13済み。静的集計64,860 B→**61,932 B**（−2,928 B）、像59,612 B、`20de9dd6…`。再生の試験台PASS・g++の試験4本通過）
    - [ ] FW-3-4-2 （本体・了承のあと）FW-1と一緒に書き、Linux側のEcoCaptureの受け取りが続くことを確かめる

- [ ] RF-1 **リポジトリを軽くする・直下の片付け**（動きに関係しない）
  - [x] RF-1-1 `EcoCapture/dist/`のzip 4本と`v1_test/drivers/`（約308 MB）を今後入れないようにする。履歴から消すのはforce pushが要るので別に決める（ユーザー）（2026-12-13済み。追跡を外しただけで、ファイルはこのPCに残した。`SHA256SUMS.txt`は追跡のまま。ドライバーは取り先と照合値を`v1_test/drivers/README.md`に書いた。GitHubのReleasesへ置くかは未定。**履歴からも消すかはRF-1-0-2と一緒にユーザーが決める**）
  - [ ] RF-1-0 **位置の入った机の上の記録を公開から外す**（2026-12-13夜に見つけた。公開リポジトリで、`AGENTS.md`の「位置を入れない」に反していた）
    - [x] RF-1-0-1 追跡を外し、今後入らないよう`.gitignore`へ足した（ファイルはPCに残した）：`outputs/hardware_check_20261003/`の`EL000042.BIN`・`EL000043.BIN`・`LOG_20261002T171909Z_7235bf5a.csv`（位置の入った36,004行が全部0.01度の同じ1区画）、`outputs/logger_v2_bench_20261001/production/`の`EL*.BIN` 3本、`v1_test/`の8月31日のログ8本（同じ区画）。8月〜10月の机の上で同じ場所なので、作業場所（自宅の可能性が高い）とみた
    - [ ] RF-1-0-2 **履歴からも消すか（ユーザーが決める）**：いまの版からは消えたが、過去のコミットには残っている。消すにはforce pushが要り、コミットの番号が変わる（RF-1-1の配布zipと一緒に1回でやるのがよい）
  - [ ] RF-1-2 直下のVer.1のCAN調査のCSV・ログ・JSONを`archive/`へ
  - [x] RF-1-3 12/3にやめた操作メニュー`tools/ecologger_menu/`を`archive/`へ（2026-12-13済み。`git mv`で`archive/ecologger_menu/`へ。`README.md`・`tools/README.md`・`CLAUDE.md`・コードの注釈2か所を直し、4章の読み替えの表に1行足した。設計の資料（`SPEC.md`・`docs/design/pc_app_requirements.md`）はやめる前の記録なのでそのまま）
  - [ ] RF-1-4 `EcoCapture/`（Godot版）がいまも使われるかを確かめ、使わないなら`archive/`へ

- [ ] RF-2 **言語をまたいで同じ計算を、共通の見本データで縛る**（HUDの`hud_layout.py`↔`hud_layout.h`と同じやり方）
  - [ ] RF-2-1 ラップの線の通過：`EcoCapture-Web/lap.py`・`LapTimer.kt`・`tools/analysis_export/export_session.py`
  - [ ] RF-2-2 DASHの計算：`RaceCapture-UNOQ/dash_model.py`↔`android-logger/app`の`Circuit.kt`
  - [ ] RF-2-3 取付の向き：`EcoCapture-Web/imu_mount.py`↔`Mount.kt`

- [ ] RF-3 **Pythonの道具どうしの読み込みを整える**：71本が`sys.path.insert`で読み合い、PCの道具約20本が本体用の`EcoCapture-Web/`を直接読む。本体へ配るファイルは動かさず、読み込み方を1か所の決まりにまとめる

- [ ] RF-4 **大きいファイルを分ける**：`tools/video_collect/video_collect.py`（1,404行）から。`EcoCapture-Web/server.py`（本体）・`tools/home_telemetry/live_bridge.py`（5B）は入れるのに了承が要るので後

- [ ] RF-5 **名前を外す**（SP-9-7に乗る。パスが変わるのでRF-3のあと）

## 順番

RF-0 → FW-1 → FW-2 → RF-1 → RF-2 → RF-3 → RF-4 → RF-5

## 案（まだ作業にしていないもの）

2026-12-13夜に洗い出した候補は下に足していく。作業にすると決めたら上へ番号を付けて移す。
