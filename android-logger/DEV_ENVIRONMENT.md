# Androidアプリの開発環境（別のPCでそろえる用）

`android-logger/`の2つのアプリ（「EcoLogger DASH」＝`app/`、「EcoLogger 操作」＝`operate/`）を、
別のPCで組む・試す・配るために要るものの一覧。2026-12-16に、いま開発に使っているPC（Windows 11）の実物から書き出した。
ビルドの手順そのものは`README.md`の「ビルド」。

## 1. 入れるもの（ここだけで組める）

| 物 | いまの版 | 何に使う | 備考 |
|---|---|---|---|
| Android Studio | 2026.2.1（ビルド 262.9437.185） | エディター・SDKの管理・同梱のJDK | 既定の場所 `C:\Program Files\Android\Android Studio` に入れる（下の道具がこの場所を見ている） |
| JDK | Android Studio同梱の`jbr`（OpenJDK 25.0.3） | Gradleを動かす | 別に入れなくてよい。コマンドで組むときは`JAVA_HOME`を`...\Android Studio\jbr`へ |
| Android SDK Platform | API 36（Android 16）rev 2 | `compileSdk`/`targetSdk` | SDK Managerの「SDK Platforms」 |
| Android SDK Build-Tools | 36.0.0 | APKを作る・署名を確かめる（`apksigner`） | SDK Managerの「SDK Tools」 |
| Android SDK Platform-Tools | 37.0.1 | `adb`（スマホへ入れる・エミュレーターを動かす） | 同上 |
| Android SDK Command-line Tools | latest（23.0） | `sdkmanager`・`avdmanager` | 同上。コマンドでSDKを足すときだけ要る |
| Android Emulator | 37.2.12 | PCの中で画面を確かめる | 同上。スマホ実機だけで試すなら無くてよい |
| Git | 2.55 | リポジトリを取ってくる | Git Bashも一緒に入る（下のコマンドはGit Bashで打つ） |

SDKの場所はAndroid Studioの既定の`%LOCALAPPDATA%\Android\Sdk`にする（`operate/release.sh`・`tools/dev/race_replay/emulator_replay.py`がここを見る）。

## 2. プロジェクトの中で決まっているもの（入れなくてよい・自動で落ちてくる）

| 物 | 版 | 決めている場所 |
|---|---|---|
| Gradle | 9.8.1（wrapper） | `gradle/wrapper/gradle-wrapper.properties`。初回の`./gradlew`で自動で落ちる |
| Android Gradle Plugin | 9.4.1 | `build.gradle.kts` |
| Kotlin | AGP 9に組み込みのもの | 別のKotlinのプラグインは使っていない |
| Javaの言語の版 | 17 | `app/`・`operate/`の`compileOptions` |
| minSdk / targetSdk / compileSdk | 29（Android 10）/ 36 / 36 | 各`build.gradle.kts` |
| ライブラリ | OkHttp 4.12.0、play-services-code-scanner 16.1.0（QRの読み取り）、試験用にJUnit 4.13.2・org.json 20240303 | `app/build.gradle.kts`・`operate/build.gradle.kts`。google()とmavenCentral()から初回に落ちる |
| Gradleのメモリー | `-Xmx2g` | `gradle.properties` |

初回のビルドはGradle本体とライブラリを落とすのでネットにつないでおく（数百MB）。

## 3. PCごとに作るもの（Gitに入っていない）

- **`android-logger/local.properties`**：SDKの場所を1行。Android Studioでフォルダーを開けば自動で作られる。手で作るときは
  ```
  sdk.dir=C\:/Users/<ユーザー名>/AppData/Local/Android/Sdk
  ```
