# 地図の写真の位置の正しさと使ってよい条件、公開のコースの線との照合（2026-12-07）

> `task_spec_rebuild_breakdown.md` の SP-4-12（地図の写真の位置の正しさ）と SP-4-13（よく使うコースの線）の調べ。
> 数字の細かい経緯は分解ファイルにあり、ここは結論と根拠をまとめる。
> 位置を含む画像・表はリポジトリの外（`drive_logs/20261108/analysis_sd/imagery/`・`drive_logs/20261205/analysis_imagery/`）に置いた。

## 1. 結論

1. **写真は国土地理院の「全国最新写真（シームレス）」を使う。** 位置はEsriと同じかそれより合っていて、条件（出典と「加工して作成」を書く）を守れば、商用・製品への同梱・PCへの保存（ネットが無くても出す）まで使えると読める。
2. **EsriのWorld Imageryは、いまの使い方（キー無しで直に取る）では製品に使えない。** 正規に契約しても、写真を手元に保存する・製品に入れることはできない。自宅のサーバーのピットの地図（`map.html`と、表紙`home.html`の線を作る・直す）は、2026-12-07にユーザーの了承で国土地理院へ替えた。
3. **GNSSの位置と国土地理院の地図は、地面の動きの分だけずれる。** SUGOで東へ1.37 m・南へ0.45 m、作手で東へ0.30 m・南へ0.19 m（2026年の補正量）。SUGOで測った写真のずれ（東西に約2 m）の大半はこれで説明がつく。
4. **公開のコースの線は、照らし合わせに使うだけにして写さない**（2026-11-13 ユーザー決定のまま）。富士の線は規則書のコース図で確かめた。作手の線は確かめることが出てきた（5章）。

## 2. 写真の位置の正しさ（走った跡を重ねて測った）

道具は `tools/dev/imagery_check/imagery_check.py`。跡をずらしながら「舗装の色の上に乗る割合」が最大になるずらし方を見る。下の数字は「跡をどれだけ動かすと写真の舗装にいちばんよく乗るか」（＋が北・東）。

| コース | 走行 | 国土地理院 | Esri |
|---|---|---|---|
| SUGO | 11/8 決勝（SDの10 Hz、60 km/h以上） | 東 −2.05 m（南北に走る区間だけでは −1.66 m）、北 −0.1〜+2.0 m | 東 −5.3 m（−4.1 m）、北 +0.6〜+1.8 m |
| 作手 | 12/5（本体の記録の測位、40 km/h以上、木のかかる東のストレートを除く） | 東 −1.1 m、北 +0.2〜+0.4 m | 東 −0.5〜−0.7 m、北 −0.9〜−1.3 m |

- 作手の国土地理院の写真は、葉の茂った夏に撮られている。東側のストレートには木がかぶり影も落ちるため、色で舗装を見分けるやり方がそこで外れる。全部の点で測ると「東へ7.7 m」と出たが、目で見ると、跡は木の下に隠れた舗装の上を走っているだけだった。**このやり方は木や影がかぶる所で外れるので、数字だけでなく重ねた図を目で見て使う。**
- 地面の動きの分（3章）を引くと、国土地理院の残りのずれはSUGOで東西に約0.3〜0.7 m、作手で東に約0.8 m。写真そのものの位置の誤差（地図情報レベル2500相当なら水平の標準偏差1.75 m程度）の範囲に入る。

## 3. 地面の動き（地殻変動）

国土地理院の地図・写真は測地系JGD2011の「元期」の座標でできている。いっぽう、受信機（u-blox）が出す位置はいま現在の座標（ITRF）。そのため、地面が元期から動いた分だけ、GNSSの跡が地図の上でずれて見える。

- 元期は地域で違う。**SUGO（宮城）は2011年5月24日、作手（愛知）は1997年1月1日**。
- 国土地理院の計算サービス（セミ・ダイナミック補正、パラメータ SemiDyna2026）で、元期の座標の地点がいまどこにあるかを出した値：

| 地点 | 東西 | 南北 | 1年あたり |
|---|---|---|---|
| SUGO | 東へ 1.37 m | 南へ 0.45 m | 東へ約3 cm・南へ約2 cm（地震のあとの動きが続いている） |
| 作手 | 東へ 0.30 m | 南へ 0.19 m | 東へ約0.8 cm・南へ約1 cm |

