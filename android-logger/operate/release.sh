#!/usr/bin/env bash
# 「EcoLogger 操作」のAPKを作り、GitHubのリリース（公開）へ置く（SP-16-4、2026-12-04 ユーザー「チームの人にもAPK渡せるようにして」→ GitHubのリリース）。
#
#   cd android-logger && bash operate/release.sh            # 作って、確かめて、置く
#   cd android-logger && bash operate/release.sh --dry-run  # 作って確かめるだけ（置かない）
#
# - 版は operate/build.gradle.kts の versionName / versionCode。直したら両方を上げてから流す（同じ版のタグがあれば止まる）。
#   PCのEcoLoggerの「スマホのアプリを入れる（QR）」は、この版のAPKのアドレスを出す（tools/video_collect/app_ops.py）。
#   版を上げたらpushの前にこれを流す（流すまでQRの先が無い）。
# - タグは operate-v<versionName>、置くファイルは EcoLogger-Operate-<versionName>.apk。
# - 署名はこのPCの %USERPROFILE%\.android\debug.keystore（DASHと同じ）。配った版を上書きできるよう、鍵が前と同じかを指紋で確かめる
#   （鍵の写しはNASの general\RaceCapture\android_signing\。別のPCで作るときはそれを同じ場所へ置く）。
# - APKに合言葉・5Bのアドレスは入らない（QRで読む）。公開してよい。
set -euo pipefail

REPO=ntakao2006-web/EcoLogger
CERT_SHA256=0a79ad481307a0c117f47656533c6e985346cf4a4d5f68440efd94ae097d06a6

cd "$(dirname "$0")/.."
DRY=0; [ "${1:-}" = "--dry-run" ] && DRY=1

VER=$(sed -n 's/.*versionName = "\(.*\)".*/\1/p' operate/build.gradle.kts)
CODE=$(sed -n 's/.*versionCode = \([0-9]*\).*/\1/p' operate/build.gradle.kts)
TAG="operate-v$VER"
NAME="EcoLogger-Operate-$VER.apk"
[ -n "$VER" ] && [ -n "$CODE" ] || { echo "版が読めません（operate/build.gradle.kts）"; exit 1; }

if [ $DRY = 0 ] && gh release view "$TAG" -R "$REPO" >/dev/null 2>&1; then
  echo "$TAG はもう置いてあります。operate/build.gradle.kts の versionName と versionCode を上げてから流してください"; exit 1
fi

export JAVA_HOME="${JAVA_HOME:-/c/Program Files/Android/Android Studio/jbr}"
./gradlew -q :operate:testDebugUnitTest :operate:assembleRelease

OUT=operate/build/outputs/apk/release
cp "$OUT/operate-release.apk" "$OUT/$NAME"

SDK="${ANDROID_HOME:-$LOCALAPPDATA/Android/Sdk}"
BT=$(ls -d "$SDK/build-tools/"* | tail -1)
GOT=$("$BT/apksigner.bat" verify --print-certs "$OUT/$NAME" 2>/dev/null | sed -n 's/.*certificate SHA-256 digest: //p' | head -1)
if [ "$GOT" != "$CERT_SHA256" ]; then
  echo "署名の鍵が前と違います（$GOT）。配った版を上書きできなくなるので止めます。NASの鍵の写しを %USERPROFILE%\\.android\\debug.keystore へ置いてください"; exit 1
fi
echo "作った：$OUT/$NAME（版 $VER / $CODE、鍵は前と同じ）"
[ $DRY = 1 ] && exit 0

NOTES=$(cat <<EOF
スマホ（Android）でロガーを操作するアプリ「EcoLogger 操作」の版 $VER です。ピットや現地で、ロガーの様子を見る・ラップを0周に戻す・コースを替える・線を作る・直すができます（LTE経由）。EcoLogger DASHとは別のアプリです。

**入れ方**
1. このページを**スマホのChrome**で開き、下の「Assets」の **$NAME** を押して落とす
2. 落としたファイルを開く。「この提供元のアプリを許可」を聞かれたら、Chromeに許可して戻り「インストール」
3. 「EcoLogger 操作」を開き、ロガー担当のPCのEcoLoggerに出してもらった**合言葉のQR**を「QRを読む」で読む

- 前の版が入っていれば、そのまま上書きされます（覚えたアドレス・合言葉は残ります）
- iPhoneはアプリが無いので、ロガー担当からページのアドレスをもらい、Safariでホーム画面に置いてください
- 使い方：docs/manual/pit_cover_phone.md
EOF
)
gh release create "$TAG" "$OUT/$NAME" -R "$REPO" --title "EcoLogger 操作 $VER（Android）" --notes "$NOTES" --latest
echo "置いた：https://github.com/$REPO/releases/tag/$TAG"
