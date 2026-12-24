# 言語をまたいで同じ計算を、共通の見本で縛る（RF-2）

同じ計算が別の言語・別の場所に書いてあるとき、場面ごとの入力と答えを1つのJSONに置き、それぞれの試験が同じJSONを読んで
自分の答えが見本と同じかを確かめる。**製品のコードは見本に合わせて直さない。** 違いが見つかったら、見本のその場面に
実装ごとの期待と理由（`differs`）か、対象外（`skip`）を書く。

## ラップの線の通過（RF-2-1）

| ファイル | 中身 |
|---|---|
| `lap_crossings.json` | 見本（17場面）。座標は作りもの（緯度35.0・経度137.0の架空の点のまわり）、時刻は`base_utc_ms`からのミリ秒 |
| `make_lap_crossings.py` | 見本を作る。`lap.py`の答えを書き出し、ほかの2つの「わざと違う所」の期待を足す（`OVERRIDES`）。標準ライブラリと`lap.py`だけ（`lap.py`はpydanticが要る） |

見本を読む試験：

| 実装 | 試験 | 回し方 |
|---|---|---|
| 本体 `EcoCapture-Web/lap.py`（`LapTimer`・`line_crossing`） | `EcoCapture-Web/test_lap.py`の`LapParityTest` | `cd EcoCapture-Web && python -m unittest test_lap` |
| PCの書き出し `tools/analysis_export/export_session.py`（`gnss_from_log`→`line_crossings`・`split_laps`） | `tools/analysis_export/test_export_session.py`の`LapParityTest` | `cd tools/analysis_export && python -m unittest test_export_session` |
| スマホ `android-logger/.../LapTimer.kt` | `android-logger/app/src/test/.../LapParityTest.kt` | `cd android-logger && JAVA_HOME="/c/Program Files/Android/Android Studio/jbr" ./gradlew :app:testDebugUnitTest`（JSONは`org.json`で読む。試験だけの依存でAPKには入らない） |

見本が見つからなければ、どの試験も飛ばさずに落ちる。

### 見本の形

`fixes`は`[t_ms, lat, lon, 精度m, km/h, 向き]`（`null`は無い値）。`expect`に実装ごとの期待：

- `lap.py`：`passes_ms`（コントロールラインを数えた通過）・`count`・`laps_s`・`race_start_ms`・`lap_start_ms`・`bearing`（覚えた向き）・`pairwise_ms`（`line_crossing`を、粗い点を落とした隣どうしに当てた答え＝exportの数え方を`lap.py`の関数で）
- `export_session.py`：`crossings_exact_ms`（`line_crossings`の答え。丸めない）・`split_exact_ms`（最初から最後の通過までを本体が1周に数えたとして、`split_laps`が分けた境目）
- `LapTimer.kt`：`count`・`laps_s`・`race_start_ms`・`lap_start_ms`・`bearing`

### 直したとき

- `lap.py`の数え方を変えた：`python tools/dev/parity/make_lap_crossings.py --check`で違う場面が出る。意図どおりなら`make_lap_crossings.py`で書き直し、ほかの2つの試験も回す（そろえるか、`OVERRIDES`に違いとして書く）
- `export_session.py`か`LapTimer.kt`を変えた：その試験が落ちたら、そろえるか、`OVERRIDES`に期待と理由を書いて見本を書き直す
- 場面を足す：`cases()`に足す。exportの答え（隣どうし）が`lap.py`の通過と違うのに`OVERRIDES`に書いていなければ、作るときに止まる

### 場面

| 場面 | 確かめること |
|---|---|
| `oblique_interpolated` | 37度の線、中心から+4m・−3m・0mで3回。越えた時刻の補間 |
| `reverse_direction` | 逆向きは数えない |
| `outside_width` | 幅20mで12m横は数えない・9.5m・9.9mは数える |
| `edge_within_accuracy` | 10.3m横（精度0.5m） |
| `jitter_rearm` | 線の上のふらつき（前向きの形が50回）。幅より遠くへ離れるまで数えない |
| `gap_over_1s` / `gap_exactly_1s` | 前後の点が1.2秒・ちょうど1.000秒離れている |
| `rough_fix_between` / `rough_fixes_over_1s` | 越える直前の1点だけ粗い・1.5秒ぶん粗い |
| `shorter_than_min_lap` / `longer_than_max_lap` | 最短ラップ未満・最長ラップ超え |
| `missed_control_line` | 30秒・30秒・60秒の周 |
| `quiet_over_15min` | 20分あいた次の通過 |
| `half_millisecond` | 越えた時刻がちょうどx.5 ms |
| `point_on_the_line` | 点がちょうど線の上 |
| `geofence_learns_heading` / `geofence_long_stay` | 向きの無い線（円）で向きを覚える・円の中に65秒いる |

