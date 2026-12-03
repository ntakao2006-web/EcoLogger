package jp.ecorun.logger

import android.content.Context
import android.graphics.Canvas
import android.graphics.Color
import android.graphics.Paint
import android.graphics.RectF
import android.graphics.Typeface
import android.os.SystemClock
import android.view.View
import kotlin.math.abs
import kotlin.math.max
import kotlin.math.min

/** What the circuit screen draws: the model's [s], the cover while the logger's values are missing, the phone's battery. */
data class CircuitScreen(
    val s: CircuitState = CircuitState(),
    /** The big and the small lines over the values; null while they are live. */
    val cover: Pair<String, String>? = null,
    val batteryPct: Int? = null,
    val charging: Boolean = false,
)

/**
 * The circuit screen (landscape), drawn as EcoCapture DASH draws it since it was rebuilt (SP-12, 2026-11-19;
 * RaceCapture-UNOQ/ecocapture_dash.py paint(), the same places on the same 1280 x 800 design canvas, so a
 * driver who knows one reads the other; a wider screen spreads sideways). No frames, no caption plates;
 * colour only where it says something: the engine speed bar, the gap, the warnings.
 *  - top: the engine speed bar (40 segments, as an AiM's shift lights), the engine speed over the speed at its end
 *  - the gap to the best lap, big in the middle, with its ruler (PIT IN / PIT OUT in blue in its place; the
 *    sector just completed small beside it)
 *  - the last lap (with its difference or PIT), the running lap, the best; a warning takes this row as a red band
 *  - the lap number, the time since the start, the clock
 *  - the lights along the bottom: the log, the burnt-in video, sending, GNSS, the oil sensors, and this phone's battery
 * Numbers in Oswald (SIL OFL, assets/Oswald-wght.ttf, as the DASH), each digit in the widest digit's place so a
 * running time does not shake. The bottom [bottomReservePx] is left for the activity's buttons.
 */
class CircuitView(context: Context) : View(context) {
    var screen = CircuitScreen()
        set(v) { field = v; invalidate() }
    var bottomReservePx = 0f

    private val numFace: Typeface = try {
        Typeface.Builder(context.assets, "Oswald-wght.ttf").setFontVariationSettings("'wght' 500").build()
    } catch (_: Exception) { Typeface.create("sans-serif-condensed", Typeface.BOLD) }
    private val thinFace: Typeface = try {
        Typeface.Builder(context.assets, "Oswald-wght.ttf").setFontVariationSettings("'wght' 300").build()
    } catch (_: Exception) { Typeface.create("sans-serif-condensed", Typeface.NORMAL) }
    private val textFace: Typeface = Typeface.create(Typeface.create("sans-serif", Typeface.NORMAL), 500, false)
    private val paint = Paint(Paint.ANTI_ALIAS_FLAG)
    private val rect = RectF()
    private val digitW = HashMap<Pair<Float, Boolean>, Float>()

    override fun onDraw(c: Canvas) {
        val vw = width.toFloat(); val vh = height - bottomReservePx
        c.drawColor(Color.BLACK)
        if (vw <= 0 || vh <= 0) return
        val k = min(vh / DESIGN_H, vw / DESIGN_W)            // design pixels to screen pixels
        val W = vw / k
        c.save()
        c.translate(0f, max(0f, (vh - DESIGN_H * k) / 2))
        c.scale(k, k)
        paintDash(c, W)
        c.restore()
    }

