# 道具の案内（tools/）

道具ごとの説明。`CLAUDE.md`の「ファイル構成」にあった文面を2026-11-13にここへ移した（文面はそのまま）。
**道具を足した・入口や置き場所を変えたときは、ここを直す。** 資料の説明は`docs/README.md`、道具をこの先どうまとめるかは`SPEC.md` 8章。
PCの道具が使うPythonの外部パッケージの一覧は`tools/requirements.txt`（入れ方は`python -m pip install -r tools/requirements.txt`、前提は`docs/design/pc_app_requirements.md`）。

## 使う人から見えるアプリは4つ（2026-12-03、`SPEC.md` 7-7・7-8、SP-14）

| 機器 | アプリ | 役 | 中身 |
|---|---|---|---|
| PC | **EcoLogger**（デスクトップのアイコン） | ロガーの世話：いまの様子（コースを替える・ラップを0周に戻す・スマホで直した線を本体へ入れる）・回収・ピットの画面・設定 | `video_collect/`（`ecologger_window.py`・`EcoLogger-App.cmd`）。保存してある線を5Bと合わせるのも裏でここ（`course_sync.py`） |
| PC | **EcoLogger Analysis**（デスクトップのアイコン） | 準備と見返し：走行を見る・線を直す・「本体へ入れる…」（EcoLoggerに頼む） | 別のリポジトリ（`../EcoLogger-Analysis`）。開き方は`video_collect/analysis_open.py` |
| スマホ | **EcoLogger DASH** | 車の中の画面：エコランの面と、本体のモニターのDASHと同じサーキットの面 | `android-logger/`（Androidアプリ） |
| スマホ | **EcoLogger 操作**（Androidのアプリ。iPhoneはページをホーム画面に置く） | ピットと現地：いまの要点・周回表・地図・G-G、ラップを0周に戻す・コースを替える・線を作る・直す（LTE、4桁で確かめる） | 中身は`home_telemetry/home.html`（5Bの`live_bridge.py`が出す）。Androidのアプリ`android-logger/operate/`はそれを中で開く殻（初めにPCのEcoLoggerの合言葉のQRを読む。2026-12-04、SP-16） |

- 本体とつなぐのはPCのEcoLoggerとスマホのEcoLogger 操作だけ。線を直す・走行を見るは1か所ずつ（線はAnalysisか操作アプリ、走行はAnalysis）。
- 保存してある線（コースの設定）は5Bの1か所。`setups/courses/*.json`はEcoLoggerが2分ごとに合わせる写しで、手で直したら次に合わせるときに5Bへ上がる（両方で直したら5Bを取り、PCの分は`~/.ecologger/course_backups/`へ控える）。
- 操作メニュー（`ecologger_menu/`）・`setups_apply.py`での線の入れ替え・`Collect-Video.cmd`の単独の窓は古い入口。手順書には書かない。

## フォルダーの一覧

