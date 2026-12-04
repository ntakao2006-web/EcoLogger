package jp.ecorun.logger.operate

import android.Manifest
import android.annotation.SuppressLint
import android.app.Activity
import android.app.AlertDialog
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.content.res.Configuration
import android.graphics.Typeface
import android.graphics.drawable.GradientDrawable
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.text.InputType
import android.view.Gravity
import android.view.View
import android.view.ViewGroup.LayoutParams.MATCH_PARENT
import android.view.ViewGroup.LayoutParams.WRAP_CONTENT
import android.view.WindowInsets
import android.webkit.CookieManager
import android.webkit.GeolocationPermissions
import android.webkit.JsPromptResult
import android.webkit.JsResult
import android.webkit.WebChromeClient
import android.webkit.WebResourceError
import android.webkit.WebResourceRequest
import android.webkit.WebResourceResponse
import android.webkit.WebStorage
import android.webkit.WebView
import android.webkit.WebViewClient
import android.widget.Button
import android.widget.EditText
import android.widget.FrameLayout
import android.widget.LinearLayout
import android.widget.PopupMenu
import android.widget.TextView
import android.window.OnBackInvokedDispatcher

/**
 * スマホのアプリ「EcoLogger 操作」（SP-16、2026-12-04）。
 *
 * 中身は自宅のサーバー（5B）の操作ページ（tools/home_telemetry/home.html）で、このアプリはそれを中で開く薄い殻。
 * アプリが持つのは次の3つだけ（ページを直せば、アプリを入れ直さなくても全員に届くように）：
 *  1. 初めての画面：PCのEcoLoggerが出す合言葉のQRを読み、ページのアドレスを覚える
 *  2. 合言葉はページへ1度だけ渡す（#k=…。ページが確かめて、この機器の中にだけ覚える）。アプリ自身は合言葉を残さない
 *  3. 線の「ここにする」のための位置の許可、同じホストの画面（周回表・地図・G-G・グラフ）はアプリの中で、ほかはブラウザーで開く
 */