- 跡を地図に合わせるには、この分を戻す（SUGOなら跡を西へ1.37 m・北へ0.45 m）。同じ計算サービスで今期→元期の向きに変えられる。
- 世界の測地系どうし（ITRF2008相当とITRF2014/2020、WGS84）の差は数 mm で、無視できる。
- 写真（シームレス）がどの時点の座標に合わせてあるかは公式の資料に書かれていない。公共測量の決まり（2011年10月から、GNSSで測ったものは元期へ戻す）から見て、元期に合わせてある見込みが高い（推定）。2章のSUGOの結果は、この見込みと合う。

## 4. 使ってよい条件

### 4-1. 国土地理院（写真とベクトルタイル）

- 写真（シームレス）とベクトルタイルは、どちらも**基本測量成果ではない**。そのため測量法の申請（29条・30条）は要らず、国土地理院コンテンツ利用規約に従う。
  - 申請が要るのは、標準地図・淡色地図などの基本測量成果を使うときだけ。
- 規約の中身は公共データ利用規約（PDL1.0）で、CC BY 4.0と互換。複製・送信・加工ができ、**商用も可**。
- 守ること：
  - 出典を書く（「国土地理院」「地理院タイル」など）。
  - 加工したもの（コース図など）は、出典とは別に「加工したこと」と「誰が加工したか」を書く。
  - 国が作った加工前のもののように見せない。
- 写真の一部に人工衛星GRUSの画像が混じるタイルがあり、そこでは「GRUS画像（© Axelspace）」も書く。
  - 解析アプリはいま「出典：国土地理院」と「国土地理院のデータを加工して作成」を出している。GRUSの分は出していない（サーキットのある所に混じるかは未確認）。
- 手元への保存を禁じる文は無い。国土地理院は、タイルごとの更新日を並べた目録を週ごとに出している。たくさん取るときは、目録を見て変わった分だけ取る。
- ベクトルタイルは「提供実験」の扱いで、形が変わったり提供が止まったりすることがある。

### 4-2. Esri World Imagery

- 出典は「Esri, Vantor, Earthstar Geographics, and the GIS User Community」で、ライセンスはEsriのMaster License Agreement。
- 次のことが禁じられている：
  - タイルを手元へ保存してネット無しで使う（サービスの設定でも書き出しは不可）
  - タイルを再配布する
  - Living Atlas の中身を、自分のアプリや製品で商用に使う（相談が要る）
- 正規の道は ArcGIS Location Platform のアカウントとキーで、使った分が課金される。出典に「Powered by Esri」も要る。キー無しで直に取ってよいという公式の文は見つからなかった。

### 4-3. ほか

- **MapTiler Satellite**：無料の枠は商用不可。商用は有料で、サーバーに保存することも禁止。
- **自治体のオルソ写真**（静岡市はCC BY 4.0）：小山町（富士）・作手・SUGOは範囲外。
- 無料・商用可・手元に保存できる・細かさが足りる、の4つを満たすのは、日本では国土地理院の写真だけだった。

## 5. 公開のコースの線との照合（写さない。差を見るだけ）

| コース | 出どころ | こちらの線との差 | 読み |
|---|---|---|---|
| SUGO | AiM由来・RaceChrono（11/13・11/15） | 2 m以内（11/15に路面のゼブラへ移したあと） | こちらの線は路面のゼブラ |
| 作手 | AiM由来（Race Studio 3のコースのデータを有志が変換したもの） | **こちらの線より73.5 m手前（北）、左へ6.6 m**、向きの差約4° | こちらの線は、11/19に地図から引いた推定の線（ストレートをまたぐ構造物の真下）。どちらが計測の線かは未確認（周回数とタイムには効かず、周の区切りの位置だけがずれる） |
| 富士 | AiM由来 | 今回引いた線の上（差2.3 m） | 12/7に写真から引いた線（`tools/setups/courses/fuji.json`）は、ストレートの路面の2本の白い線のうち西（手前）の線の上 |
| 富士 | 昔のRaceCaptureの一覧（GPL） | 東の白い線の近く（西の線より約309 m先） | 東の線はスタートライン（規則書で確かめた） |