### わざと違う所（2026-12-13）

| 場面 | lap.py | export_session.py | LapTimer.kt | 理由 |
|---|---|---|---|---|
| `edge_within_accuracy` | 数えない | 数えない | 数える | `LapTimer.kt`は半幅に測位の精度（上限25m）を足す |
| `jitter_rearm` | 1回 | 50回とも返す（`line_crossings`）。`split_laps`は分けない（同じ） | 1回 | `line_crossings`は再武装を持たない。`split_laps`は「幅より遠くへ離れてから」を見る |
| `gap_over_1s` | 数えない | 数えない | 数える | `LapTimer.kt`は10秒までつなぐ |
| `rough_fix_between` | 数えない | 数える | 数える | `lap.py`は粗い点で前の点を捨てる。ほかは粗い点を飛ばしてつなぐ |
| `rough_fixes_over_1s` | 数えない | 数えない | 数える | よい点どうしが1.7秒。`LapTimer.kt`は10秒まで |
| `missed_control_line` | 30・30・60 | （同じ通過） | 30・30・30・30 | `LapTimer.kt`はふつうの周の1.6倍以上を見落としの k 周に等分する |
| `quiet_over_15min` | 40・1200 | （同じ通過） | 周なし・そこから始め直し | `LapTimer.kt`は15分なにも無いと前の周を練習とみて捨てる |
| `half_millisecond` | 10,050 | 10,050.5 | 10,051 | 丸め方：Pythonの`round`は偶数へ、`roundToLong`は上へ、exportは丸めない |
| `geofence_learns_heading` | 覚える | 対象外 | 同じ | exportは向きの無い線を扱わない（`bearing=None`を渡すとTypeError） |
| `geofence_long_stay` | 越えた時刻（10,050） | 対象外 | 16,600（残った点で中心に近い最初の点） | 円の中で覚える点：`lap.py`は1200、`LapTimer.kt`は600 |

`gap_exactly_1s`はどれも数える。exportは時刻を秒の小数で持つが、`fix_time`で作った時刻は1,000msの差がちょうど1.0になる
（2027-01-10の1時間ぶんを1msずつ試して、1.0を超えた所は無かった）。

時刻の丸め：`lap.py`・`LapTimer.kt`はミリ秒の整数、exportは丸めない。`export_session.py`の期待は丸めない値
（`crossings_exact_ms`、試験の許し0.01 ms）、`lap.py`の期待は丸めた値。

試験にしていない差：`split_laps`は周の両端・前の境目から5秒（`SPLIT_EDGE_S`）以内の通過を使わない（`lap.py`の最短ラップは5秒以上なので、ふつうは出ない）。
`LapTimer.kt`のスタートラインを見落としたときの扱い（`startFallback`）・`lap.py`のピット・セクターは線の通過のあとの話なので、ここでは扱わない。

## 車載画面の計算（RF-2-2）

本体のEcoCapture DASH（`RaceCapture-UNOQ/dash_model.py`）と、スマホの「サーキット」の面（`android-logger/.../Circuit.kt`、dash_model.pyの移植）。
描く側（`ecocapture_dash.py`・`CircuitView.kt`）は対象にしない。

| ファイル | 中身 |
|---|---|
| `circuit_dash.json` | 見本（41場面）。座標は作りもの（緯度35.0・経度137.0の架空の点のまわり）、時刻（`t`）は単調な秒、壁時計は`wall_utc` |
| `make_circuit_dash.py` | 見本を作る。`dash_model.py`の答えを書き出し、`Circuit.kt`の違う所の期待を足す（`OVERRIDES`。`known`は作業の前から分かっていた差か）。標準ライブラリと`dash_model.py`だけ |

