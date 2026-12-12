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