- 富士の走行案内（ライセンス講習の資料、2025-08版の18ページ）には「コントロールブリッジ（ゴールブリッジ）」と「スタートシグナルブリッジ」の2つの橋が載っており、スタートの線とコントロールラインは別の場所にある。
  - ストレートには、コースをまたぐ橋が2本写っている。西の白い線の54 m先と、東の白い線の24 m先。
  - **富士スピードウェイ一般競技規則書（2018年版47ページのコース図）で決着した**：コントロールライン＝フィニッシュライン（0 m）はControl Centerの前（ピットビルAの西の端）、スタートラインはそこから307 m先（2022年版は304 m）。写真の2本の白い線の間は305.6 mで、西の線がコントロールライン、東の線がスタートライン。同じ図に、区間の計測点（1,152 m・2,651 m）、ピットインの計測の線（コントロールラインの約36 m手前）、ピットレーンの60 km/h制限もある
  - 区間の線（12/7に入れた）：計測点の距離はOpenStreetMapのコースの中心線を規則書の4,563 mに伸ばして測り、線の真ん中・向きは国土地理院の写真と道路縁で決めた（区間1は向き218.2°、区間2は234.2°、幅28 m）。距離はコーナーでの中心線の取り方で10 m前後ずれ得るので、走った記録で合わせ直す。区間1は第2コーナーとコカ・コーラコーナー（T3）の間、区間2はダンロップコーナー（T10）の手前で、規則書の図の矢印と合う。AiMのデータ（Race Studio 3の元ファイルまで）は区間の点を持たず、OpenTrackDataの区間は目安で座標も外れていて、規則書のほかに答え合わせの元は無い。コースの名前は公式の呼び名「富士スピードウェイ レーシングコース」
  - SUGOと同じく、AiM由来の線は実際のコントロールラインと合っていた。RaceCaptureの一覧の点はスタートラインのほうだった
- 区間の線の照らし合わせ（12/7、ユーザー「SUGOと作手のセクターも規則書で確かめて」）：
  - SUGO：4輪一般競技規則（2025年版・2026年版）とスポーツ走行の案内には区間の計測点が無い。計時会社TSLのコース図（SRO Japan Cup用、2024-05-16版、全長3,586 m）に、コントロールラインからInt 1 833 m・Vmax 1,821 m・Int 2 2,568 mがある。11/8のベストの周の跡で`sugo.json`のゼブラの線から測って3,586 mに伸ばすと、11/7にユーザーが指定した3本は830 m・1,816 m・2,582 mで、1本目・2本目は計測点とほぼ同じ所（地面で約4 m・約6 m）、3本目はInt 2より約13 m先。Int 1とVmaxが合うので、ゼブラの線がTSLのFLと同じ所だとも言える
  - 作手：公式サイトに区間の計測点の記載は無い（計測は1周のタイムを第1コーナー正面の電光掲示板に出すだけ）。`tsukude.json`も区間を置いていない
- 区間の線をもう一度、最新の規則書で確かめた（12/7深夜、ユーザー「ほかのサーキットのセクターも規則書で確かめて」）：
  - **富士は区間の計測点が移っていた**。最新の一般競技規則（2026年3月1日制定、54ページ「Fuji Speedway Racing Track Data」）は、区間1の終わりのループコイルがコントロールラインから1,305 m（コカ・コーラコーナーの入口）、区間2の終わりが2,828 m（ダンロップコーナーの入口）。2022年版も同じで、最初に使った2018年版の1,152 m・2,651 m（どちらもストレートの途中）から先へ移っている。`fuji.json`の区間の線を置き直した（向き218.2°・234.2°、幅28 m）。ほかの数字（スタートライン307 m、ピットの出入りのループ451.2 m・487.2 m、速度の計測541〜571 m、制限60 km/h）は2018年版と同じ。規則書 https://www.fsw.tv/freeinfo/pdf-cms/6d29dfc71374015d52fdf769da9a76dfaa830c26.pdf
  - ニュルの24時間：本戦（2026年）と24h Qualifiers（2026年）の規則書は、区間タイムを予選とスタート位置の決め方に使い、Top Qualifyingの決まりで「区間8」に触れるが、区間の場所は書いていない。区間8は`nring-24h`の区間8（Döttinger Höheの入口の橋からAntoniusbuche）で、決まりの趣旨と合う
  - NLS：シリーズの規則書はチーム向けの所にあり公開されていない。RCN・DMSB Anhang 2には区間の記載が無い
  - SUGO・作手は夕方に確かめたとおり（規則書に区間は無い）