見本を読む試験：

| 実装 | 試験 | 回し方 |
|---|---|---|
| 本体 `RaceCapture-UNOQ/dash_model.py` | `RaceCapture-UNOQ/test_dash_model.py`の`CircuitParityTest` | `cd RaceCapture-UNOQ && python -m unittest test_dash_model` |
| スマホ `android-logger/.../Circuit.kt` | `android-logger/app/src/test/.../CircuitParityTest.kt` | `cd android-logger && JAVA_HOME="/c/Program Files/Android/Android Studio/jbr" ./gradlew :app:testDebugUnitTest --rerun` |

Gradleは見本のJSONを試験の入力として見ていないので、**JSONだけを書き直したときは`--rerun`を付ける**（付けないと前の結果のまま「通った」になる。RF-2-1の`lap_crossings.json`も同じ）。
スマホの試験はPCのJava（JBR）の`String.format`で回る。端末のAndroidの`Formatter`もOpenJDKのものだが、端末の上では確かめていない。

### 見本の形

`kind`ごとに入力が違う。答え（`expect`の`results`）は入力の1つずつに1つ：

- `call`：関数を1回ずつ呼ぶ（`calls`）。`config`は`DEFAULTS`の名前で書いた設定の書き換え（スマホは`CircuitConfig`へ写す。写せない名前があれば落ちる）
- `steps`：状態を持つものに順に入れる（`steps`）。`alarm`は`[時刻, 悪いか, 値]`→`[出た瞬間か, 出ているか, 値, 出た時刻]`、`warning`は`[時刻, 油温, 水温, 油圧, 回転数]`→`[鳴らすか, 出ているか, 帯の並び, 点滅か]`、`lapref`は`[緯度, 経度, 周, 周の経過秒, 前周秒, ベスト秒]`→差（秒）、`pit_speed`は`[ピットで始まった周か, 周, km/h]`→色
- `model`：`DashModel.update`・`CircuitModel.update`に1こまずつ入れ、`check`の付いたこまの画面を`dash_model`の`state`の名前で比べる（`sound`は鳴らすか）。こまの`frame`は両方に共通の形（`connected`・`rec`・`lat`・`lon`・`speed`・`rpm`・`oil`・`water`・`press`・`batt`・`utc`・`video`・`send`・`lap`）で、本体の試験は`/api/telemetry`の形に、スマホの試験は`CircuitInput`に組み直す。`send`（field.pyの`send_state`の答え）は、本体の側では`podium_for_send`のpodium.pyの形に戻す
- `tone`：警告音の波形（長さ・和・絶対値の和・最大・決まった位置の値）。`defaults`：既定の設定値と定数、本体にしか無いもの（`dash_model_only`）

### 対応させた関数

| dash_model.py | Circuit.kt |
|---|---|
| `fmt_lap`・`fmt_hms`・`fmt_signed`・`parse_utc` | `CircuitFormat.lap`・`hms`・`signed`・`utc` |
| `segment_colours`・`rpm_bar` | `segmentColours`・`rpmBar` |
| `press_limit`・`batt_bad`・`sensor_light` | `pressLimit`・`battBad`・`sensorLight` |
| `send_light`（podium.pyのstatus()から） | `sendLight`（field.pyの`send_state`の答えから。field.pyの2つのつながりは`EcoCapture-Web/test_field.py`） |
| `Alarm`・`Warning`・`LapRef` | `WarnAlarm`・`Warnings`・`LapRef` |
| `DashModel.pit_speed`・`DashModel.update` | `CircuitModel.pitSpeed`・`CircuitModel.update` |
| `tone_wav` | `AlarmTone.samples` |
| `DEFAULTS`・`STOPPED_KMH`・`LR_*` | `CircuitConfig()`・`CircuitModel.STOPPED_KMH`・`LapRef.MAX`/`MATCH_M`/`EDGE_S` |