class OperateActivity : Activity() {
    private lateinit var prefs: android.content.SharedPreferences
    private lateinit var titleView: TextView
    private lateinit var room: TextView
    private lateinit var menuButton: Button
    private lateinit var content: FrameLayout
    private var web: WebView? = null
    private var code: PairCode? = null
    /** 合言葉つきのアドレス。ページが読み終わるまでだけ持つ（読み込みに失敗したら、もう一度で同じものを渡す） */
    private var pending: String? = null
    private var mainFrameFailed = false
    private var geoAsk: Pair<String, GeolocationPermissions.Callback>? = null
    private val dp by lazy { resources.displayMetrics.density }
    private val night get() = (resources.configuration.uiMode and Configuration.UI_MODE_NIGHT_MASK) == Configuration.UI_MODE_NIGHT_YES
    // ページ（home.html）と同じ色
    private val bg get() = if (night) 0xFF12151B.toInt() else 0xFFF6F7F9.toInt()
    private val panel get() = if (night) 0xFF1B1F27.toInt() else 0xFFFFFFFF.toInt()
    private val text get() = if (night) 0xFFE6E9EF.toInt() else 0xFF1D2330.toInt()
    private val muted get() = if (night) 0xFF9AA3B2.toInt() else 0xFF5D6676.toInt()
    private val accent get() = if (night) 0xFF4F8CFF.toInt() else 0xFF2563EB.toInt()
    private val accentText get() = if (night) 0xFF0B1020.toInt() else 0xFFFFFFFF.toInt()
    private val bad get() = if (night) 0xFFF87171.toInt() else 0xFFB91C1C.toInt()
    private val line get() = if (night) 0xFF2C323D.toInt() else 0xFFDDE1E8.toInt()

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        prefs = getSharedPreferences("operate", Context.MODE_PRIVATE)
        val root = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL; setBackgroundColor(bg) }
        val top = bar()
        root.addView(top, LinearLayout.LayoutParams(MATCH_PARENT, WRAP_CONTENT))
        content = FrameLayout(this)
        root.addView(content, LinearLayout.LayoutParams(MATCH_PARENT, 0, 1f))
        setContentView(root)
        edgeToEdge(root, top)
        backKey()

        code = prefs.getString("page", null)?.let { runCatching { PairCode.parse(it) }.getOrNull() }
        if (code == null) showSetup(null) else openPage(code!!.page)
    }

    // ------------------------------------------------------------------ 上の帯
    private fun bar(): View {
        val row = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL; gravity = Gravity.CENTER_VERTICAL
            setBackgroundColor(panel); setPadding(px(16), px(4), px(4), px(4))
        }
        titleView = TextView(this).apply { text = "EcoLogger 操作"; textSize = 18f; setTextColor(this@OperateActivity.text); typeface = Typeface.DEFAULT_BOLD }
        room = TextView(this).apply { textSize = 13f; setTextColor(muted); setPadding(px(10), 0, 0, 0) }
        menuButton = Button(this, null, android.R.attr.borderlessButtonStyle).apply {
            text = "⋮"; textSize = 22f; setTextColor(this@OperateActivity.text); contentDescription = "メニュー"
            minWidth = px(48); minimumWidth = px(48)
            setOnClickListener { menu(it) }
        }
        row.addView(titleView)
        row.addView(room, LinearLayout.LayoutParams(0, WRAP_CONTENT, 1f))
        row.addView(menuButton, LinearLayout.LayoutParams(px(48), px(48)))
        return row
    }

    private fun menu(anchor: View) {
        val pop = PopupMenu(this, anchor)
        if (code != null) pop.menu.add(0, 1, 0, "読み込み直す")
        pop.menu.add(0, 2, 0, "合言葉のQRを読み直す")
        if (code != null) pop.menu.add(0, 3, 0, "このスマホから消す")
        pop.setOnMenuItemClickListener {
            when (it.itemId) {
                1 -> code?.let { c -> openPage(pending ?: c.page) }
                2 -> scan()
                3 -> forget()
            }
            true
        }
        pop.show()
    }

    // ------------------------------------------------------------------ 初めての画面
    private fun showSetup(message: String?) {
        dropWeb()
        room.text = ""
        val col = column()
        col.addView(TextView(this).apply {
            text = "合言葉のQRを読む"; textSize = 22f; setTextColor(this@OperateActivity.text); typeface = Typeface.DEFAULT_BOLD
        })
        col.addView(TextView(this).apply {
            text = "PCのEcoLogger →「詳しい操作・合言葉」→「スマホへ合言葉を渡す（QR）」"
            textSize = 15f; setTextColor(muted); setPadding(0, px(8), 0, px(20))
        })
        col.addView(button("QRを読む", primary = true) { scan() })
        if (message != null) col.addView(TextView(this).apply {
            text = message; textSize = 15f; setTextColor(bad); setPadding(0, px(14), 0, 0)
        })
        col.addView(button("読み取れないとき：アドレスを貼り付ける", primary = false, small = true) { paste() }.also {
            (it.layoutParams as? LinearLayout.LayoutParams)?.topMargin = px(28)
        })
        show(col)
    }

    private fun scan() {
        com.google.mlkit.vision.codescanner.GmsBarcodeScanning.getClient(this,
            com.google.mlkit.vision.codescanner.GmsBarcodeScannerOptions.Builder()
                .setBarcodeFormats(com.google.mlkit.vision.barcode.common.Barcode.FORMAT_QR_CODE).build())
            .startScan()
            .addOnSuccessListener { c -> c.rawValue?.let { accept(it) } ?: failed("読み取れませんでした") }
            .addOnFailureListener {
                // 初めて使うときは、読み取りの部品をGoogle Play開発者サービスが取ってくるまで使えない
                failed(if (it.message.orEmpty().contains("download", ignoreCase = true))
                    "QRの読み取りの部品を準備しています。少し待ってから、もう一度押してください"
                else "QRの読み取りを使えません（${it.message}）。アドレスを貼り付けてください")
            }
    }

    private fun paste() {
        val clip = (getSystemService(Context.CLIPBOARD_SERVICE) as android.content.ClipboardManager)
            .primaryClip?.takeIf { it.itemCount > 0 }?.getItemAt(0)?.coerceToText(this)?.toString().orEmpty()
        val input = EditText(this).apply {
            inputType = InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_VARIATION_URI or InputType.TYPE_TEXT_FLAG_NO_SUGGESTIONS
            hint = "https://…/home?room=…#k=…"
            if (clip.contains("/home")) setText(clip)
        }
        AlertDialog.Builder(this).setTitle("アドレスを貼り付ける").setView(FrameLayout(this).apply {
            setPadding(px(20), px(8), px(20), 0); addView(input)
        }).setPositiveButton("入れる") { _, _ -> accept(input.text.toString()) }.setNegativeButton("やめる", null).show()
    }

    private fun failed(message: String) {
        if (code == null) showSetup(message) else alert(message)
    }

    /** 読んだQR（か貼り付け）を確かめて覚え、ページを開く */
    private fun accept(raw: String) {
        val c = try { PairCode.parse(raw) } catch (e: IllegalArgumentException) { failed(e.message ?: PairCode.NOT_OURS); return }
        val before = code
        code = c
        prefs.edit().putString("page", c.page).apply()   // 合言葉は覚えない（ページだけ）
        if (before != null && before.host != c.host) dropWeb()   // 別のサーバーへ替えたら、前のページを開いたままにしない
        pending = c.secret?.let { c.firstUrl() }
        openPage(pending ?: c.page)
    }

    private fun forget() {
        AlertDialog.Builder(this).setTitle("このスマホから消す")
            .setMessage("覚えているアドレスと合言葉を消します。もう一度使うときは、PCのEcoLoggerの合言葉のQRを読み直します。")
            .setPositiveButton("消す") { _, _ ->
                prefs.edit().clear().apply()
                WebStorage.getInstance().deleteAllData()   // ページが覚えた合言葉（localStorage）
                CookieManager.getInstance().removeAllCookies(null)
                web?.clearCache(true)
                code = null; pending = null
                showSetup(null)
            }.setNegativeButton("やめる", null).show()
    }

    // ------------------------------------------------------------------ ページ
    @SuppressLint("SetJavaScriptEnabled")
    private fun webView(): WebView {
        web?.let { return it }
        val w = WebView(this)
        w.setBackgroundColor(bg)
        with(w.settings) {
            javaScriptEnabled = true
            domStorageEnabled = true            // 合言葉・線の下書きはページが localStorage に置く
            setGeolocationEnabled(true)          // 線の「ここにする」
            userAgentString = "$userAgentString EcoLoggerOperate/${appVersion()}"   // ページがアプリの中だと分かるように
        }
        w.webViewClient = object : WebViewClient() {
            override fun shouldOverrideUrlLoading(view: WebView, request: WebResourceRequest): Boolean {
                val u = request.url
                if ((u.scheme == "https" || u.scheme == "http") && u.host == code?.host) return false
                runCatching { startActivity(Intent(Intent.ACTION_VIEW, u)) }   // ほかのホストはブラウザーで
                return true
            }
            override fun onPageStarted(view: WebView, url: String?, favicon: android.graphics.Bitmap?) { mainFrameFailed = false }
            override fun onPageFinished(view: WebView, url: String?) {
                if (!mainFrameFailed && url != null && url.startsWith("http")) pending = null   // ページが合言葉を受け取った
            }
            override fun onReceivedError(view: WebView, request: WebResourceRequest, error: WebResourceError) {
                if (request.isForMainFrame) showError(error.description?.toString())
            }
            override fun onReceivedHttpError(view: WebView, request: WebResourceRequest, response: WebResourceResponse) {
                if (request.isForMainFrame && response.statusCode >= 400) showError("サーバーの返事 ${response.statusCode}")
            }
        }
        w.webChromeClient = object : WebChromeClient() {
            // ページの alert / confirm / prompt は、題に「The page at … says:」と英語で出るので、アプリの日本語のダイアログで出す
            override fun onJsAlert(view: WebView, url: String?, message: String?, result: JsResult): Boolean {
                AlertDialog.Builder(this@OperateActivity).setMessage(message).setPositiveButton("OK") { _, _ -> result.confirm() }
                    .setOnCancelListener { result.cancel() }.show()
                return true
            }
            override fun onJsConfirm(view: WebView, url: String?, message: String?, result: JsResult): Boolean {
                AlertDialog.Builder(this@OperateActivity).setMessage(message)
                    .setPositiveButton("OK") { _, _ -> result.confirm() }.setNegativeButton("やめる") { _, _ -> result.cancel() }
                    .setOnCancelListener { result.cancel() }.show()
                return true
            }
            override fun onJsPrompt(view: WebView, url: String?, message: String?, defaultValue: String?, result: JsPromptResult): Boolean {
                val input = EditText(this@OperateActivity).apply { setText(defaultValue.orEmpty()); isSingleLine = true }
                AlertDialog.Builder(this@OperateActivity).setMessage(message).setView(FrameLayout(this@OperateActivity).apply {
                    setPadding(px(20), px(4), px(20), 0); addView(input)
                }).setPositiveButton("OK") { _, _ -> result.confirm(input.text.toString()) }
                    .setNegativeButton("やめる") { _, _ -> result.cancel() }
                    .setOnCancelListener { result.cancel() }.show()
                return true
            }
            override fun onGeolocationPermissionsShowPrompt(origin: String, callback: GeolocationPermissions.Callback) {
                if (Uri.parse(origin).host != code?.host) { callback.invoke(origin, false, false); return }
                if (hasLocation()) { callback.invoke(origin, true, false); return }
                geoAsk = origin to callback
                requestPermissions(arrayOf(Manifest.permission.ACCESS_FINE_LOCATION, Manifest.permission.ACCESS_COARSE_LOCATION), REQ_LOCATION)
            }
        }
        web = w
        return w
    }

    private fun openPage(url: String) {
        val c = code ?: return
        room.text = c.room
        val w = webView()
        show(w)
        val now = w.url
        if (now != null && now.substringBefore('#') == url.substringBefore('#') && url.contains('#')) {
            // 同じページで # のあとだけ違うときは読み込み直しにならないので、ページに開き直させる（合言葉を読ませるため）
            w.evaluateJavascript("location.replace(${jsString(url)}); location.reload();", null)
        } else {
            w.loadUrl(url)
        }
    }

    private fun showError(why: String?) {
        mainFrameFailed = true
        val col = column()
        col.addView(TextView(this).apply {
            text = "自宅のサーバーにつながりません"; textSize = 20f; setTextColor(this@OperateActivity.text); typeface = Typeface.DEFAULT_BOLD
        })
        col.addView(TextView(this).apply {
            text = listOfNotNull(why, code?.host).joinToString("\n"); textSize = 13f; setTextColor(muted); setPadding(0, px(8), 0, px(20))
        })
        col.addView(button("もう一度", primary = true) { code?.let { openPage(pending ?: it.page) } })
        col.addView(button("合言葉のQRを読み直す", primary = false, small = true) { scan() }.also {
            (it.layoutParams as? LinearLayout.LayoutParams)?.topMargin = px(20)
        })
        show(col)
    }

    private fun dropWeb() {
        web?.let { it.stopLoading(); it.loadUrl("about:blank"); content.removeView(it); it.destroy() }
        web = null
    }

    // ------------------------------------------------------------------ 位置の許可
    private fun hasLocation() =
        checkSelfPermission(Manifest.permission.ACCESS_FINE_LOCATION) == PackageManager.PERMISSION_GRANTED ||
            checkSelfPermission(Manifest.permission.ACCESS_COARSE_LOCATION) == PackageManager.PERMISSION_GRANTED

    override fun onRequestPermissionsResult(requestCode: Int, permissions: Array<out String>, grantResults: IntArray) {
        super.onRequestPermissionsResult(requestCode, permissions, grantResults)
        if (requestCode != REQ_LOCATION) return
        geoAsk?.let { (origin, cb) -> cb.invoke(origin, hasLocation(), false) }
        geoAsk = null
    }

    // ------------------------------------------------------------------ 戻る
    private fun backKey() {
        if (Build.VERSION.SDK_INT >= 33) {
            onBackInvokedDispatcher.registerOnBackInvokedCallback(OnBackInvokedDispatcher.PRIORITY_DEFAULT) { back() }
        }
    }

    @Deprecated("Android 13より前だけ")
    override fun onBackPressed() { back() }

    private fun back() {
        val w = web
        if (w != null && w.parent != null && w.canGoBack()) w.goBack() else finish()
    }

    override fun onDestroy() { dropWeb(); super.onDestroy() }

    // ------------------------------------------------------------------ 部品
    private fun show(v: View) {
        for (i in content.childCount - 1 downTo 0) if (content.getChildAt(i) !== v) content.removeViewAt(i)
        if (v.parent == null) content.addView(v, FrameLayout.LayoutParams(MATCH_PARENT, MATCH_PARENT))
    }

    private fun column() = LinearLayout(this).apply {
        orientation = LinearLayout.VERTICAL; setPadding(px(24), px(32), px(24), px(24)); setBackgroundColor(bg)
    }

    private fun button(label: String, primary: Boolean, small: Boolean = false, onClick: () -> Unit) =
        Button(this, null, android.R.attr.borderlessButtonStyle).apply {
            text = label; isAllCaps = false; textSize = if (small) 14f else 17f
            setTextColor(if (primary) accentText else this@OperateActivity.text)
            background = GradientDrawable().apply {
                cornerRadius = px(10).toFloat()
                setColor(if (primary) accent else panel)
                setStroke(px(1), if (primary) accent else line)
            }
            minHeight = px(if (small) 40 else 52)
            setOnClickListener { onClick() }
            layoutParams = LinearLayout.LayoutParams(if (small) WRAP_CONTENT else MATCH_PARENT, WRAP_CONTENT)
        }

    private fun alert(message: String) { AlertDialog.Builder(this).setMessage(message).setPositiveButton("OK", null).show() }

    private fun px(v: Int) = (v * dp).toInt()

    private fun appVersion() = runCatching { packageManager.getPackageInfo(packageName, 0).versionName }.getOrNull() ?: "0"

    /** Android 15からは画面の端まで描くので、上の帯は時計の帯の下まで色を伸ばし、ほかは下の帯・キーボードの分だけ内側へ寄せる */
    private fun edgeToEdge(root: View, top: View) {
        val topPad = top.paddingTop
        if (Build.VERSION.SDK_INT >= 30) {
            root.setOnApplyWindowInsetsListener { v, insets ->
                val b = insets.getInsets(WindowInsets.Type.systemBars() or WindowInsets.Type.ime() or WindowInsets.Type.displayCutout())
                v.setPadding(b.left, 0, b.right, b.bottom)
                top.setPadding(top.paddingLeft, topPad + b.top, top.paddingRight, top.paddingBottom)
                val ime = insets.isVisible(WindowInsets.Type.ime())
                if (ime && !imeShown) keepFocusVisible()
                imeShown = ime
                WindowInsets.CONSUMED
            }
        }
        @Suppress("DEPRECATION")
        run { window.statusBarColor = panel; window.navigationBarColor = bg }
    }

    private var imeShown = false

    /** キーボードが出て画面が縮んだあと、入力中の欄（確かめの4桁など）がキーボードの下に隠れないように寄せる */
    private fun keepFocusVisible() {
        val w = web ?: return
        w.postDelayed({
            w.evaluateJavascript("(function(e){if(e&&/^(INPUT|TEXTAREA|SELECT)$/.test(e.tagName))e.scrollIntoView({block:'center'});})(document.activeElement)", null)
        }, 250)
    }

    private fun jsString(s: String) = "'" + s.replace("\\", "\\\\").replace("'", "\\'") + "'"

    companion object {
        private const val REQ_LOCATION = 1
    }
}