- 出どころの条件：
  - AiM由来の2つのリポジトリは、ライセンスの表示が無いか、元のAiMのデータの権利が分からない。
  - OpenStreetMap・OpenTrackDataはODbLで、製品に入れると継承の義務が付く。
  - RaceCaptureの一覧はGPL-3.0で、ロガーにGPLを持ち込まない方針（2026-11-14決定）に反する。
  - どれも照らし合わせに使うだけにする。

## 6. 出典

- 地理院タイル一覧 https://maps.gsi.go.jp/development/ichiran.html
- 測量法に関するQ&A https://www.gsi.go.jp/LAW/2930-qa.html ／ 利用手続 https://www.gsi.go.jp/LAW/2930-index.html
- 国土地理院コンテンツ利用規約 https://www.gsi.go.jp/kikakuchousei/kikakuchousei40182.html ／ 公共データ利用規約 https://www.digital.go.jp/resources/open_data/public_data_license_v1.0
- ベクトルタイル提供実験 https://maps.gsi.go.jp/development/vt_expt.html
- セミ・ダイナミック補正 https://www.gsi.go.jp/sokuchikijun/semidyna.html ／ 計算サービスのAPI https://vldb.gsi.go.jp/sokuchi/surveycalc/api_help.html
- Esri World Imagery のアイテム https://www.arcgis.com/sharing/rest/content/items/10df2279f9684e4a9f6a7f08febac2a9?f=json ／ 利用規約の要約 https://www.esri.com/content/dam/arcgisonline/docs/tou_summary.pdf ／ 正規の使い方 https://developers.arcgis.com/rest/static-basemap-tiles/get-started/
- MapTiler の規約 https://www.maptiler.com/terms/cloud/
- 富士スピードウェイ ライセンス講習の資料 https://fsw.tv/driving/file/20250801_license_text.pdf
- 富士スピードウェイ一般競技規則書 2018年版 https://www.fsw.tv/freeinfo/pdf-cms/fujichan_kisoku2018.pdf （47ページ）・2022年版 https://fsw.tv/freeinfo/pdf-cms/8020170109388442fb58a1c2932c2de86c7fe56a.pdf
- スポーツランドSUGO 4輪一般競技規則 2026年版（公式サイトの関係書類） https://www.sportsland-sugo.co.jp/news/other/post_13119.html
- SUGOのTSLのコース図（SRO Japan Cup） https://www.gt-world-challenge-asia.com/documents/notice/694/%E8%8F%85%E7%94%9FTSL%E3%82%B5%E3%83%BC%E3%82%AD%E3%83%83%E3%83%88%E3%83%9E%E3%83%83%E3%83%95%E3%82%9ASportsland+Sugo+TSL+Track+Map+V2.pdf
- オートランド作手 コース案内 http://www.autoland-tsukude.net/01course.html
- 照らし合わせたコースの一覧：https://github.com/meowmachine/racing-track-maps-vector ・ https://github.com/zaggyai/track_data ・ https://github.com/chendo/opentrackdata ・ https://github.com/autosportlabs/RaceCapture-Pro-firmware-mk1

## 7. ニュルブルクリンク（2026-12-07 追記）

ユーザー依頼「ニュルブルクリンクのコースも作っといて。北コースと GP コースと、エンデュランスの各パターン」で、`tools/setups/courses/` に6つ作った。細かい経緯は分解ファイルの SP-4-13。

### 7-1. 写真

- 日本の国土地理院の写真はドイツに無い。代わりに**ラインランド＝プファルツ州の航空写真 DOP20**（20 cm、WMS `https://geo4.service24.rlp.de/wms/rp_dop20.fcgi`）を使った。
- 条件は **Datenlizenz Deutschland – Namensnennung 2.0**（料金なし、商用も可）。出典は「©GeoBasis-DE / LVermGeoRP (年), dl-de/by-2-0, http://www.lvermgeo.rlp.de [Daten bearbeitet]」と書く（WMS の能力の文書に書いてある）。
- 座標は ETRS89（ユーラシアの大地に固定）。受信機の位置（ITRF）とは大地の動きの分、北東へ1 m弱ずれる見込み（推定。確かめていない）。線の幅と左右の余裕の中に収まる。
- PCのアプリと5Bの地図の写真は国土地理院なので、ドイツでは写真が出ない。

### 7-2. レイアウトと線