片方にしか無いもの（対象外）：`lap_now`・`DashModel.lap_clock`（今の周の時計をなめらかに進める。スマホは届いた値のまま`fmt_lap(elapsed, 1)`を出す。画面の`lap_now`は両方にあるので比べる）、`load_config`、`send_light`の`stale_s`（スマホはfield.pyが決めた結果を受ける）、`DEFAULTS`の`api`・`sound`・`send_stale_s`。スマホの`CircuitFeed.kt`（field.pyの流れを`CircuitInput`にする）と`LapRef`のファイルの読み書きも対象にしない。

### 直したとき

- `dash_model.py`を変えた：`python tools/dev/parity/make_circuit_dash.py --check`で違う場面が出る。意図どおりなら書き直し、スマホの試験も回す（そろえるか、`OVERRIDES`に違いとして書く）
- `Circuit.kt`を変えた：スマホの試験が落ちたら、そろえるか、`OVERRIDES`に期待と理由を書いて見本を書き直す。違いをそろえたら、その`OVERRIDES`を消す（本体と同じ答えの書き換えが残っていると、作るときに止まる）
- 場面を足す：`cases()`に足す。答えの番号（`OVERRIDES`の`results`の鍵）は`calls`・`steps`の順、`model`は`check`の付いたこまの順

### 場面

| 場面 | 確かめること |
|---|---|
| `fmt_lap`・`fmt_hms`・`fmt_signed` | 表示の形（切り捨て・1e-6の余裕・10秒と100秒で桁を減らす・0.005未満は0.00・0.005ちょうどは`+0.01`で色は「同じ」） |
| `parse_utc` | Z・小数・+09:00・時差なし（UTCとして）・空・壊れた値・無い月 |
| `segment_colours`・`rpm_bar`・`rpm_bar_custom`・`rpm_bar_degenerate` | コマの色の数、コマの点き方（1コマ目・全部点く手前・点滅・数字の反転）、始まり＝点滅の設定 |
| `press_limit`・`press_limit_unsorted`・`press_limit_empty` | 油圧の線（間は直線・外は平ら・1500rpm未満は見ない） |
| `batt_bad`・`sensor_light`・`send_light` | 電圧の範囲の境目、センサーの灯の6通り、送信の灯の8通り |
| `alarm_hold`・`alarm_dip` | 5秒ちょうどで出る・5秒戻って消える・読めない間は前の値・途中で戻っても消えない |
| `warning_keyoff_spike`・`warning_temps_and_press` | キーを切ったときの約1秒の油温の跳ね上がりでは出ない、水温だけでも出る、油圧は0.5秒・回転数で線が変わる、帯の並び、点滅は60秒 |
| `lapref_gap` | ベスト比：1周目を覚え、1割遅い2周目の差。線から500m・ベストが変わった・0,0は差なし |
| `pit_speed` | ピットで始まった周の速さの色、80km/hを超えたらピットを出た、次の周がまたピットで始まる |
| `tone`・`defaults` | 警告音の波形、既定値と定数 |
| `model_screen`・`model_waiting_lost_stale` | ふつうの画面、つながっていないこま、スタート待ち・0,0・時刻なし（壁時計）・2秒を超えて古い |
| `model_pit_stop`・`model_sector_and_note` | PIT IN・PIT OUT・前周がピット、セクターの差（セクター0は出さない）と前周の差 |
| `model_temperature_hold` | 油温125℃：4.5秒では出ない・5秒で帯と音・5秒戻って消える |
| `model_video`・`model_sensor_light`・`model_gap_to_best` | 録画の灯、センサーの灯の移り変わり、ベスト比の表示・色・棒の長さ |
| 下の「違う所」の場面 | それぞれの違い |

### 違う所（2026-12-13）