| フォルダー | 中身 |
|---|---|
| `ecologger_menu/` | PCの操作メニュー（**2026-12-03にやめた**。役目はEcoLoggerアプリへ移した。コードは古い入口として残してある）。下に説明 |
| `video_collect/`・`collect_logs/` | 走行ログ・動画の回収。下に説明。**本体とのつなぎ方の共通の部品`collect_logs/unoq_link.py`**（USB → テザリングを自分で探し、つながらない理由と直し方を返す。本体につなぐ道具を足すときはこれを使う）もここ |
| `race_analysis/` | 大会後の走行解析。下に説明 |
| `lap_video/` | 1周だけの動画・切り抜き。下に説明 |
| `sugo_setup/` | Ver.2をSUGO用の設定へ切り替える道具、DASHの確かめ（`dash_check.py`）。説明は`docs/README.md`の`sugo_day_manual_20261108.html`の項目 |
| `setups/` | **車の設定とコースの設定**（`vehicles/*.json`・`courses/*.json`）と、形を確かめる・本体や控えと比べる道具`setups.py`（読むだけ）、違う所だけを本体へ入れる道具`setups_apply.py`（既定は確かめるだけ。本体で使うのは展示のあと。**線を入れるのは2026-12-03からEcoLogger・EcoLogger 操作の役**で、これは開発用）。`courses/`は5Bの線の置き場の写し（上の節）。SP-4 |
| `remote_command/` | ピットからLTEで決まった命令を送る（PC側）。本体側は`EcoCapture-Web/remote_command.py`。スマホへ合言葉を渡すQRは`Phone-Key.cmd`（`phone_key.py`、QRの絵は`qr.py`）。合言葉の作り直しは`setup --new` |
| `video_hud/`・`lens_view/`・`video_exposure/` | 焼き込みの計器・レンズの補正・露出の設定をPCから見る・送る。説明は`unoq_video_check_procedure.md` 5-14・5-19・5-21 |
| `unoq_overlay_enc/` | **本体の録画のソフト**（走行映像への計器の焼き込み）。本体へ入れるスクリプトがこの場所を見ているので動かさない |
| `home_telemetry/` | 自宅のサーバーに入れるもの（LTEの値の受け取り・ピットのページ・スマホの操作アプリ「EcoLogger 操作」・保存してある線の置き場）。`deploy/`の説明は`server_deploy_grafana_x86.md` |
| `vehicle_health/` | **車の部品の具合を、記録に残っている車載CANから見る**（2026-11-17）。下に説明 |
| `analysis_export/` | 走行記録を解析アプリ（別リポジトリ`ecologger-analysis`）用の形式「ecorun」に書き出す。下に説明 |
| `dev/` | 開発・調べもの用：`race_replay`（エミュレーターでの走行の再生）・`podium_replay`・`unoq_spi_sd_test`（E-6の試験）・`lte_antenna`（電波の記録。EcoLoggerアプリの「設定」→「道具」から呼ぶ）・`can1_loss`（車載CANの取りこぼしを数える）・`phone_lap_study`（スマホの1Hzの周のタイムの正しさを測る。SP-7-7）・`lte_reconnect`（LTEのつなぎ直しを本体へ入れる・戻す・わざと切って秒数を測る。TS-2-2）・`dash_demo`（車載画面の停車中のデモで流す周を作る。TS-5-4） |

通話の道具（`voice_gate`・`discord_bridge`）は`archive/voice/`、エコランの記録表は`ecorun/record_sheet/`へ移した（2026-11-13）。

## 道具ごとの説明