| 設定 | レイアウト | 公式の長さ | 中心線で測った長さ | 線 |
|---|---|---|---|---|
| `nring-gp` | GPコース（Arena・Müllenbachの区間・二輪用のシケイン） | 5.148 km | 5,121 m | GPのストレートの計時の線 |
| `nring-sprint` | Sprintstrecke（Müllenbachの区間を近道で飛ばす） | 3.629 km（公式ページに無い） | 3,605 m | 同じ |
| `nring-muellenbach` | Müllenbachschleife | 約1.5 km（公式に無い） | 1,490 m | 単独の区間の白線（推定） |
| `nring-nordschleife` | 北コース | 20.832 km | 20,769 m | T13の「Start- und Ziellinie」 |
| `nring-24h` | 24h・24h Qualifiers・RCN Variante 4（Arenaを使わず、Müllenbachの区間を通る） | 25.378 km | 25,338 m | GPのストレートの計時の線 |
| `nring-nls` | NLS・RCN Variante 6（Sprint＋Arena） | 24.358 km | 24,338 m | 同じ |

- 長さは OpenStreetMap のコースの中心線を道のつながりどおりにつないで測った（OpenStreetMapの座標は線にしていない。距離と経路の確かめだけ）。どれも公式より0.3〜0.7%短い。
- 24h と NLS の差 1.02 km は、Müllenbach の区間（近道との差 約1.52 km）と Arena（24h の近道との差 約0.52 km）の差し引きで説明がつく（中心線で 1.00 km）。
- GPのストレートには白い横線が4本ある（Coca-Colaのヘアピンを出てから 63・212・387・451 m）。規則書では GP・24h・NLS・RCN はストレートの同じ「Ziellinie/Zeitmesslinie」を使う。線は Start- und Zielhaus（TÜV Rheinland Tower）の前の 212 m の太い線に置いた。451 m はグリッドの先頭の前でスタートの線とみた。どの白線が計時の線かを書いた公式の図は見つからなかった。
- 照らし合わせ（写していない）：

| 出どころ | こちらの線との差 |
|---|---|
| AiM由来 DTM（Sprint） | 212 m の線の上（差 1 m） |
| AiM由来 GP・VLN | 約 50 m 先（歩道橋の下） |
| AiM由来 24h | 約 188 m 先（387 m の線の近く） |
| AiM由来 Nordschleife | T13ではなく、Döttinger Höhe の終わりの観光走行の出入り口の近く（約 1.4 km 手前） |
| OpenStreetMap「Start-Ziel」「Start-Ziel T13」 | 5 m・3 m |

- 区間の線：最初（12/7夜）は「公開されていない」として置かなかったが、探し直すと見つかったので入れた（次の 7-3）。
- 観光走行の BTG（Bilstein-Brücke から Döttinger Höhe の門まで）は、走行規則（§2(11)）が観光走行でのあらゆる計時を禁じているので作っていない。2019年より前の 20.6 km の形（T13 の中でスタートとゴールが別）も作っていない。

### 7-3. 区間の線（2026-12-07 追記）

ユーザー「本当にセクターの情報、ネットにないんですか？」で探し直した。分け目の座標を出している公式の資料は無いが、**分け目の場所の定義（GP）と区間の長さ（24h・NLS）は公開されている**。

| 設定 | 区間 | 元 | 置き方 |
|---|---|---|---|
| `nring-gp` | 3 | FIA の 2020年F1アイフェルGPのコース図（区間1の終わり「5コーナーの90 m手前」、区間2の終わり「11コーナーの85 m先」） | 図を中心線に重ねた読み（1,556・3,762 m）と文の定義（1,550・3,765 m）の真ん中、コントロールラインから1,553・3,764 m |
| `nring-24h` | 9 | 公式の計時 wige のライブ配信が流す区間の長さ `S1L`〜`S9L`（2026-05-14、24時間レースの週）。合計が全長25,378 mと一致 | 区間の長さをコントロールラインから足し、中心線と全長の比（0.99844）で縮めて中心線の上に置いた |
| `nring-nls` | 5 | 同じ配信の NLS 第1戦の決勝（2026-04-11）。合計24,358 mと一致 | 同じ（比0.99918） |
| `nring-nordschleife` | 7 | 北コースだけの公式の区間は無い。24h の北コースの部分の分け目6つをそのまま使った | 24h の区間4〜8と比べられる |
| `nring-sprint` | 3 | ADACの公式の計時のタイムシート（ADAC GT Masters）の「Sector List」の頁に刷ってある区間の図（INT 1・INT 2・FINISH）。2016〜2023年で同じ画像（12/7深夜に追加） | 図を中心線に重ねて（回転と倍率だけ、残り中央0.4ピクセル＝約0.6 m）読んだ。INT 1 1,738 m・INT 2 2,906 m。FINISHはこちらの線から6 m |
| `nring-muellenbach` | なし | 見つからなかった。単独で使う催しは NAVC のクラブレース（MSC Westpfalz）と ADAC のスラロームくらいで、NAVC の結果（2024年）は周回数と合計タイムだけ（12/7深夜に探し直した） | — |