| 場面 | dash_model.py | Circuit.kt | 理由 | 既知か |
|---|---|---|---|---|
| `fmt_signed_half` | `+0.12`・`+0.62`・`+12.2`・`+122`・`+0.01`（0.015）・`+1.00`・`+2.67`・`+9.99`（9.995） | `+0.13`・`+0.63`・`+12.3`・`+123`・`+0.02`・`+1.01`・`+2.68`・`+10.00` | 丸め方：Pythonは2進の値そのものを、ちょうど半分なら偶数へ。Javaの`Formatter`は最短の10進にしてから半分を上へ。**ちょうど半分でなくても（0.015＝0.01499…）分かれる** | 半分は既知、半分の近くは新しい |
| `pit_speed_half`・`model_round_speed_rpm` | 60.5km/hは`60`で黄、7500.5rpmは`7500`、62.5は`62` | `61`で赤、`7501`、`63` | `round`（偶数へ）と`Math.round`（上へ）。ちょうど半分のときだけ | 既知 |
| `model_warn_value_half` | 油温122.5℃は`122`、油圧84.5kPaは`84` | `123`・`85` | 帯の値の`{:.0f}`と`"%.0f"`（上と同じ） | 既知 |
| `model_batt_value` | 12.25Vは`12.2V`、12.35Vは`12.3V`、13.85Vは`13.8V` | `12.3V`・`12.4V`・`13.9V` | 電圧の灯の`{:.1f}`と`"%.1f"`。12.35・13.85は2進では半分の少し下 | 新しい |
| `segment_colours_half` | 15・35・55コマで黄4・10・16 | 黄5・11・17（赤が1つ減る） | 黄の数 n×0.3 がちょうどx.5（`round`と`Math.round`）。既定の40コマでは出ない | 新しい |
| `segment_colours_below_3` | 1・2コマは`gy`（2コマ） | `gyr`（3にしてから分ける） | 3にするのが本体は呼ぶ側（`rpm_segments`）、スマホは関数の中。画面では出ない | 新しい |
| `press_limit_duplicate_rpm` | 同じ回転数の点は油圧の小さい順に並べる（1800rpmで100） | 書いた順のまま（200） | 並べ方（組で並べる・回転数だけで並べる）。同じ回転数の点を2つ書いた設定でだけ。スマホは油圧の線を設定できない | 新しい |
| `parse_utc_forms` | 日付と時刻の間が空白、日付だけ（0時）も読む | 読めない（時計は壁時計になる） | `fromisoformat`と`OffsetDateTime.parse`の受ける形。EcoCaptureはいつもTとZの形なので実際には出ない | 新しい |
| `model_send_not_connected` | 本体（STM32）がつながっていないこまでも送信の灯を出す（`送信中`など） | `送信 --`（色なし） | スマホは`live`のときだけ`send`を読む（`sendLight(if (live) f?.send else null)`） | 新しい |
| `model_video_negative` | 残り-5.5分は`録画 -1:55` | `録画 0:-5` | `//`・`%`は下へ、Kotlinの`/`・`%`は0へ。`minutes_left`は負にならないので実際には出ない | 新しい |

試験にしていない差・食い違い：

- 今の周の時計：本体は`lap_clock`で、届く値の合間も自分で進め、届いた値で少しずつ寄せる。スマホは届いた値のまま（上の「対象外」）
- 温度の警告は両方とも5秒続いたら出る（`DEFAULTS`の`hold_on_s`、`CircuitConfig.holdOnS`、見本の`defaults`）。スマホの設定の画面の文（`SettingsActivity.kt`の「温度は1秒・油圧は0.5秒続けたら出て」）だけが古い。直していない
- 電圧の値の出どころ：本体は`values`の`BatteryVolt`だけを読む。スマホへは`field.py`の`dash_frame`が`pick('BatteryVolt')`（CANの信号を先に）で渡す。いまは`BatteryVolt`を`values`にだけ入れる（`hardware.py`）ので同じになる。CANの信号に同じ名前を足すと分かれる。field.pyの話なのでここでは試していない

## 取付の向き（RF-2-3）

センサーの軸を車の前後・左右・上下へ直す計算。本体の`EcoCapture-Web/imu_mount.py`（`ImuMount`）と、スマホの`android-logger/.../Mount.kt`（`Mount`）。

| ファイル | 中身 |
|---|---|
| `imu_mount.json` | 見本（27場面）。場所・座標は入っていない（加速度・ジャイロ・速さ・向き・時刻だけ） |
| `make_imu_mount.py` | 見本を作る。`imu_mount.py`の答えを書き出し、`Mount.kt`の違う所の期待を足す（`overrides()`。`known`は作業の前から分かっていた差か、`real`は実際に起こりうるか）。標準ライブラリと`imu_mount.py`だけ |

見本を読む試験：