    private fun paintDash(c: Canvas, W: Float) {
        val d = screen; val s = d.s
        val flash = SystemClock.uptimeMillis() % FLASH_PERIOD_MS >= FLASH_PERIOD_MS / 2
        val left = 24f; val right = W - 24f; val cx = W / 2

        // The top: the engine speed bar, and at its right end the engine speed over the speed, the same size
        val numRight = right - 60
        val numW = max(96f, width("8888", 48f, true))
        val barX0 = 12f; val barX1 = numRight - numW - 26
        val colours = segmentColours(RPM_SEGMENTS)
        val pitch = (barX1 - barX0) / (colours.size - 1 + SEG_FILL)
        for ((i, colour) in colours.withIndex()) {
            // lit up to the shift point, then the whole bar red, flashing twice a second
            val shade = if (s.rpmMode != null) (if (flash) SEG_DARK else RED) else if (i < s.rpmLit) SEG.getValue(colour) else OFF
            fill(c, barX0 + i * pitch, 24f, pitch * SEG_FILL, 88f, shade, 4f)
        }
        val plateX = numRight - numW - 8
        val limit = s.rpmMode == "limit"
        if (limit) fill(c, plateX, 21f, right - plateX, 46f, WHITE)   // at the limiter the engine speed turns black on white
        num(c, numRight, 61f, 48f, s.rpm, if (limit) Color.BLACK else WHITE, END, numW)
        text(c, numRight + 7, 61f, 22f, "rpm", if (limit) Color.BLACK else UNIT, START, true)
        if (s.speedKind == "over") fill(c, plateX, 70f, right - plateX, 46f, PLATE_RED)   // over the pit lane's limit
        num(c, numRight, 110f, 48f, s.speed, if (s.speedKind == "warn") PIT_YELLOW else WHITE, END, numW)
        text(c, numRight + 7, 110f, 22f, "km/h", if (s.speedKind == "over") WHITE else UNIT, START, true)

        // The gap to the best lap: the one big thing
        text(c, cx, 160f, 24f, "ベスト比", GREY, MIDDLE, true)
        if (s.notice.isNotEmpty() && s.noticeKind == Kind.PIT) {
            text(c, cx, 364f, 180f, s.notice, BLUE, MIDDLE, false, W - 2 * 120)
        } else {
            val colour = when (s.deltaKind) { Kind.FASTER -> GREEN; Kind.SLOWER -> RED; else -> WHITE }
            num(c, cx, 372f, 230f, if (s.deltaKind != null) s.delta else "--", colour, MIDDLE, W - 2 * 300)
            if (s.notice.isNotEmpty()) text(c, W - 120, 372f, 34f, s.notice, when (s.noticeKind) { Kind.FASTER -> GREEN; Kind.SLOWER -> RED; else -> WHITE }, END, false)
        }
        // its ruler: nought in the middle, faster to the left, slower to the right
        val half = cx - 120; val tapeY = 412f
        fill(c, cx - half, tapeY, 2 * half, 1f, Color.rgb(0x44, 0x44, 0x44))
        for (i in -4..4) { val tick = if (i % 2 == 0) 16f else 9f; fill(c, cx + i * half / 4 - 0.5f, tapeY - tick / 2, 1f, tick, DIM) }
        val frac = s.deltaFrac
        if (frac != null && abs(frac) >= 1e-3 && s.noticeKind != Kind.PIT) {
            val w = max(2f, half * abs(frac.toFloat()))
            fill(c, if (frac < 0) cx - w else cx, tapeY - 7, w, 14f, if (frac < 0) GREEN else RED)
        }
        fill(c, cx - 1.5f, tapeY - 16, 3f, 32f, WHITE)

        // The lap times, or the warnings as a red band over this row (the gap above and the row below stay readable)
        val warns = s.warns.take(WARN_SCALE.size)
        if (warns.isNotEmpty()) {
            fill(c, left, 446f, right - left, 146f, if (s.warnFlash && flash) BAND_DARK else PLATE_RED)
            val scale = WARN_SCALE[warns.size - 1]; val cell = (right - left) / warns.size
            for ((i, w) in warns.withIndex()) {
                val namePx = 62 * scale; val valuePx = 124 * scale; val unitPx = 54 * scale; val gap = 28 * scale
                val w0 = width(w.label, namePx, false); val w1 = width(w.value, valuePx, true); val w2 = width(w.unit, unitPx, true)
                val x = left + cell * (i + 0.5f) - (w0 + w1 + w2 + 1.4f * gap) / 2
                val base = 519 + 0.36f * valuePx
                text(c, x, base - 0.14f * valuePx, namePx, w.label, Color.WHITE, START, true)
                text(c, x + w0 + gap, base, valuePx, w.value, Color.WHITE, START, false)
                text(c, x + w0 + gap + w1 + 0.4f * gap, base, unitPx, w.unit, Color.WHITE, START, false)
            }
        } else {
            val column = (right - left) / 3 - 20
            val capW = text(c, left, 476f, 24f, "前周", GREY, START, true)
            if (s.lastNote.isNotEmpty()) text(c, left + capW + 16, 476f, 28f, s.lastNote,
                when (s.lastNoteKind) { Kind.PIT -> BLUE; Kind.SLOWER -> RED; Kind.FASTER -> GREEN; else -> WHITE }, START, false)
            num(c, left, 574f, 100f, s.last, WHITE, START, column)
            text(c, cx, 476f, 24f, "今の周", GREY, MIDDLE, true)
            num(c, cx, 574f, 100f, s.lapNow, WHITE, MIDDLE, column)
            text(c, right, 476f, 24f, "ベスト", GREY, END, true)
            num(c, right, 574f, 100f, s.best, WHITE, END, column)
        }

        // The lap number, the time since the start, the clock
        fill(c, 0f, 608f, W, 1f, OFF)
        text(c, left, 650f, 24f, "周", GREY, START, true)
        num(c, left, 724f, 68f, s.lapNo, WHITE, START)
        text(c, cx, 650f, 24f, "経過", GREY, MIDDLE, true)
        if (s.elapsed == CircuitState.WAITING) text(c, cx, 716f, 44f, s.elapsed, WHITE, MIDDLE, true)
        else num(c, cx, 724f, 68f, s.elapsed, WHITE, MIDDLE)
        text(c, right, 650f, 24f, "時刻", GREY, END, true)
        num(c, right, 724f, 68f, s.clock, WHITE, END)

        // No values: say so over everything but the lights below (the old numbers must not be read)
        d.cover?.let { (title, sub) ->
            fill(c, 0f, 0f, W, 742f, COVER)
            text(c, cx, 340f, 44f, title, COVER_TEXT, MIDDLE, true, W - 96)
            var y = 400f
            for (line in sub.split('\n').filter { it.isNotEmpty() }) { text(c, cx, y, 24f, line, COVER_TEXT, MIDDLE, true, W - 96); y += 36f }
        }

        // The lights, small along the bottom: all well is a green dot and grey words; what needs a look is a
        // yellow plate, what has stopped a red one. The DASH's five, then this phone's battery
        val lights = ArrayList<Pair<String, String>>()
        lights.add(if (s.rec) "記録" to "ok" else "記録停止" to "bad")
        if (s.video.isNotEmpty()) lights.add(s.video to (if (s.videoKind == Kind.OK) "ok" else "warn"))
        lights.add(s.send to when (s.sendKind) { "ok" -> "ok"; "warn" -> "warn"; else -> "off" })
        lights.add(if (s.gnss) "GNSS" to "ok" else "GNSS未測位" to "warn")
        lights.add(s.sensor.first to (if (s.sensor.second) "ok" else "warn"))
        s.batt?.let { lights.add(it to "warn") } // the car's battery: only while out of range (battBad)
        lights.add(((if (d.charging) "充電 " else "電池 ") + (d.batteryPct?.let { "$it%" } ?: "--")) to
            (if (d.charging || (d.batteryPct ?: 0) >= 30) "ok" else "warn"))
        var x = right
        for ((words, kind) in lights.reversed()) {
            val w = width(words, 22f, false)
            if (kind == "warn" || kind == "bad") {
                fill(c, x - w - 24, 757f, w + 24, 33f, if (kind == "warn") Color.rgb(0xff, 0xb0, 0x20) else Color.rgb(0xd8, 0x1e, 0x1e))
                text(c, x - 12, 782f, 22f, words, if (kind == "warn") Color.rgb(0x1c, 0x10, 0x00) else Color.WHITE, END, true)
                x -= w + 24 + 30
            } else {
                text(c, x, 782f, 22f, words, GREY, END, true)
                fill(c, x - w - 20, 766f, 10f, 10f, if (kind == "ok") GREEN else DIM)
                x -= w + 20 + 32
            }
        }
    }

