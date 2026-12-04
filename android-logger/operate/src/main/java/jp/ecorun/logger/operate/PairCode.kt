package jp.ecorun.logger.operate

import java.net.URI

/**
 * PCのEcoLoggerの「スマホへ合言葉を渡す（QR）」が出すQRの中身を読む（SP-16）。
 *
 * 中身は「操作ページのアドレス ＋ #k=<合言葉>」（tools/remote_command/phone_key.py の pair_url）。
 * 例：https://<5Bのホスト>/live/home?room=<ルーム>#k=<16進の合言葉>
 * 合言葉の無いQR（ページのアドレスだけ）も受ける（見るだけの人）。
 *
 * - ページは https に限る（署名に使うブラウザーの暗号の部品が https でしか動かないため）。
 *   PCの中で試すときの http://localhost・http://127.0.0.1 だけは http も通す（ここもブラウザーは安全な場所として扱う）。
 * - 道の終わりが /home のものだけを操作ページとみなす（ほかのQRを読み違えないように）。
 */
data class PairCode(val page: String, val secret: String?) {
    /** ページのホスト（アプリの中で開いてよい画面の範囲） */
    val host: String get() = URI(page).host

    /** ページの room=（無ければ home.html と同じ home-test） */
    val room: String get() = roomOf(page)

    /** 初めて開くときのアドレス（合言葉はページが # のあとから読み、すぐアドレスから消す） */
    fun firstUrl(): String = if (secret == null) page else "$page#k=$secret"

    companion object {
        private val SECRET = Regex("^[0-9a-fA-F]{16,256}$")

        /** 読めないときは理由を [IllegalArgumentException] の文で返す */
        fun parse(raw: String): PairCode {
            val text = raw.trim()
            val uri = try { URI(text) } catch (e: Exception) { throw IllegalArgumentException(NOT_OURS) }
            val scheme = uri.scheme?.lowercase()
            val host = uri.host?.lowercase()
            if (host.isNullOrEmpty()) throw IllegalArgumentException(NOT_OURS)
            val local = host == "localhost" || host == "127.0.0.1"
            if (scheme != "https" && !(scheme == "http" && local)) {
                throw IllegalArgumentException(if (scheme == "http") "https のアドレスではありません" else NOT_OURS)
            }
            val path = uri.rawPath ?: ""
            if (!path.trimEnd('/').endsWith("/home")) throw IllegalArgumentException(NOT_OURS)
            val page = text.substringBefore('#')
            val secret = fragmentValue(uri.rawFragment, "k")
            if (secret != null && !SECRET.matches(secret)) throw IllegalArgumentException("合言葉の形がおかしいQRです")
            return PairCode(page, secret?.lowercase())
        }

        fun roomOf(page: String): String {
            val query = try { URI(page).rawQuery } catch (e: Exception) { null } ?: return "home-test"
            val value = query.split('&').firstOrNull { it.startsWith("room=") }?.substringAfter('=') ?: return "home-test"
            return java.net.URLDecoder.decode(value, "UTF-8").ifEmpty { "home-test" }
        }

        private fun fragmentValue(fragment: String?, key: String): String? =
            fragment?.split('&')?.firstOrNull { it.startsWith("$key=") }?.substringAfter('=')

        const val NOT_OURS = "EcoLoggerの合言葉のQRではありません"
    }
}