- `tools/ecologger_menu/`：**Ver.2の操作メニュー（2026-12-03、SP-14-2でやめた。デスクトップのアイコンは`%USERPROFILE%\.ecologger\old_shortcuts\`へ移した。役目はEcoLoggerアプリの「いまの様子」「設定」へ移した。以下はやめる前の説明）**（デスクトップの「EcoLogger Ver.2」、作り直しは`Make-Shortcut.cmd`）。本体の状態を30秒ごとに表示し、窓にはふだん使うもの（回収・HDMIの画面の切り替え・ラップのリセット・LTEで状態を聞く）だけを出す。HUD・レンズ・露出・電波・LTEのほかの命令は「設定・調べもの（ふだんは触らない）…」で開く別の窓（2026-11-11）。つなぎ方はUSBのadb→テザリングのssh。つながらないときの記録は`%USERPROFILE%\.ecologger\ecologger_menu.log`（PC側の合言葉・前回のIPも同じ場所。**`%LOCALAPPDATA%`はClaudeのアプリから動かしたときだけ`Packages\Claude_*\LocalCache\Local`へ振り替えられ、ショートカットから開いた道具と食い違うので使わない**。adbもその振り替え先にある）。**新しい`.cmd`を作ったらここの`TOOL_GROUPS`（設定・調べものの窓）にも足す。ふだんの窓へは足さない**。「LTEで」のボタンは`tools/remote_command/remote_command_pc.py`（ピットからLTE経由で決まった命令を送る。本体側は`EcoCapture-Web/remote_command.py`、合言葉はPCと本体にだけ置きリポジトリに入れない）
- **デスクトップの「EcoLogger」と「EcoLogger Analysis」**（2026-12-03、SP-14-1・14-3。置き直しは`tools/video_collect/Make-Desktop-Icons.cmd`＝`desktop_icons.py`、EcoLoggerアプリの「設定」→「道具」にもある）：「EcoLogger」は下のEcoLoggerアプリ（いまの様子・回収・ピットの画面・設定）を、ブラウザのタブでなく**専用の窓**で開く（`ecologger_window.py`を pythonw で。黒い窓は出さない）。窓は解析アプリと同じ pywebview（BSD。このPCのPythonへ`pip install --user pywebview`）と WebView2。もうEcoLoggerアプリが動いていればその画面を窓で開き（閉じても止めない）、動いていなければ窓の中で動かして閉じたら止める（回収などの途中なら閉じる前に聞く）。この窓がもう開いていれば2つ目は作らず前に出す（`%USERPROFILE%\.ecologger\window.json`）。pywebviewかWebView2が無ければ、今までどおり黒い窓つきでブラウザに開く。「EcoLogger Analysis」は解析アプリを走行なしで開く（場所は`analysis_open.find_app`と同じ順）。アイコンの絵は`icons/`（`make_icons.py`、図形だけで描いた）。操作メニューの「EcoLogger Ver.2」は、置き直すたびに`%USERPROFILE%\.ecologger\old_shortcuts\`へ移す（SP-14-2でやめた）
- `tools/video_collect/EcoLogger-App.cmd`：**PCの新しいアプリ（作りかけ、SP-3）**。**2026-12-03（SP-14-2）に段を4つ（いまの様子・回収・ピットの画面・設定）へ組み直した**：「コースと線」の中身は「いまの様子」の下へ、「走行を見る」の一覧は「回収」の下へ移し、「ピットの画面」（`pit_links.py`：自宅のサーバーの表紙・地図・周回表・G-G・時計・GrafanaをPCのブラウザーで開く。アドレスはPCの合言葉のファイルの中継のURLから作る）を足した。**2026-12-03（SP-14-4）に線の引き直しを外した**（線を直すのは解析アプリだけ。「いまの様子」には線の図と「この設定の線を、そのまま本体へ入れる（コースを替える）」、解析アプリを開く「線を直す」だけ。解析アプリの「本体へ入れる…」はこのアプリの`/api/op/line_plan`・`line_set`・`car_here`を呼ぶ。専用の窓は開くたびに起こし方を`~/.ecologger/ecologger_app.json`へ書き、解析アプリはそれで起こす）。**同日（SP-14-5）「回収」の下の一覧を畳んだ**（各行は「解析で見る」「＋動画」。周の表・周の動画を残す・レポートの下書きは「なども出す」の中）。「回収する」の最後に最近7日の走行を解析用に書き出し（`App.export_new`・`analysis_open.auto_targets`）、走行の一覧を`~/.ecologger/logger_runs.json`へ書く（解析アプリの「ロガーの走行」が読む）。以下の段の名前は組み直す前のもの。下の回収アプリに「設定」の段（`settings_ops.py`・`settings.js`：焼き込みの計器・レンズ・露出・音を見る・変える・前へ戻す）、「コースと線」の段（`course_lines.py`・`course_lines.js`：航空写真の上の線の図と引き直し、本体へ入れる・PCのコースの設定`tools/setups/courses/`へ保存する）、「走行を見る」の段（`run_index.py`：回収した走行を走った日ごとに並べ、同じ時刻の動画を結ぶ索引）、「いまの様子」の段と操作（`app_ops.py`：ラップ・LTEの命令・合言葉・QR）を足したもの（`now_status.py`。ロガーが無くても開き、つなぐと自分で切り替わる）。本体なしで画面を見る道具は`dev_app.py`
- `tools/video_collect/Collect-Video.cmd`：**走行ログ・動画の回収アプリ**（回収の入口はこれ1つ。`tools/collect_logs/Collect-Logs.cmd`も引数なしならこの画面を開く。メニューのボタンは「走行ログ・動画を回収」）。**「回収する」ボタン1つで、本体の走行記録（eMMC）・本体の動画（USBのときだけ）・PCに挿したSDカードを、まだPCに無いものだけ取り、どれも消さない**（`collect_everything`。手順は「USBでつないで回収する→電源を切ってSDを抜き、カードリーダーへ挿してもう一度回収する」の2段、`unoq_video_check_procedure.md` 5-28）。走行記録とSDは`drive_logs/<日付>/runNN_<時刻>/`。下の細かい操作は画面の「詳しい操作」に畳んである。ネット不要（USB直結のadb、予備にテザリングのssh）。走行ごとの一覧・あと何分録れるか・吸い出し（本体とPCのSHA-256を比べて本体に回収済みの印）・本体から消す（印のあるものだけ）・保護・1本につなげる・控え。保存先は`drive_logs/v2_video/<走行>/`。`Collect-Logs.cmd`の動画の回収も同じ処理。**シールドのSDカード**（PCのカードリーダー）の確かめる・回収・空にする・フォーマットもここ（`sd_card.py`）。SDの回収済みは中身で見る（`drive_logs/v2_sd_index.json`）
- `tools/race_analysis/`：**大会後の走行解析**（SG-5-3）。`race_analysis.py <設定.json>`が本体のCSVと5BのLTEの記録の写しから、周・セクター・油温・油圧×G・水温の照合・燃料・周の比較（道のり）・コーナー・ギア・タイヤの滑り（車体の横滑り角＝GyroZの積分とGNSSの進む向きの差、後輪の空転、前輪のロックぎみ）・ロガーの採点を出す。**ログの`Yaw`の列は車の向きではなくGNSSの進む向き**なので、車の向きが要るときは`GyroZ`から出す。大会ごとの決めごと（ライン・決勝の周・スティント・ピット・出来事の周）は設定ファイル（例`sugo_20261108.json`）、出来事の周の下調べは`lap_survey.py`。**11/9より前の本体の記録はGNSSの位置が1秒に約6回しか変わらない**ので、回収したシールドのSDがあれば設定に`sd_dir`を書いてSDの解（10Hz全部）で置き換える（`sd_gnss.py`、例`sugo_20261108_sd.json`）。出力は位置を含むので`drive_logs/<日付>/analysis/`。レポートのページ（Claudeのダッシュボード）の本体は`report_page.html`
  - 設定ファイルの決めごとのうち、決勝の周・ピットの周・スティント・遅い周の候補は、`tools/video_collect/report_draft.py`が周の表から案を出す（2026-11-14。まだ部品だけで、アプリの画面には載せていない）
  - その案を見て直して保存する画面は、PCのアプリの「走行を見る」→「レポートの下書き」（`report_ops.py`・`report.js`。保存先は`drive_logs/reports/`）
  - 保存したあと、同じ画面の「保存した決めごとで解析を流す」で、この解析を流せる（2026-11-14。出力は`drive_logs/reports/<走行のid>/`）。予選の走行（`quali_csv`・`quali_laps`）とLTEの記録（`lte_dir`）は、設定に無ければその項目が出ないだけ
  - 流した結果は、同じ画面の「結果を見る」で数字とグラフになる（`analysis_view.js`。外のライブラリなし）。`report_page.html`（Claudeのダッシュボード用）はSUGO 11/8 の文章つきで、別物
- `tools/analysis_export/`：**走行記録を解析アプリ用の形式「ecorun」に書き出す**（SP-10-2、2026-11-14）。`export_session.py <走行記録のCSV> [--laps 31-33] [--sd <SDのフォルダー>] [--video]`。形式の文書は解析アプリのリポジトリ（GitHub `ntakao2006-web/ecologger-analysis`）の`docs/format.md`で、**ロガーと解析アプリの境目はこの形式だけ**。出すのは物理量の値（`.meta.json`の単位つき）・本体が出した周とセクターのタイム・測位の解（受信機が解を出した時刻に置く。`--sd`ならSDの10Hz全部）・動画（キーフレームで切ったMP4と、動画の秒と時刻の対応表）・コースの線。**CANのIDや式・線の判断の中身は出さない**。時刻は本体の時計を測位の時計で直したもの（行ごとに前後約10秒の中央値）。出力は位置を含むので`drive_logs/sessions/<コース>_<日付>_<周>.ecorun/`。`--sd`は何度でも書け、その時間の測位が本体の記録の半分以上あるSDを前から順に使う（無ければ本体の記録のまま。SUGO 11/8 の解は 11/11 に回収したSDにあった）
  - EcoLoggerアプリの「走行を見る」の**「解析で開く」「＋動画」**（`tools/video_collect/analysis_open.py`、SP-10-8、2026-11-15）：その走行を`drive_logs/sessions/<走行のid>[_video].ecorun/`へ書き出し（走行記録より新しく、入っているコースの線が今の`tools/setups/courses/`と同じ書き出しがあれば飛ばす。線が違えば書き出し直す〈2026-12-04〉。SDはその走行のフォルダー、その日以後に回収したものの順に渡す）、解析アプリを起こして渡す。解析アプリが開いていれば、その窓で開いて前に出る。解析アプリは、環境変数`ECOLOGGER_ANALYSIS`→`%USERPROFILE%\.ecologger\analysis_app.txt`（1行目に exe かフォルダー）→`%USERPROFILE%\.ecologger\EcoLogger-Analysis\`（配る zip を広げた所。zip は解析アプリのリポジトリの Releases、v0.1.0 から）→このリポジトリの隣の`EcoLogger-Analysis\`（`.venv`があればソースで）の順に探す。動画つきは1分で約76MB写すので、1GBを超えると先に聞き、PCの空きが足りなければ断る。解析アプリを起こすとき、`%USERPROFILE%\.ecologger\courses_dir.txt`にこのリポジトリのコースの設定のフォルダーを書く（解析アプリが線を読み・書き戻すため。SP-10-45）
- `tools/vehicle_health/vehicle_health.py`：**記録に残っている車載CAN（CAN1）から、NCECの部品の具合を見る**（2026-11-17）。OBDを問い合わせていない記録でも、車が送っている値（`docs/design/ncec_can_spec.md`）で見られる。`idle`（暖機後の停車のアイドル：回転数・計算負荷・スロットル・エアコン。計算負荷からMAFの読みを見積もる。OBDの答えがあればMAFそのもの）、`timing`（全開の点火時期を回転ごとに。下がった所はクラッチの前後を出す）、`wheels`（車輪速センサー4つ：途切れ・1輪だけの跳び・まっすぐ走るときの比）、`throttle`（電子スロットル：ペダルを止めている間の揺れ・ついてくる速さ・2,000〜3,500 rpmでのペダルとの関係）。入力は本体の`<CSV>.can.jsonl`・`sd_decode.py`の`.can.jsonl`・9月の調査のCSV（`ncec_run1.csv`など）。フォルダーを渡すと中の`*.can.jsonl`を全部。位置は出さない。**良い・悪いの判断（WSMの基準・新品か旧品か）は車両のリポジトリ（ncec-roadster）の`maintenance/reliability-plan.md`**（2-3・3-3b・3-3c・3-3d）に書く
- `tools/lap_video/`：**走行映像から1周だけを切り出し、風切りを下げた公開用のMP4を作る**（PCで動かす。`lap_video.py laps <日付>`で周の一覧、`clip <日付> --best`か`--lap N`）。周の数え方は`tools/race_analysis`と同じ。風切りは記録の回転数でエンジンの倍音だけを残し、間を下げる（`wind_reduce.py`、ユーザーが聴き比べて決めた「8番」の設定。ふつうの雑音取りは効かなかった）。出力は`drive_logs/v2_video/laps/`。ffmpegはwingetの`Gyan.FFmpeg`。手順は`unoq_video_check_procedure.md` 5-25。**スピン・コースアウト・後ろが出た所の切り抜きを1本につなぐ**のは同じ場所の`incidents.py`（`find`で候補→`sheet`のコマで本物を選んで設定の`clips`へ→`build`。例`incidents_sugo_20261107-08.json`、出力`drive_logs/v2_video/incidents/`、手順5-26）
- `tools/dev/imagery_check/imagery_check.py`：航空写真の位置の正しさを、走った跡を重ねて測る（SP-4-12）。SDの10Hzの解（`sd_gnss.py`が作る`sd_nav.pkl`）を国土地理院とEsriの写真に重ね、舗装とのずれを数える。出力は位置を含むので`drive_logs/`の下へ出す
- `tools/dev/dash_fonts/compare_fonts.py`：車載画面DASHの数字の書体の候補を、本物のDASHの描き方で描いて一覧にする（SP-12-2）。WSLで動かす（`python3-gi-cairo`が要る）。候補の書体は`~/.fonts`に置く。出すのは書体ごとの画面・一覧`sheet.png`・数字の幅の`result.txt`
- `tools/dev/dash_demo/make_demo_laps.py`：車載画面DASHの「停車中のデモ」で流す周を、eMMCの走行記録（`LOG_*.csv`）から抜き出す（TS-5-4）。`--laps 30 31`のように並べた周を順に1本にし、公式のラップタイムの長さにそろえて10 Hzに間引く。出力は位置を含むので`drive_logs/`の下へ出し、本体の`~/.config/ecocapture-dash-demo.json`へ置く。画面の確かめはWSLで`ecocapture_dash.py --snapshot out.png --demo-at 60 --demo-laps <出力>`
- `tools/home_telemetry/vm_backfill.py`：5Bに残っている受信記録（`~/ecorun-logger-server/data/telemetry/<部屋>/*.jsonl`）を、VictoriaMetrics（Grafanaの値）へ入れ直す（2026-12-05、5Bのディスクが満杯で値を落とした分を入れ直した）。5Bで`python3 vm_backfill.py <ファイル>...`。同じ値は重ならない（`-dedup.minScrapeInterval`）ので何度流してもよい
- `tools/home_telemetry/live_bridge.py`の線の置き場（SP-14-6、2026-12-03）：保存してある線（コースの設定）と、ルームごとの「本体に入っている線」の1か所。読むのは`/live/courses`・`/live/line?room=`、書くのは合言葉から作った別の鍵（5Bの`~/home_telemetry/store_key`）で署名したものだけ。PCの`tools/setups/courses/`は`tools/video_collect/course_sync.py`（EcoLoggerアプリの裏で2分ごと）が合わせる写し。地図`map.html`は本体の線を描き、周回表`laps.html`はどの線かを出す
- `tools/home_telemetry/home.html`：**スマホの操作アプリ「EcoLogger 操作」**（2026-12-03 SP-14-7。もとはピットの表紙、SP-6-1・SP-6-3）。Androidではアプリ「EcoLogger 操作」（`android-logger/operate/`、SP-16）の中で開き、iPhoneはホーム画面に置く。いまの要点・ほかの画面への入口・合言葉を入れた人のロガーへの操作（ラップを0周・コースを替える・線を作る・直す、4桁の確認）。線は航空写真の上で指で動かし、5Bの1か所へ保存、本体へはLTEの`line_set`。`live_bridge.py`が`/home`と`/`で出す。5Bに入れてある。PCの中だけで確かめるのは`tools/home_telemetry/dev_home.py`（作りものの車と中継。`websockets`と`pydantic`が要る）