    private fun fill(c: Canvas, x: Float, y: Float, w: Float, h: Float, color: Int, r: Float = 0f) {
        paint.color = color; paint.style = Paint.Style.FILL
        if (r > 0) { rect.set(x, y, x + w, y + h); c.drawRoundRect(rect, r, r, paint) } else c.drawRect(x, y, x + w, y + h, paint)
    }

    private fun widest(px: Float, thin: Boolean): Float = digitW.getOrPut(px to thin) {
        paint.typeface = if (thin) thinFace else numFace; paint.textSize = px
        "0123456789".maxOf { paint.measureText(it.toString()) }
    }

    /** The width of [s] at [px]; numbers ([isNum]) with every digit in the widest digit's place. */
    private fun width(s: String, px: Float, isNum: Boolean, thin: Boolean = false): Float {
        paint.typeface = if (isNum) (if (thin) thinFace else numFace) else textFace; paint.textSize = px
        if (!isNum) return paint.measureText(s)
        val cell = widest(px, thin)
        paint.typeface = if (thin) thinFace else numFace; paint.textSize = px
        return s.sumOf { (if (it.isDigit()) cell else paint.measureText(it.toString())).toDouble() }.toFloat()
    }

    /** Text with its baseline at [y] and its start / middle / end at [x], no wider than [fit]; returns the width. */
    private fun text(c: Canvas, x0: Float, y: Float, px0: Float, s: String, color: Int, anchor: Int, jp: Boolean,
                     fit: Float? = null, thin: Boolean = false): Float {
        val isNum = !jp
        var px = px0
        var w = width(s, px, isNum, thin)
        if (fit != null && w > fit && w > 0) { px *= fit / w; w = width(s, px, isNum, thin) }
        var x = x0 - when (anchor) { MIDDLE -> w / 2; END -> w; else -> 0f }
        paint.color = color; paint.textAlign = Paint.Align.LEFT
        paint.typeface = if (isNum) (if (thin) thinFace else numFace) else textFace; paint.textSize = px
        if (!isNum) { c.drawText(s, x, y, paint); return w }
        val cell = widest(px, thin)
        paint.typeface = if (thin) thinFace else numFace; paint.textSize = px
        for (ch in s) {
            val own = paint.measureText(ch.toString())
            val place = if (ch.isDigit()) cell else own
            c.drawText(ch.toString(), x + (place - own) / 2, y, paint)
            x += place
        }
        return w
    }

