plugins {
    id("com.android.application")
}

// 「EcoLogger 操作」（SP-16）。5Bの操作ページ（tools/home_telemetry/home.html）を中で開く薄いアプリ。
// EcoLogger DASH（:app）とは別のアプリ（別のアイコン・別の中の名前）。
android {
    namespace = "jp.ecorun.logger.operate"
    compileSdk = 36

    defaultConfig {
        applicationId = "jp.ecorun.logger.operate"
        minSdk = 29
        targetSdk = 36
        versionCode = 1
        versionName = "0.1"
    }

    buildTypes {
        release {
            isMinifyEnabled = false
            // チームへはGitHubのリリースで配る（operate/release.sh）。鍵はこのPCのdebugの鍵（DASHと同じ）。
            // 配った版を上書きできるよう、鍵を変えない（写しはNAS。release.shが指紋で確かめる）
            signingConfig = signingConfigs.getByName("debug")
        }
    }
    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
}

dependencies {
    // 合言葉のQRの読み取り（Google Play開発者サービス。カメラの許可は要らない。DASHと同じ部品）
    implementation("com.google.android.gms:play-services-code-scanner:16.1.0")
    testImplementation("junit:junit:4.13.2")
}