| 実装 | 試験 | 回し方 |
|---|---|---|
| 本体 `EcoCapture-Web/imu_mount.py` | `EcoCapture-Web/test_imu_mount.py`の`MountParityTest`（下の節のとおり、リポジトリの外では飛ばす） | `cd EcoCapture-Web && python -m unittest test_imu_mount` |
| スマホ `android-logger/.../Mount.kt` | `android-logger/app/src/test/.../MountParityTest.kt` | `cd android-logger && JAVA_HOME="/c/Program Files/Android/Android Studio/jbr" ./gradlew :app:testDebugUnitTest --rerun` |

小数は`|答え−期待| ≤ 1e-9×max(1, |期待|)`で比べる（見本の`tolerance`）。`imu_mount.py`は100Hzの行を10ずつ平均し、Pythonの`sum`は誤差を補って足すので、`Mount.kt`とは最後の桁が少し違う。

### 見本の形

- `call`：形の関数を1回ずつ呼ぶ（`calls`の`[関数, 引数...]`。`dot`・`norm`・`unit`・`cross`・`horizontal`・`angle_deg`）
- `mount`：新しい`ImuMount()`・`Mount()`に`ops`を順に入れる。`["row", 加速度, ジャイロ, km/h, n]`は0.1秒の行をn回（本体は同じ値の100Hzの行を10×n回`add`、スマホは`onRow`をn回）、`["fix", ms, m/s, 向き]`は`on_fix`・`onFix`、`["level"]`は`level_now`・`calibrateNow`（答えは受けたか）、`["clear"]`、`["check", [加速度...]]`はその時の`up`・`manual`・`moved`・`forward_weight`・`learned`・`forward`と、加速度ごとの`vehicle`、`["public"]`は本体の`public()`の角度（本体だけ）
- 上下のGは全部の場面で違う（`systematic.vertical`）：本体は測った重力`g`を引いて止まっていると0、スマホは引かずに約1。スマホの期待は本体の答えに`g/G`を足して作る。`g`は本体の答えにだけある

### 対応させた関数

| imu_mount.py | Mount.kt |
|---|---|
| `dot`・`norm`・`unit`・`cross`・`horizontal`・`angle_deg` | `Mount.dot`・`norm`・`unit`・`cross`・`horizontal`・`angleDeg` |
| `ImuMount.add`（100Hzの行。10行で0.1秒） | `Mount.onRow`（0.1秒の行） |
| `ImuMount.on_fix` | `Mount.onFix` |
| `ImuMount.level_now`・`clear` | `Mount.calibrateNow`・`clearCalibration` |
| `up`・`manual`・`moved`・`forward_weight`・`forward_learned`・`forward()`・`vehicle()` | `up`・`manual`・`moved`・`forwardWeight`・`forwardLearned`・`forward()`・`vehicle()` |

片方にしか無いもの（対象外）：本体の`g`（上の`systematic`）、`public()`の文と角度（場面`public_*`はスマホは`skip`。スマホの画面の文は`Imu.kt`の`describe()`で、角度は「画面の向き（−Z）から」の符号の無い`forwardOffsetDeg()`を`"%.0f"`で出す。基準の軸が違うので比べない）、起動ごとの扱い（`new_mounting`・`fresh`・`FORWARD_KEEP`）・保存のファイル・`on_pvt`・出力の低域フィルター（`LowPass`。比べるのはフィルター前の`vehicle()`）。スマホの`twoWheel`（二輪は走りながら1Gを取る）、`null`の行、`save`・`load`の9個の数、`forwardOffsetDeg`。

### 直したとき

- `imu_mount.py`を変えた：`python tools/dev/parity/make_imu_mount.py --check`で違う場面が出る。意図どおりなら書き直し、スマホの試験も回す（そろえるか、`overrides()`に違いとして書く）
- `Mount.kt`を変えた：スマホの試験が落ちたら、そろえるか、`overrides()`に期待と理由を書いて見本を書き直す。そろえたらその書き換えを消す（本体と同じ答えの書き換えが残っていると、作るときに止まる）
- 場面を足す：`cases()`に足す。答えの番号は`level`・`check`・`public`の順。覚える前の前方の仮定が違う（下の表）ので、条件だけを試す場面は横倒し（Xが上）にすると、仮定が両方とも−Zになって違いが条件だけに出る
- 画面の角度の丸めの場面（`public_*`）の入力は、丸める前の値がちょうど45.25°などになるものを探して書いた。作るときにちょうどの値かを確かめ、違えば止まる