- wige の配信そのものは公開の資料ではなく、有志が記録して GitHub に置いたもの（下の出典）から読んだ。長さの合計が規則書の全長と一致するので、計時の設定の値とみた。
- 確かめ：24h と NLS で同じ道の上にある分け目は、2つが15 m・2.5 mで合う。残りの2つ（Flugplatz・Lauda-Linksの入口）は約85 m・約79 mずれ、コースの長さの差を引いても合わない（別のループか設定の違いか分からない）。2022年の24h Qualifiersのタイムシートの区間の終わりの速度（約218・260・248・265 km/h）は、置いた場所の速さの見当と合う。
- Sprint の INT 2 はバックストレートの終わり（NGKシケインの手前）で、GP の F1 の区間2（バックストレートの入口側、2,247 m）とは別の所。タイムシートの区間の終わりの速度（GT3で約135・239・192 km/h）と区間タイム（約44・22・21秒）は場所と長さに合う。FINISH がこちらの線（212 m の白線）から6 mにあるので、計時の線の選び方の裏付けにもなった。
- 計時のループは写真に写らないので、中心線の取り方の分、数十mずれ得る。走った記録か公式の区間タイムと比べて確かめる。
- 各レイアウトの中心線を本体の `lap.py` に流し、区間の長さが公式の長さ×比とそろうこと（24h：1,793・1,965・3,071・695・5,298・2,039・7,286・1,426・1,766 m）を見た。

### 7-4. 出典（ニュルブルクリンク）

- 記録走行の決まり（GPと北コースの1周の定め） https://nuerburgring.de/info/nuerburgring/records
- GPコースの案内 https://nuerburgring.de/info/nuerburgring/race-tracks/grand-prix-track
- 走行規則（観光走行での計時の禁止） https://nuerburgring.de/info/company/gtc/driving-regulations
- 24h Qualifiers 2026 の規則書 https://24h-information.de/formulare/5620/Ausschreibung_ADAC_24h_NBR_Qualifiers_2026_genehmigt_low.pdf ・ 24h 2022 の規則書 https://24h-information.de/formulare/78/ADAC_TotalEnergies_24h_NBR_Ausschreibung_2022_Webversion.pdf
- RCN 2026 のシリーズ規則書 https://www.r-c-n.com/wp-content/downloads/rcn/sport/2026/2026_serienausschreibung_rcn.pdf
- NLS のコース案内 https://www.nuerburgring-langstrecken-serie.de/en/the-nurburgring
- DMSB Anhang 2（2026、Nordschleifeの催しのピットの速度） https://www.dmsb.de/de/downloads/file/282181
- wige の区間タイムの例 https://livetiming.wige.de/vln/PDF/VERAN2018_07/VLN$RENNEN$SEKTORZEITEN.pdf
- DOP20 の WMS https://geo4.service24.rlp.de/wms/rp_dop20.fcgi?SERVICE=WMS&REQUEST=GetCapabilities
- FIA 2020 Eifel Grand Prix Circuit Map（GPの区間） https://www.fia.com/sites/default/files/2020_eifel_grand_prix_-_circuit_map.pdf
- wige のライブ配信の記録（24h 2026、区間の長さ） https://github.com/0xVenky/24HWEC （PROTOCOL.md）
- wige のライブ配信の記録（NLS 2026 第1戦） https://github.com/AwsmOli/Live-Timing-Dashboard （Events.txt）
- ADAC GT Masters のタイムシート（Sprint の区間の図。例：2019年 Race 1） https://media.adac-motorsport.de/dl.php?mID=18484 ・ 2023年 Race 2 https://truck-grand-prix.de/wp-content/uploads/2023/07/Su_ADAC-GT-Masters_Race-2__1.0.pdf
