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
いまの版（master `5149fa1`、UART1のNMEAを止めた版）は **130,340 B**。起動を確かめた130,365 Bまで **25 B** しか無い。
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
  - [x] RF-0-1 散らばった試験（Pythonの`test_*.py`約100本・WSLのg++の試験・再生の試験台・`test_map.cjs`・Androidの単体試験）を1つの入口から回す道具を作る。重いもの・道具が無いと回らないものは飛ばして、飛ばした理由を出す（2026-12-13済み。`tools/dev/run_tests.py`。本体・5Bで動くフォルダーの試験はWSLの`/root/ecocap-venv`で回す（Windowsではfcntl・os.getuid・unixソケットが無く落ちていた）。組は python・cpp・node・replay・android・fwsize（ファームを組んで静的集計が130,365 Bを超えたら落とす）。使い方は`CLAUDE.md`の「よく使うコマンド」）
  - [x] RF-0-2 いま通るもの・落ちるものを基準として記録する（`outputs/refactor_baseline_<日付>/`）（2026-12-13済み。`outputs/refactor_baseline_20261213/`。通った70・落ちた2・飛ばした3。落ちた2本と飛ばした3本は環境のせいと見ている。理由は同じフォルダーの`README.md`）

- [x] FW-1 **SDの待ち行列（64 KiB）を枠の外（`malloc`）へ移す**（PCで試験まで。本体は了承のあと）
  - [x] FW-1-1 `sdQueue`を`setup()`の頭で1回だけ`malloc`で取る。計算（`&65535`）は変えない。取れなかったらSDの記録を始めず状態に出す。2026-12-13の試し（リポジトリの外の写し）で静的集計130,340 B→64,820 B、コード+16 B
  - [x] FW-1-2 PCで組んで大きさを記録し、WSLのg++の試験と再生の試験台を全段通す（2026-12-13済み。静的集計130,340 B→**64,860 B**、コード+56 B。`sizeof(sdQueue)`が指し先では4になる落とし穴を定数`SD_QUEUE_BYTES`で避けた。再生の試験台PASS・g++の試験4本通過。詳細は`firmware/ecologger_v2/README.md`）
  - [x] FW-1-3 （本体・了承のあと）控えを取って書き、起動・SDの記録・`sd_queue_max`・LTE・録画が続くことを確かめる（2026-12-13 8時24分にFW-1〜FW-3をまとめて本体へ書いた。`outputs/fw_refactor_flash_20261213/`）。本体で組んだ静的集計43,788 B・像58,388 B（`d566b2d7…`）。10分の通電で受信95〜101 Hz、IMUの取りこぼし（`dropped`）は起動直後の352のまま増えず、`sd_queue_dropped`・SDのエラー・`imu_resets`・`gnss_errors`・`lte_overflows`・`bridge_errors`・`mcu_resets`は0、`sd_queue_max`は最大1,906（書く前は2,021）、`can_overflow`は書く前と同じ`[0, 1]`、録画・LTE・測位も続いた。控えはPC `Documents\UNOQ_fw_backup\2026-12-13-refactor\`と本体`~/fw_refactor_20261213/`（戻し方は中の`README.txt`）
    - 2026-12-14 走行でも確かめた：12/13午後と12/14の走行のeMMCの3本で、毎秒99.7行、通し番号の抜けは31行（0.32秒）が1回だけ、電源が切れた瞬間の`sd_queue_dropped`・SDのエラー・`mcu_resets`は0（`ARCHITECTURE.md` 4章 2026-12-14夜）
  - **FW-1〜FW-3をまとめて本体へ入れるときの手順（2026-12-13に書いた。了承のあと）**
    1. （12/13に確かめた：SP-38-1は12/12 10:22に書いたSP-7-8の像（`1a98a50`）にもう入っていた。ここに書いた「PCで止まっている」は誤り）いまのmasterのファームには、**前からPCで止まっているSP-38-1（IMUの動きの割り込みを外す、12/11）も入っている**。一緒に入れてよいかを先に決める（入れないなら、SP-38-1の行だけを戻した写しを別に作って組む）
    2. 控え：本体で動いているのは12/10のSP-31の像（本体で組んだ静的集計130,292 B・`4d640243…`）（12/13に確かめた：実際は12/12のSP-7-8の像、静的集計130,340 B・`52d0c8ff…`だった）。`v2_firmware_backup_20261110.md`の4-1の形で戻せるよう、本体の`~/ecologger_v2/`をまるごと写して日付つきで残す
    3. 送るもの：`firmware/ecologger_v2/`をまるごと（FW-2-1で増えた11本を含む）。`EcoCapture-Web/Update-UNOQ.ps1 -Firmware`はフォルダーごとtarで送り、本体の元のソースも`~/ecologger-source-backups/`とPCへ控えるが、**組んですぐ書く**（`build-mcu.sh`）。下の4を挟むなら、送って展開するところまでを手で行い、`sh ~/ecologger_v2/build.sh`だけを先に回す。古いファイルが本体に残っていても読まれない（`logger_impl.h`が読む名前だけ使う）
    4. 本体で`sh build.sh`→`image-audit.json`の静的集計と区画ごとの大きさを、PCで組んだ値（**静的集計43,784 B**、`build_pc.sh`の`image-audit.json`）と比べる。11/16に確かめたとおり、同じソースならこの2つは本体とPCで同じになる（像のファイルは記号の名前の分だけ違うので、SHA-256は比べない）。違ったら書かずに止めて理由を調べる
    5. `sh ~/EcoCapture-Web/flash-mcu.sh ~/ecologger_v2_build/logger_compact.elf-zsk.bin`で書く。起動して、エラーのLEDだけが点いて止まったら、取れなかった入れ物がある（FW-3-1のカーネルのヒープが一番疑わしい）→ 控えの像へ戻す
    6. 確かめ：状態のJSON（`sd_queue_dropped`・`dropped`・`can_overflow`が0のまま、`sd_queue_max`）、SDの記録が増える、IMU・GNSS・CAN1・CAN2の値、LTEの送信、録画とDASH。少なくとも10分、できれば1時間の走行かガレージでの通電

- [ ] FW-2 **`logger_impl.h`（約28 KB・225行）を役割ごとのファイルに分ける**（PCだけ）
  - [x] FW-2-1 IMU・GNSS・CAN1とOBD・CAN2・Bridgeの受け口・状態・`setup`/`loop`に分ける。書き方だけ変え、組んだ像が1バイトまで同じかで確かめる（同じなら本体に書かなくてよい）（2026-12-13済み。①長い行（最長2,339字）を改行と字下げだけで割り、②`logger_impl.h`の行を順番のまま11のファイルへ移した。ふだんの像（`6b7178b8…`）も、作業台用（`LOGGER_BENCH_FORMAT`＋`LOGGER_STALL_TEST`、`7cf72bd1…`）も分ける前と1バイトまで同じ。再生の試験台PASS・g++の試験4本通過。本体へ入れるときは増えたファイルも送る）
  - [ ] FW-2-2 `README.md`（日付順の追記で長い）を「いまの仕様」と「経緯」に分ける

- [ ] FW-3 **（要るときだけ）さらに小さくする**
  - [x] FW-3-1 スレッドのスタックを`k_thread_stack_alloc`で枠の外へ（約10 KiB）
    - [x] FW-3-1-1 PCで組んで試験（2026-12-13済み。4本のスタック（4096・1536・1024・4096 B）をカーネルのヒープ（`CONFIG_HEAP_MEM_POOL_SIZE`＝128 KiB）から`allocateBuffers()`で取る。RouterBridgeのライブラリが自分の8 KiBのスタックを同じやり方で本体で取っているので、道は確か。静的集計55,412 B→**44,772 B**（−10,640 B）、像59,864 B、`76a4b503…`。再生の試験台PASS・g++の試験4本通過・机の上の試験用の組み方でも組める）
    - [x] FW-3-1-2 （本体・了承のあと）FW-1・FW-3-4・FW-3-5と一緒に書く。**カーネルのヒープの空きはPCでは測れない**：足りなければ起動でエラーのLEDだけ点いて止まるので、そのときはこの手だけ戻す（スタックの使った量はFW-3-3）（2026-12-13 8時24分にFW-1〜FW-3をまとめて本体へ書いた。`outputs/fw_refactor_flash_20261213/`）
  - [ ] FW-3-2 `Bridge.call`の戻りの型をそろえてライブラリのコードを減らす（型ごとに約360 B）
  - [ ] FW-3-3 スタックの使った量を測って（`k_thread_stack_space_get`）大きさを見直す
  - [x] FW-3-4 使っていないライブラリのMonitorとHCIを読み込まない（`BRIDGE_MONITOR_H`・`BRIDGE_HCI_H`を先に定義して中身を飛ばす。どちらも作るだけでは何も登録せず、`begin()`は呼んでいない）
    - [x] FW-3-4-1 PCで組んで試験（2026-12-13済み。静的集計64,860 B→**61,932 B**（−2,928 B）、像59,612 B、`20de9dd6…`。再生の試験台PASS・g++の試験4本通過）
    - [x] FW-3-4-2 （本体・了承のあと）FW-1と一緒に書き、Linux側のEcoCaptureの受け取りが続くことを確かめる（2026-12-13 8時24分にFW-1〜FW-3をまとめて本体へ書いた。`outputs/fw_refactor_flash_20261213/`）
  - [x] FW-3-5 残りの大きな固定の入れ物（SDの512 B×4・LTEの送り512 B／受け2048 B・CAN1の待ち行列128件）も、FW-1と同じく起動時に土台の`malloc`から取る（案-FW-A5。`allocateBuffers()`で1回に取る。取れなければエラーのLEDだけ点けて止まる。大きさは使う所に書いたまま、`sizeof`は使っていないことをgrepで確かめた）
    - [x] FW-3-5-1 PCで組んで試験（2026-12-13済み。静的集計61,932 B→**55,412 B**（−6,520 B）、像59,864 B、`1a5f402c…`。再生の試験台の全部の段（命令の段を含む）PASS・g++の試験4本通過・机の上の試験用の組み方（`LOGGER_BENCH_FORMAT`・`LOGGER_STALL_TEST`）でも組める）
    - [x] FW-3-5-2 （本体・了承のあと）FW-1・FW-3-4と一緒に書く（2026-12-13 8時24分にFW-1〜FW-3をまとめて本体へ書いた。`outputs/fw_refactor_flash_20261213/`）
  - [x] FW-3-6 状態のJSONの`result`を、`String::replace`4回の写しでなく、エスケープしながら直接書く（案-FW-A6）
    - [x] FW-3-6-1 PCで組んで試験（2026-12-13済み。静的集計44,772 B→**44,196 B**（−576 B）、像59,024 B、`1ede70cc…`。前の書き方と同じ文字になることを、ランダムな20万通りの文字列で比べた（違い0）。再生の試験台PASS（`FILES0`の答えのJSONも読める）・g++の試験4本通過）
    - [x] FW-3-6-2 （本体・了承のあと）ほかのFW-3と一緒に書く（2026-12-13 8時24分にFW-1〜FW-3をまとめて本体へ書いた。`outputs/fw_refactor_flash_20261213/`）
  - [x] FW-3-7 命令の読み分けで一時的な文字列を作らない（案-FW-A7。`startsWith`→`strncmp`・`c[0]`、`substring`→`c.c_str()+1`、`execute`・`sdWrite`は参照で受ける、16進は`decodeHex`でその場で読む）
    - [x] FW-3-7-1 PCで組んで試験（2026-12-13済み。静的集計44,196 B→**43,784 B**（−412 B）、像58,344 B、`3b6dc72f…`。再生の試験台の命令の段（Hの端・W・R・断る場面の14通り）を含めPASS・g++の試験4本通過・机の上の試験用の組み方でも組める）
    - [x] FW-3-7-2 （本体・了承のあと）ほかのFW-3と一緒に書く（2026-12-13 8時24分にFW-1〜FW-3をまとめて本体へ書いた。`outputs/fw_refactor_flash_20261213/`）

- [ ] RF-1 **リポジトリを軽くする・直下の片付け**（動きに関係しない）
  - [x] RF-1-1 `EcoCapture/dist/`のzip 4本と`v1_test/drivers/`（約308 MB）を今後入れないようにする。履歴から消すのはforce pushが要るので別に決める（ユーザー）（2026-12-13済み。追跡を外しただけで、ファイルはこのPCに残した。`SHA256SUMS.txt`は追跡のまま。ドライバーは取り先と照合値を`v1_test/drivers/README.md`に書いた。GitHubのReleasesへ置くかは未定。**2026-12-14、RF-1-0-2と一緒に履歴からも消した**）
  - [x] RF-1-0 **位置の入った机の上の記録を公開から外す**（2026-12-13夜に見つけた。公開リポジトリで、`AGENTS.md`の「位置を入れない」に反していた）
    - [x] RF-1-0-1 追跡を外し、今後入らないよう`.gitignore`へ足した（ファイルはPCに残した）：`outputs/hardware_check_20261003/`の`EL000042.BIN`・`EL000043.BIN`・`LOG_20261002T171909Z_7235bf5a.csv`（位置の入った36,004行が全部0.01度の同じ1区画）、`outputs/logger_v2_bench_20261001/production/`の`EL*.BIN` 3本、`v1_test/`の8月31日のログ8本（同じ区画）。8月〜10月の机の上で同じ場所なので、作業場所（自宅の可能性が高い）とみた
    - [x] RF-1-0-3 （2026-12-14、消す前に履歴の全部のファイルを中身で調べ直して見つけた）同じ区画の位置（`lat_e7`・`lon_e7`、NMEA、度）が入った検証記録が、まだ36本追跡されていた：`outputs/logger_v2_bench_20261001/`の直下のJSON 8本、`device_logs/`の下の`gnss_100k`・`gnss_400k`・`gnss10_actual`・`can2_final`のJSONL・集計、`production/`のSDのCSV 2本。追跡を外し`.gitignore`へ足した（ファイルはPCに残した）。基板の図面（`.kicad_pcb`・`.svg`）とDiscordの書き出しは数字が偶然似ていただけ。画面の写真（`production/web_final_*.png`）に地図は写っていない
    - [x] RF-1-0-2 **履歴からも消した**（2026-12-14、ユーザー「履歴から消す」、zip・ドライバーも「一緒に消す」）。`git filter-repo`でGitHubの全ブランチ（20本）とタグ`operate-v0.1`から、RF-1-0-1・RF-1-0-3のファイル（中身のIDでも消し、別の名前の写しも含む）とRF-1-1のzip 4本・ドライバーを消してforce pushした。書き換えのあとに全部のファイルを調べ直して位置は0件、masterのファイルの木は書き換えの前と同じ、大きさは433 MB→194 MB。このPCの3つのworktreeも新しい履歴へそろえた。資料に書いてあった古いコミット番号（21ファイル・112か所）は新しい番号へ置き換えた。書き換えの前の控え（GitHubの写し・このPCの全ブランチとstashのbundle・古い番号→新しい番号の表）は`Documents\EcoLogger_history_backup_20261214\`（位置が入っているのでリポジトリへは入れない）。
      - [ ] RF-1-0-4 **GitHubのサポートに、古いコミットの消去を頼む（ユーザー）**：マージ済みのPR #1・#3の参照（`refs/pull/*/head`）は持ち主にも書き換えられず、古いコミットを指したまま。古いコミットは番号を知っていれば開ける。GitHubのサポートの窓口（Remove sensitive data）から、リポジトリ名・PRの番号・`first-changed-commits`（控えのフォルダーにある）を添えて頼む。済んだら、古い番号（例：`75e7031`）がGitHubで開けないことを確かめて閉じる
  - [ ] RF-1-2 直下のVer.1のCAN調査のCSV・ログ・JSONを`archive/`へ
  - [x] RF-1-3 12/3にやめた操作メニュー`tools/ecologger_menu/`を`archive/`へ（2026-12-13済み。`git mv`で`archive/ecologger_menu/`へ。`README.md`・`tools/README.md`・`CLAUDE.md`・コードの注釈2か所を直し、4章の読み替えの表に1行足した。設計の資料（`SPEC.md`・`docs/design/pc_app_requirements.md`）はやめる前の記録なのでそのまま）
  - [ ] RF-1-4 `EcoCapture/`（Godot版）がいまも使われるかを確かめ、使わないなら`archive/`へ

- [ ] RF-2 **言語をまたいで同じ計算を、共通の見本データで縛る**（HUDの`hud_layout.py`↔`hud_layout.h`と同じやり方）
  - [x] RF-2-1 ラップの線の通過：`EcoCapture-Web/lap.py`・`LapTimer.kt`・`tools/analysis_export/export_session.py`（2026-12-13済み。見本`tools/dev/parity/lap_crossings.json`（17場面、架空の点）と作る道具`make_lap_crossings.py`（`--check`）。3つの試験（`test_lap.py`・`test_export_session.py`・`LapParityTest.kt`）が同じ見本を読む。製品のコードは変えていない。わざと違う所は見本に理由つきで書き、一覧は`tools/dev/parity/README.md`）
  - [x] RF-2-2 DASHの計算：`RaceCapture-UNOQ/dash_model.py`↔`android-logger/app`の`Circuit.kt`（2026-12-13済み。見本`tools/dev/parity/circuit_dash.json`（41場面）と`make_circuit_dash.py`（`--check`）。`test_dash_model.py`の`CircuitParityTest`と`CircuitParityTest.kt`が同じ見本を読む。製品のコードは変えていない。見本のJSONだけを直したときはGradleに`--rerun`が要る）
  - [x] RF-2-3 取付の向き：`EcoCapture-Web/imu_mount.py`↔`Mount.kt`（2026-12-13済み。見本`tools/dev/parity/imu_mount.json`（27場面）と`make_imu_mount.py`（`--check`）。`test_imu_mount.py`の`MountParityTest`と`MountParityTest.kt`が同じ見本を読む。本体の更新ではリポジトリの外なので飛ぶ。製品のコードは変えていない）

- [ ] RF-3 **Pythonの道具どうしの読み込みを整える**：71本が`sys.path.insert`で読み合い、PCの道具約20本が本体用の`EcoCapture-Web/`を直接読む。本体へ配るファイルは動かさず、読み込み方を1か所の決まりにまとめる

- [ ] RF-4 **大きいファイルを分ける**：`tools/video_collect/video_collect.py`（1,404行）から。`EcoCapture-Web/server.py`（本体）・`tools/home_telemetry/live_bridge.py`（5B）は入れるのに了承が要るので後
  - [x] RF-4-1 `video_collect.py`を、本体から集める・PCに置く・消す部品の`collect_core.py`（元の43〜789行を順番も中身もそのまま、760行）と、画面とHTTPの`video_collect.py`（660行）に分けた（2026-12-13済み。外から`vc.<名前>`で使っていた名前は`video_collect.py`から全部読み直して出す。試験の差し替えは`collect`の1か所だけ`collect_core`へ直した（呼ぶ側が移ったため。差し替えが届いていることを数えて確かめた）。`tools/video_collect`の試験198件・`collect_logs` 24件・`remote_command` 19件が分ける前と同じく全部通る。本体を探しに行かない形でサーバーを起こし、`/`・`/api/state`・`/api/settings`が答えることを確かめた）

- [ ] RF-5 **名前を外す**（SP-9-7に乗る。パスが変わるのでRF-3のあと）

## 順番

RF-0 → FW-1 → FW-2 → RF-1 → RF-2 → RF-3 → RF-4 → RF-5

## 案（まだ作業にしていないもの）

2026-12-13夜に洗い出した候補は下に足していく。作業にすると決めたら上へ番号を付けて移す。

> 2026-12-13夜、5つの領域を読むだけの調べで出した（合わせて約100件）。番号は`案-領域-番号`。
> 大きさ：S＝1時間以内・M＝半日・L＝それ以上。「本体」「5B」「スマホ」は入れる先（入れるのは了承のあと）。
> 推測のものは（推測）と書いた。**動きが変わるもの（不具合の疑い）は、下の「見つかった食い違い」に分けた。**

### 見つかった食い違い（リファクタリングの外。直すかはユーザーが決める）

| # | どこ | 何が違うか | 入れる先 |
|---|---|---|---|
| D-1 | `EcoCapture-Web/lap.py`↔`tools/analysis_export/export_session.py` | 粗い測位（hacc>25 m）をはさんで線を越えたとき、本体は数えず、書き出しは1秒以内なら数える。本体は時刻をミリ秒に丸め、書き出しは丸めない | 本体かPC |
| D-2 | `RaceCapture-UNOQ/dash_model.py`↔`Circuit.kt` | ちょうど.5の丸め：Pythonは偶数へ、Kotlinは四捨五入。速度・回転数の表示、警告の値（122.5）、ピットロードの60.5 km/hの色が分かれる | 本体かスマホ |
| D-3 | 同上 | 今の周の時計：本体は12/4（TS-1-7）から`lap_clock`でなめらかに進めるが、スマホは届いた値のまま | スマホ |
| D-4 | `lap.py`↔`LapTimer.kt` | 測位を覚えておく数`KEEP_INSIDE`：Python 1200、Kotlin 600（`LapTimer.kt`冒頭の違いの一覧にも無い） | スマホ |
| D-5 | `tools/setups/setups.py`↔`lap.py` | 線の向き360°を`setups.py check`は通し、本体は断る | PC（**12/13に`setups.py check`も360を断るようにした**。いまのコースのファイルは全部通る） |
| D-6 | `SettingsActivity.kt:394` | 「温度は1秒続けたら出る」と書いてあるが、値は5秒（`Circuit.kt:78`） | スマホ（**12/13に文を5秒へ直した**。本体の`dash_model.py`も5秒。スマホへは次に入れるときに入る） |
| D-7 | `android-logger/README.md:88` | もう無い`PodiumDirect.kt`の段が残る | —（**12/13に「11/13にやめた」へ直した**） |
| D-8 | `EcoCapture-Web/server.py:1171-1182` | SDのダウンロードが「操作中か」を見てから印を付けるまでに`await`があり、同時に2本来ると両方通る（推測。データはロックで守られるが、先に終わった方が印を消す） | 本体 |
| D-9 | `EcoCapture-Web/server.py:240-275` | `.meta.json`が壊れていると`stop()`から例外が漏れ、集めるループで「bridgeのエラー」と数えられる（推測） | 本体 |
| D-10 | `RaceCapture-UNOQ/boot_communication_check.py:46`↔`mcu-supervisor.py` | 起動時の確かめは`flash-mcu.sh`のロックを取らずにルーターを起こし直す。見守り役の待ち（120秒）と重なりうる（推測） | 本体 |
| D-11 | `EcoCapture-Web/device_agent.py:100-128` | `Metrics.sample()`がロックの外で値を書き換え、2つのスレッドから呼ばれる | 本体 |
| D-12 | `tools/home_telemetry/deploy/bridge.Dockerfile:7` | `home.html`・`laps.html`をCOPYしていないが`live_bridge.py`は出している。x86の手順で組むと`/home`が開かない（推測。5Bは別の入れ方かも） | 5B（**12/13にCOPYへ2つ足した**。`/home`は`page_version`がファイルを読むので、無いと開くたびに落ちていた。5Bは別の入れ方なので変わらない） |
| D-13 | `EcoCapture-Web/deploy.sh` | 像に入る`test_video_store.py`・`test_sd_timestamp.py`を本体の更新のたびに回していない（**12/13に足した**。本体へは次の更新で入る。`test_video_store`の共通の場面はリポジトリの外では飛ぶ。どちらも本体と同じく単独のフォルダーとWSLの環境で通ることを確かめた） | 本体 |
| D-14 | `tools/video_collect/course_lines.py`↔`course_sync.py` | 線の控えの置き場が`course-backups`（ハイフン）と`course_backups`（下線）で2つに分かれている | PC（**12/13に`course_backups`の1つへまとめた**。このPCにはどちらのフォルダーもまだ無かった） |
| D-15 | `tools/video_collect/settings_ops.py:81` | 「settings.jsのST_TOOLSへ足す」と書いてあるがST_TOOLSはどこにも無い（ボタンは`video_collect.html:254`にじか書き）（**12/13に注釈を直し、ボタンと`TOOLS`・`OPENED`が1対1か・`.cmd`があるかを見る試験`ToolButtonsTest`を足した**） | PC |
| D-17 | `export_session.py`の`line_crossings` | 線の上でふらつくと、本体・スマホは1回と数えるが、書き出しの`line_crossings`は越えるたびに全部返す（再武装が無い）。`split_laps`は5秒以内の通過を使わないので周は同じ。向きの無い線を渡すと空でなくTypeError（RF-2-1の見本で見つけた） | PC |
| D-18 | `lap.py`↔`LapTimer.kt`↔`export_session.py` | 越えた時刻がちょうどx.5 msのとき、本体は偶数へ丸め、スマホは上へ丸め、書き出しは丸めない（D-2と同じ根。RF-2-1の見本に入れた） | 本体かスマホ |
| D-19 | `sd_card.h`の`sdWrite`（Wの命令） | カードが書き込みで忙しい間、SPIのロックを持ったまま眠らずに待つ（最大3秒）。記録の書き込み（`sd_logger.h`の`cardWrite`）はロックを離して1 msずつ眠る。Wは記録していないときだけ通るので害は小さいが、その間CAN2（同じSPI）が読めない。区画の外へも書ける（Rは区画の中だけ） | 本体 |
| D-20 | `dash_model.py`↔`Circuit.kt` | 本体のSTM32から何も来ていない間、本体のDASHは送信の灯を出し続け（`送信中`など）、スマホは`送信 --`にする（RF-2-2の見本で見つけた。実際に起こりうる） | 本体かスマホ |
| D-21 | 同上 | 文字にするときの丸め：Pythonは2進の値のまま、Javaの`String.format`は10進に直してから上へ丸めるので、ちょうど半分でない値でも分かれる（ベスト比の0.015秒→`+0.01`と`+0.02`、電圧12.25 V→`12.2V`と`12.3V`）。回転数のバーの黄のコマ数（15・35・55コマのとき。既定の40コマでは出ない）、負の録画残り時間の形なども少し違う（RF-2-2の見本に全部入れた） | 本体かスマホ |
| D-22 | `EcoCapture-Web/build_public.py` | 本体の更新のたびに作る閲覧専用のページ（ポート8081の`public/index.html`）が、`web/index.html`にあとから足された`podium.js`・`lap.js`の読み込みを残すが、その2つは`public/`へ写していないので読めない（12/13にPCで作り直して見つけた。リポジトリの`public/index.html`は古い形のままで、本体で作るものと違う。案-LX-14） | 本体（**12/13に直した**：2本は設定の画面のものなので閲覧のページから外す。見出しの`WEB / 0.1`→`VIEWER`の置き換えも、版が0.2になって効いていなかったので直した。`EcoCapture-Web/test_build_public.py`で、読み込むファイルが全部`public/`にあることを見る。本体へは次の更新で入る） |
| D-24 | `EcoCapture-Web/build_public.py`（閲覧専用のページ） | IMUの段の「今の向きで1Gを取る」「校正をやり直す」のボタンが、閲覧専用のページにも残っていた。つないでいるのは`app.js`だけで、閲覧のページでは押しても何も起きない（D-22を直すときに見つけた） | 本体（**12/13に閲覧のページから外した**。本体へは次の更新で入る） |
| D-23 | `EcoCapture-Web/imu_mount.py`↔`Mount.kt` | 取付の向きの細かな違い（RF-2-3の見本で見つけた）：(1) 止まって1Gを取るとき、ゆれて取れないと本体は2秒後に取り直し、スマホは次の行から毎回試す（1.5秒の差）。(2) 前方を覚えたあとに手で「1Gを取る」と、本体は10°を超えて違えば覚えた前方を忘れ、スマホは残す（付け直したあとに出る）。(3) 消した直後の手の1Gを、本体は断り、スマホは取る。上下のGの0と1・覚える前の前方の決め方は、両方の注釈にある既知の違い | 本体かスマホ |
| D-16 | STM32の`loop()`（ライブラリの`__loopHook`） | `provide_safe`を使っていないのに、ループのたびに最大10 ms待ってから1 ms寝ている疑い（推測、ライブラリのコードから） | 本体 |

### STM32のファーム（`firmware/ecologger_v2/`）— 静的集計をさらに減らす

FW-1・FW-3-4・FW-3-5・FW-3-1・FW-3-6・FW-3-7のあとは**43,784 B**（起動を確かめた130,365 Bまで約86 KB。11/16の130,340 Bの約3分の1）。急ぎではない。数字は11/16の地図ファイルとライブラリのソースからの見込み（A1だけは12/13に組んで測った）。

| 案 | 中身 | 減る量 | 危険 | 大きさ |
|---|---|---|---|---|
| 案-FW-A1 | ライブラリのMonitorとHCIを読み込まない | **2,928 B（測った）** | 低 | **FW-3-4で済み** |
| 案-FW-A2 | RPCliteの受け口の数を3→1（`build.sh`の直しに足す。使う伝送は1本だけ） | **2,140 B（12/13にPCのライブラリの写しを一時的に直して測った。61,932→59,792 B）** | 低。ただし2本目の伝送を作ると起動で止まる（ライブラリが`while(true)`で待つ） | S |
| 案-FW-A3 | 受け取りの検査で`unpackObject`を通さず、`rpc_frame.h`で種類と数を読む（float・ext・mapなどを読む部品が外れる） | 約1.5〜3 KB | 低〜中。先に案-FW-C4の試験 | M |
| 案-FW-A4 | `attachInterrupt`をやめ、ZephyrのGPIOの割り込みを直接使う（全ポート分の表1,332 Bが外れる） | 約1.4〜1.6 KB | 中 | M |
| 案-FW-A5 | 残りの固定の入れ物（CAN1の待ち行列・LTEの入れ物・SDの512 B×4・スレッドの構造体）もFW-1と同じく`malloc`へ。`sizeof`の落とし穴をgrepで確かめる | 約7.8 KB | 低 | **FW-3-5で入れ物の分は済み（−6,520 B）、スタックはFW-3-1で済み（−10,640 B）。スレッドの構造体（248 B×4）は残り** |
| 案-FW-A6 | 状態のJSONを`String::replace`4回でなく、エスケープしながら直接写す | **576 B（測った）** | 低 | **FW-3-6で済み** |
| 案-FW-A7 | 命令の読み分けで一時の`String`を作らない（`startsWith`6か所・`substring`・値渡し） | **412 B（測った）** | 低 | **FW-3-7で済み** |
| 案-FW-A8 | `lteRead`を1字ずつ`String+=`でなく1回の確保で作る。16進の表を1つに | 約80〜120 B、ヒープの断片化も減る | 低 | S |
| 案-FW-A9 | SDの1セクターの読み書きを1か所に（`sdWrite`↔`cardWrite`、`sectorRead`↔`cardRead`） | 約150〜250 B | 中（待ち時間が変わる） | M |
| 案-FW-A10 | 数えの変数を構造体にまとめる（関数ごとに持つ変数のアドレスが減る） | 約200〜600 B（推測） | 低 | M |
| 案-FW-A11 | ライブラリの`__loopHook`の中身を`k_yield()`だけにする（D-16） | 約200〜300 B、ループも速くなる | 中（ループの速さが変わる） | S |
| 案-FW-A12 | RPCの受け取りの入れ物を1024→256 B（入ってくるのは64 B以下） | A2のあと約770 B | 中〜低 | S |
| 案-FW-A13 | 受信機の設定3通を`static const`の表1つに | 約40〜80 B | 低 | S |
| 案-FW-A14 | 小物（`sdReady`をstatic、`execute`を参照渡し） | 約30〜80 B | 低 | S |
| 案-FW-A15 | `sdScratch`と`sectorBuf`を同じ512 Bに（記録中はHを断る） | 512 B | 中 | S |
| （やらない） | printf系の手書き（libcは土台の側なので増える）、状態の項目を減らす（1項目約20 B）、CAN1・LTEの入れ物を小さくする（IMUの設定の70 msでCAN1があふれる計算） | — | — | — |

**分け方の続き（像を変えずにできる）**：案-FW-B1 ファイルの途中にある`#include`（`sd_logger.h`・`lte_uart.h`・`obd_query.h`・`ubx_parse.h`）を`logger_impl.h`の並びへ上げる（ファイルをその前後で切る）／案-FW-B2 前方宣言（`sdRecord`・`fatClock`）を`logger_shared.h`の頭へ／案-FW-B3 各ファイルの頭に「前のファイルから使う名前」を1行。**像が変わる原因**：定義の順番を変える・`.cpp`にする・システムのヘッダの順を変える・staticの付け外し。

**試験の穴**：案-FW-C1 H・W・R→sdreadの一連とその端（`H:`、奇数の長さ、512超）の段が再生の試験台に無い（**12/13に足した**。RPCの段の終わりで、記録中に断る6通り・Hの端5通り・区画の外のR 2通り・H×32→W→読み戻しを試しの模様と元の中身の2回。試験台のSDカードは、忙しい間の読みに1 µsずつ時計を進めるようにした（眠らずに待つWの待ちが終わるように））／案-FW-C2 LTE（電源の順・20秒で切る・流量制御）の試験が無い／案-FW-C3 命令を断る場面（記録中のSD・FILES・W、不正なC）（**12/13にC1と一緒に足した**）／案-FW-C4 `build.sh`が手直ししたRPCliteの本物を一度もPCで組んでいない（MsgPackは見出しだけなのでg++で組める）／案-FW-C5 大きさの上限を超えたら落とす検査を`run_tests.py`へ／案-FW-C6 WSLのg++は`unsigned long`が64ビット（`-m32`の段を足す）／案-FW-C7 FW-1の`malloc`が取れなかったときの段

**録画のソフト（`tools/unoq_overlay_enc/`）の読みやすさ**：案-REC-1 `overlay_rec.c`の`main()`（約350行）を段ごとの関数に／案-REC-2 環境変数17個を1つの表に／案-REC-3 `hud_layout.h`の種類の表3つと文字列とenumを1つの表に／案-REC-4 `hud_draw`・`hud_item`を種類ごとの関数に（頂点の順を変えなければ`hud_dump.c`で1画素まで比べられる）／案-REC-5 スレッドで分け合う値を構造体にまとめて型で区別。どれも本体・M前後

### 本体のLinux（`EcoCapture-Web/`・`RaceCapture-UNOQ/`）— どれも本体へ入れる

| 案 | 中身 | 大きさ |
|---|---|---|
| 案-LX-1 | `server.py`（1,237行）を記録・SD・機器の受け口などに分ける。試験の差し替え先（`self.s.LOGS`を30回など）がずれないように。案-LX-2・3が先 | L |
| 案-LX-2 | 記録の開始・停止を`Runtime`の中へ（いまはクラスとAPIの関数が呼び合い、外から差し込んでいる） | M |
| 案-LX-3 | 本体の中心のループ`collect()`（89行）に試験が無い。作り物のbridgeで3点を押さえてから分ける | M |
| 案-LX-4 | root権限の手伝い役への問い合わせ（同じ組み立てが3回）を1つの関数に | S |
| 案-LX-5 | 「一時ファイルに書いて置き換える」8通りの書き方を`atomic.py`へ（引数はいまのまま） | M |
| 案-LX-6 | NAV-PVTとIMUの読み方（同じオフセットが3か所）を`sd_decode.py`の関数1つに | M |
| 案-LX-7 | FAT32の読み方とセクターの書き込み（3か所・2か所）をまとめる | M |
| 案-LX-8 | SDの要約（距離・速さ・軌跡の間引き）をAPIから純粋な関数へ出して試験 | S |
| 案-LX-9 | SD操作の状態を書く所を1か所に（D-8の下ごしらえ） | M |
| 案-LX-10 | `podium.py`（834行）から通話とWebSocketを外に出す | M |
| 案-LX-11 | 送れなかった理由の文字列を1か所に（どこでも出していない文が混ざっている） | S |
| 案-LX-12 | 使われていないコード（`SIM7070.readline`・`TelemetryBridge.read`・たどり着かない枝など） | S |
| 案-LX-13 | 参照の無い設定（`arduino-router-vehicle.conf`。説明の文書にしか出てこない）と一度きりの`verify_*.py`を`archive/`へ。**12/13に訂正**：`racecapture-app-control.sudoers`は`touch_launcher.py`の`sudo -n systemctl start/stop racecapture-app`の許可でまだ要る（手で入れたらしい）ので、SP-7-3で`racecapture-touch`と一緒に外す側へ。`router-stop-timeout.conf`は本体に入っていて、同じ中身（`TimeoutStopSec=8s`）を`EcoCapture-Web/setup-root.sh:15`がprintfでも書いているので、消さずに二重の書き方を1つにする | S（本体は不要） |
| 案-LX-14 | `EcoCapture-Web/public/`は`deploy.sh`が毎回作り直すのに追跡していて、`web/`と中身が違う。追跡をやめるか同じかを見る試験。**作るのは`index.html`・`style.css`・`map-view.js`の3つだけで、`viewer.js`は手で書いたもの（追跡を続ける）**。先にD-22を決める | S |
| 案-LX-15 | `deploy.sh`で回していない試験2本を足し、同じ`docker run`15回をループに（D-13） | S |
| 案-LX-16 | `hardware.decode()`の1行約600字の状態の文を関数に分ける | M |
| 案-LX-17 | CSVの列・ログの名前・付属ファイルの一覧を1か所で決める | M |
| 案-LX-18 | 散らばった設定値（版`0.2.0`が19か所、`127.0.0.1:8080`が9本のファイル）を定数に | S |
| 案-LX-19 | DASHの描き方（`paint`137行・`run_gui`179行）を分ける。`--snapshot`の17画面がPNGで1画素まで同じかで確かめられる | M |
| 案-LX-20 | D-10の重なりをいまは注釈と試験で押さえる | M |
| 案-LX-21 | D-11をロックの中にし、400字超の行を分ける | S |
| 案-LX-22 | `.meta.json`の更新とエラーの扱いを1つの関数に（D-9の下ごしらえ） | S |

### PCの道具（`tools/`）

| 案 | 中身 | 入れる先 | 大きさ |
|---|---|---|---|
| 案-PC-1 | 線の通過の見本データ（D-1）→ **RF-2-1で済み** | — | — |
| 案-PC-2 | 周の拾い方が4か所（`run_laps`・`lap_video`・`export_session`・`race_analysis`）で少しずつ違う。まず`lap_video`の時計の直しを`run_index.clock_correction`に（式は同じ） | PC | S→M〜L |
| 案-PC-3 | 時刻を読む関数4つ・日本時間の定義5つを標準ライブラリだけの`timeutil.py`へ | PC | S |
| 案-PC-4 | 本体でコマンドを動かす部品5通り・本体のAPIを呼ぶ部品3通りを`unoq_link`へ | PC | S〜M |
| 案-PC-5 | 本体の置き場所・APIの番地のじか書きを1か所に | PC | S |
| 案-PC-6 | 焼き込みの3つの道具（HUD・レンズ・露出）の同じ形の部分を`overlay_device.py`へ（`lens_apply`は試験を先に） | PC | M |
| 案-PC-7 | 5Bへの書き込みの鍵の式が3か所。試験がソースの文字列で比べているのをやめ、答えの決まった見本で比べる | PC | **12/13済み**（`tools/dev/parity/store_key.json`。PC・5B・スマホのページの3つとも見本と同じ） |
| 案-PC-8 | `live_bridge.py`（1,171行）の計算の部分を標準ライブラリだけの`bridge_core.py`へ。いまはwebsocketsが無いとPCで試験が読み込めない | 5B | M |
| 案-PC-9 | ピットのページのJS（時計を合わせる式が5ページ、ほか）を`pit_common.js`へ | 5B・スマホ | M |
| 案-PC-10 | EcoLoggerアプリの画面の送り方（9か所）を`api()`1つに、道具のボタンと`TOOLS`が1対1かの試験（D-15） | PC | S |
| 案-PC-11 | 使われていないコード（`collect_logs`の古いadbの関数、線の保存の2つの受け口と`course_lines`の`save_plan`・`save`。D-14も片付く）。**外の`EcoLogger-Analysis`から呼ばれていないかユーザーに確かめてから** | PC | S |
| 案-PC-12 | 依存の向きと輪を直す（共通の`unoq_link`が道具の`collect_logs`を読む、`collect_logs`↔`video_collect`の輪、`remote_command_pc`が1,404行の`video_collect`を丸ごと読む） | PC | S（**12/13に3つ目の半分**：`remote_command_pc.setup`は本体への道を引数で受け、無いときだけ`collect_core`で探す。前は`app_ops`が`video_collect.find_link`を一時的に差し替えて渡していて、RF-4-1のあと`collect_core`を直に読むとその差し替えが届かなくなる落とし穴だった）。同じ日に`collect_logs`も、本体を探すのは同じフォルダーの`unoq_link`、動画の吸い出しは`collect_core`を読むようにした（画面とHTTPの`video_collect`を読まない）。残りは`unoq_link`→`collect_logs.find_adb`の向き） |
| 案-PC-13 | **RF-3の具体案**：`tools/lib/`（`toolpath.py`・`unoq_link.py`・`timeutil.py`・`geo.py`・`paths.py`）。入口は2行に。本体のファイルは読んでよい一覧で縛って後ろへ足す。`tools/`そのものはsys.pathに入れない（同じ名前の落とし穴） | PC | L（1歩ずつS） |
| 案-PC-14 | **RF-4の具体案**：`video_collect.py`を`collect_core.py`（85-792行）と`app_server.py`（1170-1328行）に。試験の差し替え先（`vc.shutil`など）を同じコミットで直す | PC | 前半（`collect_core.py`）は**RF-4-1で済み**。`App`（約380行）と`make_server`の分けは残り |
| 案-PC-15 | 画面からの道の受け方（POSTのif/elifが24本）を表に | PC | S〜M |
| 案-PC-16 | 線の形の確かめ方4通りを`line_rules.py`へ（D-5を見本で押さえる） | PC | M |
| 案-PC-17 | 緯度経度をメートルに直す定数（111320が12か所。南北だけ110540の所は名前を付けてそのまま） | PC | S |
| 案-PC-18 | ffmpegの探し方を1つに（見つからなければNoneを返す） | PC | S |
| 案-PC-19 | `race_analysis.py`（854行）は読み込むだけで走る作り。出力の指紋の試験を作ってから`main(cfg)`に包む | PC | L |
| 案-PC-20 | 試験が無い所：`lap_passes.py`（値を消す処理）・`sd_gnss.py`・`lens_apply.py`・`vehicle_health.py`・`build_dashboard.py` | PC | 各S |
| 案-PC-21 | `sugo_setup`（役目は`setups_apply.py`へ移った）を、答えの値を見本に固めてから`archive/`へ | PC | M |
| 案-PC-22 | 小さな重複（SHA-256の関数2つ、コースの設定のフォルダーの組み立て7か所、`~/.ecologger`17か所） | PC | S |

### スマホのアプリ（`android-logger/`）

| 案 | 中身 | 大きさ |
|---|---|---|
| 案-AN-1〜4 | 共通の見本データ：サーキットの面（`circuit_dash.json`、D-2・D-3の場面を含む）・周回と線のQR（周回は**RF-2-1で済み**）・取付の向き・送信の札・合言葉のQR・Podiumの項目表。期待値はPythonが作り、Kotlinは同じJSONを読む。わざと違う所は理由つきで書く | M |
| 案-AN-5 | `SettingsActivity.kt`（635行）を節ごとのファイルに（中身の文と順番は変えずに移すだけ。エミュレーターで前後の写真を比べる） | M |
| 案-AN-6 | 設定画面の中の計算（規定時間の読み・URLの読み・距離）を純粋な関数にして試験（いま0件） | S |
| 案-AN-7 | 設定の写し出し・読み込みのキーが2か所に手書き。一致と往復の試験を置く | M |
| 案-AN-8 | `DashboardView.kt`の「何を出すか」を純粋な`EcorunTiles.kt`へ | M |
| 案-AN-9 | `Circuit.kt`は`dash_model.py`と同じ順に並んでいるのが頼りなので**分けない**。見出しの注だけ足す | S |
| 案-AN-10 | 書くだけで読まれない値、`if (…) red else red`のような同じ答えの枝、同じ初期値の重複 | S（同じ答えの枝は`DashboardView.kt:79`の1か所だけで、12/13にまとめた。動きは同じ） |
| 案-AN-11 | 重なっている小さな部品（idの計算2つ、規定時間の表示3つ、ポート8082のじか書き、回転数のバー40コマが2か所） | S |
| 案-AN-12 | ロガーからの受け取りと「ロガーに合わせる」判定（10/24の取りこぼしが起きた所）を純粋な関数にして試験 | M |
| 案-AN-13 | ほかの純粋な所の試験（`Race`の保存の往復、主→予備のサーバー、探す範囲、`CircuitFeed.parse`） | S〜M |
| 案-AN-14 | `app`と`operate`の共通のビルド設定を1か所に（署名が変わらないことを`apksigner`で確かめる） | S〜M |

### リポジトリ全体

| 案 | 中身 | ユーザーの判断 | 大きさ |
|---|---|---|---|
| 案-RP-1 | 配布zip・ドライバーを追跡から外す → **RF-1-1で済み**（Releasesへ置くかは未定） | Releases | — |
| 案-RP-2 | 履歴から消す（`git filter-repo`、packが約432→約236 MiB）。コミットの番号が変わり、資料の中の番号（約156か所）がたどれなくなる。PRの`refs/pull/*`はGitHubに頼まないと消えない。Lintarohさんは取り直しが要る | **要（force push）** | L |
| 案-RP-3 | `.claude/worktrees/`の古い作業ツリー3つ（1.78 GB、未コミットの変更0）と、リモートの`claude/*`・`ccr-*`ブランチ19本を片付ける（masterに無いコミットを持つものは1本ずつ確かめる） | 要（リモートの削除） | S |
| 案-RP-4 | 位置の入った机の上の記録 → **RF-1-0-1で済み**（履歴はRF-1-0-2） | 要 | — |
| 案-RP-5 | `other/`のDiscordの書き出し（ほかの人の投稿1,088件。中にGoogleのAPIキーの形の文字列があり、GitHubの秘密情報の検査に掛かりうる）と私的なメモを、公開から外してPCに置く。7月の移行のときは「そのまま」と決めた記録がある | **要** | S |
| 案-RP-6 | 公開の点検を自動に（10 MB以上・`EL*.BIN`・小数4桁以上の緯度経度・`PRIVATE KEY`を止める`tools/dev/public_check.py`）。GitHubのsecret scanningとpush protection（公開なら無料）を有効に | 要（設定） | S |
| 案-RP-7 | 直下のCAN調査のデータを`archive/v1_can_survey/`へ（RF-1-2）。**手順書が直下の出力の名前を書いているので、次のNCECの測定（12/19の富士が候補）のあとに** | 不要 | M |
| 案-RP-8 | 直下のCAN調査のPython一式を`tools/can_survey/`へ。手順書の43行のコマンドを書き換える。これも次の測定のあと | 不要 | M |
| 案-RP-9 | 直下のPi・ROCK 5Bのシェルスクリプトを`archive/dashcam/`・`EcoCapture/packaging/`へ（`unoq_video_check.sh`は直下に残す） | 不要 | S |
| 案-RP-10 | やめた操作メニュー → **RF-1-3で済み** | — | — |
| 案-RP-11 | 閉じた系統の分解ファイル（`task_kart_20261129_breakdown.md`。コードからの参照0）を`archive/`へ | 要（8章） | S |
| 案-RP-12 | `EcoCapture/`（Godot版）はVer.1の試験と出荷の道具がパスで頼っているので、いまは動かさない。SP-9-3でVer.1と一緒に出す | 要 | L |
| 案-RP-13 | `firmware/`の古い試験用プロジェクト（`logger_v2_bench`など7つ、ESP32の頃の4つと直下の`src/`）を`firmware/archive/`へ。`can_logger`・`can_obd_logger`はNCECのチェックリストが使うので残す。**`CLAUDE.md`の「よく使うコマンド」が組むのはPhase 1の試作の`firmware/src`で、Ver.1でもVer.2でもない** | 不要 | M |
| 案-RP-14 | `pic18f26q84_blink.X`はDefiのPIC v8のファームの本体（使っている）。名前を`firmware/sensorhub_pic_defi/`にする案（回路担当の了承のうえ）。`reference/`の重複1つを外す | 要 | S |
| 案-RP-15 | `EcoCapture-Web/ncec_can_spec.md`の古い写し → **12/13に案内だけにした** | — | — |
| 案-RP-16 | 古い案内（`README.md`の`firmware/`の表、`CLAUDE.md`のよく使うコマンド） | 不要 | **12/13済み**（表紙の`tools/`・`firmware/`・`android-logger/`の行と、`CLAUDE.md`のよく使うコマンド） |
| 案-RP-17 | `circuit/`のKiCadの控え・`tmp/`（235本、約87 MB）を今後は無視する（今あるものは回路担当の判断） | 要（回路担当） | S |
| 案-RP-18 | 他社のデータシートPDF（68本・約114 MB。同じものの重複あり）。`outputs/`のものはURLと照合値に | 要 | M |
| 案-RP-19 | 改行の決まりを`.gitattributes`に（`.cmd`21本のうち9本がLFのまま。cmd.exeで誤動作することがある） | 不要 | **12/13済み**（`*.cmd`・`*.bat`を`eol=crlf`に。作業フォルダーの6本をCRLFにした。`firmware/logger_v1/`は自分の`.gitattributes`で全部LFと決めているので、そこの3本はLFのまま） |
| 案-RP-20 | 日本語を含む`.ps1`3本（`RaceCapture-UNOQ/`）にBOMが無く、Windows PowerShell 5.1で文字化けや構文エラーの元 | 不要 | **12/13済み**（BOMを付けた。付ける前は`Configure-OilTemp.ps1`・`Open-RaceCapture.ps1`が5.1の構文の読みで1件ずつエラー、付けたあとは3本とも0） |
| 案-RP-21 | 試験の入口 → **RF-0-1で作った**（`tools/dev/run_tests.py`） | — | — |
| 案-RP-22 | GitHub Actions（公開なら無料）でRF-0-1を回す。LFSは取らない（無料枠は月1 GiB）、要るフォルダーだけ取る。最初は結果を見るだけ | 要（Actions） | M |