### 場面

| 場面 | 確かめること |
|---|---|
| `helpers_angle`・`helpers_vectors`・`helpers_unit_zero` | 形の関数（acosの端を丸めて出さない、長さ0） |
| `flat_auto_level`・`side_mount`・`nearly_side_80`・`upside_down`・`tilted_40` | 水平・横倒し・Zから80°（Xの水平の成分が0.3未満）・逆さ・40°傾き。2秒で1G、覚える前の前方と車の軸のG |
| `still_conditions`・`steady_limits`・`shaky_then_steady` | 止まっている、の条件（ちょうど1 km/h・2°/sは取らない）、ゆれ（±0.09は断り±0.07は取る）・重力の大きさ（10.5は断り10.3は取る）、ゆれが収まったあと取る時 |
| `blend_and_remount` | 前方を覚えたあと、2°違う停車は混ぜ、15°違う停車は付け直し |
| `manual_level`・`manual_level_refused`・`manual_level_after_learning`・`clear`・`clear_then_level` | 手で取る1G（固定・moved・断る3通り・前方を覚えたあと）、校正を消す |
| `forward_1hz`・`forward_oblique`・`forward_10hz` | 前方を走って覚える（90°回して付けた、斜め、点が0.1秒おき） |
| `turn_4deg_per_s`・`turn_20deg_per_s`・`fix_limits`・`no_level_no_learning`・`gnss_week_rollover` | 覚える組の条件：ちょうど4°/s（0°をまたぐ）、2 m/sちょうど、0.29と、小数で0.3より少し小さい`2.59−2.29`、1.6秒ちょうど・1.7秒、向きなし、行が0.4秒・0.5秒、測位が切れた、1Gの前、週の終わり |
| `public_tilt_rounding`・`public_offset_rounding` | 本体の画面の傾き（小数1けた）：ちょうど45.25°→45.2、45.75°→45.8、2進で半分の少し下の40.15°→40.1、少し上の40.35°→40.4。X軸からの角度（整数）：ちょうど±0.5°→0。Pythonの`round`は偶数へ（スマホは対象外） |

### 違う所（2026-12-13）

| 場面 | imu_mount.py | Mount.kt | 理由 | 既知か | 起こりうるか |
|---|---|---|---|---|---|
| 全部（`systematic.vertical`） | 上下のGは止まっていると0 | 約1 | 本体は測った重力を引く、スマホは引かない（両方の注釈に書いてある） | 既知 | いつも |
| `flat_auto_level`・`upside_down`・`tilted_40`・`blend_and_remount` | 覚える前の前方は+X（水平の成分が0.3未満なら−Z） | −Z（0.3未満なら+Y）。水平・逆さでは+Y、40°傾きでは(0, cos40°, −sin40°) | 付け方の決まりが違う：BNO055の+Xを前に付ける・画面が運転手を向く（両方の注釈にある） | 既知 | いつも（覚えるまで） |
| `forward_10hz` | 0.95秒たつまで足して約1秒の組にし、覚える | 点ごとに組にするので0.1秒おきの点では覚えない | 本体は10Hzの受信機に合わせた（`FIX_MS`） | 既知 | スマホの位置は1秒おきなので出ない |
| `shaky_then_steady` | ゆれて取れないと数え直し、2秒後（40行目）に取る | 次の行から毎行試し、25行目に取る | `steadyMean() ?: return`が`stillRows = 0`より前 | 新しい | 停車の直後に出る（1.5秒の遅れだけ） |
| `manual_level_after_learning` | 手で取る1Gが前と10°超え違うと前方を忘れる | 前方の和を残し、新しい上に対する水平の成分を前にし続ける | `calibrateNow`は前方を消さない | 新しい | 付け直してから「1Gを取る」を押すと出る |
| `clear_then_level` | 消すと直前の2秒の行も捨て、すぐの「1Gを取る」は断る | 行を残すので、消す前の2秒で取る | `clear`は`restart`も呼ぶ、`clearCalibration`は1Gと前方だけ | 新しい | 出る（害は小さい） |
| `gnss_week_rollover` | iTOWの週の終わりをまたいでも1秒 | 差が負なので使わない | 本体はiTOW、スマホはUTCのミリ秒 | 新しい | 出ない（スマホの時刻は戻らない） |
| `helpers_unit_zero` | ZeroDivisionError | NaNが3つ | 割り算の違い | 新しい | 出ない（呼ぶ前に長さを見る） |