    /** A value; one that has not come ("--") as two thin grey dashes, smaller, so it does not shout. */
    private fun num(c: Canvas, x: Float, y: Float, px: Float, s: String, color: Int, anchor: Int, fit: Float? = null): Float =
        if (s == "--") text(c, x, y - px * 0.08f, px * 0.6f, "– –", DIM, anchor, false, null, true)
        else text(c, x, y, px, s, color, anchor, false, fit)

    companion object {
        const val DESIGN_W = 1280f
        const val DESIGN_H = 800f
        const val START = 0
        const val MIDDLE = 1
        const val END = 2
        const val RPM_SEGMENTS = 40          // CircuitConfig.rpmSegments (dash_model rpm_segments)
        const val SEG_FILL = 0.893f          // a segment's width over its pitch
        val WARN_SCALE = floatArrayOf(1.0f, 0.75f, 0.55f)
        const val FLASH_PERIOD_MS = 500L     // bright and dark red twice a second (under 3 a second: photosensitivity)
        val GREEN = Color.parseColor("#2fc64c"); val YELLOW = Color.parseColor("#f2c418"); val RED = Color.parseColor("#ec3030")
        val BLUE = Color.parseColor("#3b9dff"); val WHITE = Color.parseColor("#f2f2f2"); val UNIT = Color.parseColor("#bdbdbd")
        val GREY = Color.parseColor("#8a8a8a"); val DIM = Color.parseColor("#555555"); val OFF = Color.parseColor("#262626")
        val PLATE_RED = Color.parseColor("#e01414"); val SEG_DARK = Color.parseColor("#3a0606"); val BAND_DARK = Color.parseColor("#520808")
        val PIT_YELLOW = Color.parseColor("#ffd060"); val COVER = Color.parseColor("#1a1a1a"); val COVER_TEXT = Color.parseColor("#d8d8d8")
        val SEG = mapOf('g' to GREEN, 'y' to YELLOW, 'r' to RED)
    }
}