- **署名の鍵 `%USERPROFILE%\.android\debug.keystore`**：
  - **組んで自分のスマホで試すだけなら要らない**（Android Studioが初回に自動で作る）。ただし、ほかのPCで作ったAPKが入っているスマホへは上書きできないので、一度消してから入れ直すことになる
  - **チームへ配る版（`operate/release.sh`）を作るなら必須**。いまのPCの鍵の写しをNASの`general\EcoLogger\signing\`から上の場所へ置く。`release.sh`が鍵の指紋を確かめ、違えば止まる（鍵が違うと、チームのスマホに入っている版を上書きできない）

## 4. 必要なときだけ入れるもの

| 物 | いまの版 | 要るとき |
|---|---|---|
| GitHub CLI（`gh`） | 2.96.0 | 「EcoLogger 操作」をGitHubのリリースへ置くとき（`operate/release.sh`）。`gh auth login`でリポジトリに書ける人のアカウントで入る |
| Python | 3.14 | 試験をまとめて回す（`python tools/dev/run_tests.py --only android`）、エミュレーターで走行を再生する（`tools/dev/race_replay/emulator_replay.py`） |
| エミュレーターの端末（AVD） | 下の表 | PCの中で画面を確かめるとき |
| Windowsの「Windows ハイパーバイザー プラットフォーム」 | — | エミュレーターを速く動かす（WHPX）。「Windowsの機能の有効化または無効化」で入れて再起動。`emulator -accel-check`で確かめられる |

いまのエミュレーターの端末：

| 項目 | 値 |
|---|---|
| 名前 | `ecologger_test_9a`（道具がこの名前を使うのでそろえる） |
| 端末の形 | Pixel 9a |
| システムイメージ | `system-images;android-36;google_apis;x86_64`（Google APIs、Playストア無し） |
| RAM | 2 GB |

## 5. そろえる手順（Windows）

1. Git・Android Studioを入れる（既定の場所のまま）
2. Android Studioを開き、初回の案内でSDKを入れる。続けて「SDK Manager」で上の1章のPlatform・Build-Tools・Platform-Tools・Command-line Tools・Emulatorに印を付けて入れる
3. リポジトリを取ってきて、Android Studioで`android-logger`フォルダーを開く（`local.properties`ができ、Gradleの同期が走る）
4. Git Bashで組めるか確かめる：
   ```bash
   cd android-logger && JAVA_HOME="/c/Program Files/Android/Android Studio/jbr" ./gradlew testDebugUnitTest assembleDebug
   ```
   できたAPKは`app/build/outputs/apk/debug/app-debug.apk`と`operate/build/outputs/apk/debug/operate-debug.apk`
5. スマホで試す：スマホの「開発者向けオプション」で「USBデバッグ」を入れてUSBでつなぎ、`adb install -r <APK>`
6. （エミュレーターを使うなら）SDKとAVDをコマンドでそろえる。PowerShellから：
   ```powershell
   $sdk="$env:LOCALAPPDATA\Android\Sdk"; & "$sdk\cmdline-tools\latest\bin\sdkmanager.bat" "system-images/android-36/google_apis/x86_64"
   ```
   ```powershell
   $sdk="$env:LOCALAPPDATA\Android\Sdk"; & "$sdk\cmdline-tools\latest\bin\avdmanager.bat" create avd -n ecologger_test_9a -k '"system-images;android-36;google_apis;x86_64"' -d pixel_9a
   ```
   起動は`emulator.exe -avd ecologger_test_9a -no-audio -no-snapshot`（`-no-snapshot`を付けないと、止めたあとのクイックブートでadbがofflineのまま固まることがある）

## 6. つまずきやすいところ

- **`adb`は`-s <端末>`を付ける**：スマホとエミュレーターを両方つないでいると、どちらに入れたか分からなくなる。エミュレーターは`-s emulator-5554`
- **`sdkmanager.bat`・`avdmanager.bat`にパッケージ名の`;`をそのまま渡すと、cmdが区切りと読む**：上の手順のように`/`で書くか、PowerShellで`'"..."'`と二重に引用する
- **Git Bashから`adb`へ`/data/local/tmp`のようなパスを渡すと書き換わる**：`MSYS_NO_PATHCONV=1`を前に付ける
- **QRの読み取りはGoogle Play開発者サービスの部品を初回に落とす**：エミュレーター（Playストア無し）では落ちてこないことがある。そのときはアドレスの貼り付けで試す
- **`JAVA_HOME`を別のJDK（古い8や11）に向けていると組めない**：AGP 9はJDK 17以上が要る。迷ったらAndroid Studioの`jbr`へ向ける
- 改行：`.sh`・`.py`はLFと決めている（`.gitattributes`）。`operate/release.sh`がCRLFになると動かない