試験にしていない差：`Mount.kt`の`onRow`はジャイロが`null`でも止まっているとみる（本体はジャイロをいつも受ける）。`onFix`で向きが`NaN`の点は、スマホは断り、本体は`NaN`のまま比べて通してしまう（本体の向きはUBXの整数から作るので`NaN`にならない）。スマホの画面の角度（`Imu.kt`の`"%.0f"`）は上へ丸めるが、本体と基準の軸が違うので比べていない。

## 5Bの線の置き場へ書く鍵と署名（案-PC-7）

同じ式が3か所にある（PCの`tools/video_collect/course_sync.py`、5Bの`tools/home_telemetry/live_bridge.py`、スマホの操作のページ`tools/home_telemetry/home.html`）。鍵＝HMAC-SHA256(合言葉, `ecologger-5b-store`)、署名＝HMAC-SHA256(鍵, `{t}|{kind}|{text}`)。前はPCの試験が5Bのソースの文字を並べて見ていたのを、答えの決まった見本に変えた。

| ファイル | 中身 |
|---|---|
| `store_key.json` | 見本（作りものの合言葉3つ×電文4つ）。日本語・引用符・改行を含む電文も入れた |
| `make_store_key.py` | 見本を作る。実装を読まず、標準ライブラリの`hmac`だけで期待を作る |

| 実装 | 試験 | 回し方 |
|---|---|---|
| PC `course_sync.py`と5B `live_bridge.py` | `tools/video_collect/test_course_sync.py`の`test_key_and_signature_match_the_server`（`live_bridge.py`はwebsocketsが要るので、`store_key`・`store_sig`の定義だけを抜き出して動かす） | `cd tools/video_collect && python -m unittest test_course_sync` |
| スマホのページ `home.html`（`hmacHex`、ブラウザのWebCrypto） | `tools/home_telemetry/test_store_key.cjs`（Nodeの同じWebCryptoで動かす） | `node tools/home_telemetry/test_store_key.cjs` |

## 惰性の計算（ER-11-21・ER-8-11、2026-12-24）

四輪の「やめる速度・再加速する速度」と平均速度の計算が、ピット（`tools/home_telemetry/glide.py`）とアプリ（`Glide.kt`）にある。わざと違う所は無い。

| ファイル | 中身 |
|---|---|
| `glide.json` | 見本（速度ごとの表、1往復10場面、再加速の速度9場面。表の外・答えの無い組も入れた） |
| `make_glide.py` | 見本を作る。答えは`glide.py`が出す（`glide.py`の答えは`test_glide.py`が手で計算できる表で別に確かめる）。`--check`で同じかを見る |

| 実装 | 試験 | 回し方 |
|---|---|---|
| ピット `glide.py` | `tools/home_telemetry/test_glide.py`の`ParityTest` | `cd tools/home_telemetry && python -m unittest test_glide` |
| アプリ `Glide.kt` | `GlideParityTest.kt` | `python tools/dev/run_tests.py --only android` |

表を作り直したら、`glide.py`の`MAJESTA`と`Glide.kt`の`MAJESTA`を両方直し、見本を書き直す。

## 本体の更新で回る試験に足すとき（2026-12-13）

`EcoCapture-Web/deploy.sh`（本体の更新）と`tools/sugo_setup`は、Pythonの試験ファイルだけを本体へ写して回す。そこには`tools/dev/parity/`が無いので、見本を読む試験クラスには`@unittest.skipUnless((REPO / 'ARCHITECTURE.md').is_file(), ...)`を付けて、リポジトリの外では飛ばす（`test_lap.py`・`test_dash_model.py`のとおり）。リポジトリの中で見本が無いときは飛ばさず落とす。
