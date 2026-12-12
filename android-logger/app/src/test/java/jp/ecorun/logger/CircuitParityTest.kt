package jp.ecorun.logger

import org.json.JSONArray
import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertTrue
import org.junit.Assert.fail
import org.junit.Test
import java.io.File
import java.time.Instant
import kotlin.math.abs

/**
 * The shared dash samples (RF-2-2, tools/dev/parity/circuit_dash.json): the Ver.2 logger's EcoCapture DASH
 * (RaceCapture-UNOQ/dash_model.py, its CircuitParityTest) reads the same file. Each case calls one of the pure
 * functions, feeds a stateful one (a warning, the gap to the best lap, the pit lane speed) step by step, or feeds
 * [CircuitModel.update] frame by frame, and compares the answers with the case's "Circuit.kt" expectation. Where
 * the phone answers otherwise than the DASH the expectation says why ("differs"); tools/dev/parity/README.md lists
 * them. A missing file fails the test (it is never skipped).
 */
class CircuitParityTest {
    private fun samples(): JSONObject {
        var dir: File? = File(System.getProperty("user.dir")!!).absoluteFile
        while (dir != null) {
            val f = File(dir, "tools/dev/parity/circuit_dash.json")
            if (f.isFile) return JSONObject(f.readText(Charsets.UTF_8))
            dir = dir.parentFile
        }
        fail("tools/dev/parity/circuit_dash.json not found above ${System.getProperty("user.dir")}")
        throw IllegalStateException()
    }

    private fun JSONArray.num(i: Int): Double? = if (isNull(i)) null else getDouble(i)
    private fun JSONObject.num(k: String): Double? = if (!has(k) || isNull(k)) null else getDouble(k)
    private fun JSONObject.str(k: String): String? = if (!has(k) || isNull(k)) null else getString(k)

    /** The JSON as plain values: maps, lists, doubles, strings, booleans and null. */
    private fun plain(v: Any?): Any? = when (v) {
        null, JSONObject.NULL -> null
        is JSONObject -> v.keys().asSequence().associateWith { plain(v.get(it)) }
        is JSONArray -> (0 until v.length()).map { plain(v.get(it)) }
        is Number -> v.toDouble()
        is List<*> -> v.map { plain(it) }
        is Map<*, *> -> v.entries.associate { (k, x) -> k.toString() to plain(x) }
        is Pair<*, *> -> listOf(plain(v.first), plain(v.second))
        else -> v
    }

    private fun same(a: Any?, b: Any?): Boolean = when {
        a is Double && b is Double -> abs(a - b) <= 1e-9 * maxOf(1.0, abs(b))
        a is List<*> && b is List<*> -> a.size == b.size && a.indices.all { same(a[it], b[it]) }
        a is Map<*, *> && b is Map<*, *> -> a.keys == b.keys && a.keys.all { same(a[it], b[it]) }
        else -> a == b
    }

    /** dash_model's config names over [CircuitConfig]'s defaults; a name the phone does not have fails. */
    private fun config(j: JSONObject?): CircuitConfig {
        var c = CircuitConfig()
        if (j == null) return c
        for (k in j.keys()) {
            c = when (k) {
                "oil_warn" -> c.copy(oilWarn = j.getDouble(k))
                "water_warn" -> c.copy(waterWarn = j.getDouble(k))
                "hold_on_s" -> c.copy(holdOnS = j.getDouble(k))
                "hold_off_s" -> c.copy(holdOffS = j.getDouble(k))
                "oil_press_warn" -> c.copy(oilPressWarn = j.getJSONArray(k).let { a ->
                    (0 until a.length()).map { a.getJSONArray(it).let { p -> p.getDouble(0) to p.getDouble(1) } } })
                "oil_press_min_rpm" -> c.copy(oilPressMinRpm = j.getDouble(k))
                "press_hold_on_s" -> c.copy(pressHoldOnS = j.getDouble(k))
                "flash_s" -> c.copy(flashS = j.getDouble(k))
                "rpm_bar_start" -> c.copy(rpmBarStart = j.getDouble(k))
                "shift_rpm" -> c.copy(shiftRpm = j.getDouble(k))
                "rpm_segments" -> c.copy(rpmSegments = j.getInt(k))
                "limit_rpm" -> c.copy(limitRpm = j.getDouble(k))
                else -> { fail("config $k is not in CircuitConfig (or not mapped here)"); c }
            }
        }
        return c
    }

    /** A frame of the samples as field.py's live frame reaches [CircuitModel] (CircuitFeed.parse). */
    private fun input(f: JSONObject?): CircuitInput? {
        if (f == null) return null
        val lap = f.optJSONObject("lap") ?: JSONObject()
        val video = f.optJSONObject("video")
        return CircuitInput(
            connected = f.optBoolean("connected", true), rec = f.optBoolean("rec", false),
            lat = f.num("lat"), lon = f.num("lon"), speedKmh = f.num("speed"),
            currentLap = lap.num("CurrentLap"), elapsedMin = lap.num("ElapsedTime"), lastMin = lap.num("LapTime"),
            bestMin = lap.num("BestLap"), raceMin = lap.num("RaceTime"), diffS = lap.num("LapDiffS"),
            lastPit = lap.optBoolean("LastLapPit", false), startPit = lap.optBoolean("LapStartPit", false),
            oil = f.num("oil"), water = f.num("water"), press = f.num("press"), rpm = f.num("rpm"),
            utc = f.str("utc"), video = video?.let { CircuitVideo(it.optBoolean("recording"), it.num("minutes_left")) },
            sector = lap.num("LastSector"), sectorDiffS = lap.num("SectorDiffS"), send = f.str("send"), batt = f.num("batt"))
    }

    private fun kind(k: Kind?): String? = k?.name?.lowercase()

    /** The screen under dash_model's state names. */
    private fun shown(s: CircuitState, sound: Boolean, step: Int): Map<String, Any?> = mapOf(
        "step" to step, "stale" to s.stale, "stale_s" to s.staleS, "rpm" to s.rpm, "rpm_lit" to s.rpmLit, "rpm_mode" to s.rpmMode,
        "speed" to s.speed, "speed_kind" to s.speedKind, "lap_now" to s.lapNow, "notice" to s.notice,
        "notice_kind" to kind(s.noticeKind), "delta" to s.delta, "delta_kind" to kind(s.deltaKind), "delta_frac" to s.deltaFrac,
        "last" to s.last, "last_note" to s.lastNote, "last_note_kind" to kind(s.lastNoteKind), "best" to s.best,
        "lap_no" to s.lapNo, "elapsed" to s.elapsed, "clock" to s.clock, "rec" to s.rec, "video" to s.video,
        "video_kind" to kind(s.videoKind), "send" to s.send, "send_kind" to s.sendKind, "gnss" to s.gnss,
        "oil_sensor" to s.oilSensor, "press_sensor" to s.pressSensor, "sensor" to s.sensor, "warn" to s.warn,
        "warn_flash" to s.warnFlash, "warns" to s.warns.map { listOf(it.label, it.value, it.unit) }, "batt" to s.batt,
        "sound" to sound)

    private fun answers(case: JSONObject): List<Any?> {
        val c = config(case.optJSONObject("config"))
        val fn = case.optString("fn")
        return when (case.getString("kind")) {
            "call" -> {
                val calls = case.getJSONArray("calls")
                (0 until calls.length()).map { i ->
                    if (fn == "send_light") {
                        val a = calls.getJSONObject(i)
                        return@map sendLight(a.str("send"))
                    }
                    val a = calls.getJSONArray(i)
                    when (fn) {
                        "fmt_lap" -> CircuitFormat.lap(a.num(0), a.getInt(1))
                        "fmt_hms" -> CircuitFormat.hms(a.num(0))
                        "fmt_signed" -> CircuitFormat.signed(a.num(0))
                        "parse_utc" -> CircuitFormat.utc(if (a.isNull(0)) null else a.getString(0))?.toEpochMilli()
                        "segment_colours" -> segmentColours(a.getInt(0)).joinToString("")
                        "rpm_bar" -> rpmBar(c, a.num(0))
                        "press_limit" -> pressLimit(c, a.num(0))
                        "batt_bad" -> battBad(c, a.num(0), a.num(1))
                        "sensor_light" -> sensorLight(a.getBoolean(0), if (a.isNull(1)) null else a.getBoolean(1))
                        else -> error("unknown fn $fn")
                    }
                }
            }
            "steps" -> {
                val rows = case.getJSONArray("steps")
                val row = { i: Int -> rows.getJSONArray(i) }
                when (fn) {
                    "alarm" -> {
                        val a = case.getJSONObject("alarm")
                        val alarm = WarnAlarm(a.getString("label"), a.getString("unit"), a.getDouble("hold_on_s"), a.getDouble("hold_off_s"))
                        (0 until rows.length()).map { i ->
                            val r = row(i)
                            val came = alarm.update(r.getDouble(0), r.getBoolean(1), r.num(2))
                            listOf(came, alarm.on, alarm.value, alarm.onAt)
                        }
                    }
                    "warning" -> {
                        val w = Warnings(c)
                        (0 until rows.length()).map { i ->
                            val r = row(i)
                            val sound = w.update(r.getDouble(0), r.num(1), r.num(2), r.num(3), r.num(4))
                            listOf(sound, w.on, w.active().map { listOf(it.label, it.value) }, w.flashing(r.getDouble(0)))
                        }
                    }
                    "lapref" -> {
                        val ref = LapRef()
                        (0 until rows.length()).map { i ->
                            val r = row(i)
                            ref.update(r.num(0), r.num(1), r.num(2), r.num(3), r.num(4), r.num(5))
                        }
                    }
                    "pit_speed" -> {
                        val m = CircuitModel(c)
                        (0 until rows.length()).map { i -> row(i).let { r -> m.pitSpeed(r.getBoolean(0), r.num(1), r.num(2)) } }
                    }
                    else -> error("unknown fn $fn")
                }
            }
            "model" -> {
                val m = CircuitModel(c)
                val wall = Instant.parse(case.getString("wall_utc"))
                val rows = case.getJSONArray("steps")
                val out = ArrayList<Any?>()
                for (i in 0 until rows.length()) {
                    val s = rows.getJSONObject(i)
                    val (state, sound) = m.update(input(s.optJSONObject("frame")), s.getDouble("t"), wall)
                    if (s.getBoolean("check")) out.add(shown(state, sound, i))
                }
                out
            }
            "tone" -> {
                val calls = case.getJSONArray("calls")
                val want = case.getJSONObject("expect").getJSONObject("dash_model.py").getJSONArray("results")
                (0 until calls.length()).map { i ->
                    val s = AlarmTone.samples(calls.getJSONArray(i).getDouble(0), calls.getJSONArray(i).getInt(1))
                    val at = want.getJSONObject(i).getJSONArray("at")
                    mapOf("n" to s.size, "sum" to s.sumOf { it.toLong() }, "abs_sum" to s.sumOf { abs(it.toLong()) },
                        "peak" to s.maxOf { abs(it.toInt()) },
                        "at" to (0 until at.length()).map { k -> at.getJSONArray(k).getInt(0).let { n -> listOf(n, s.getOrNull(n)) } })
                }
            }
            "defaults" -> {
                val d = CircuitConfig()
                val have = mapOf<String, Any?>(
                    "oil_warn" to d.oilWarn, "water_warn" to d.waterWarn, "hold_on_s" to d.holdOnS, "hold_off_s" to d.holdOffS,
                    "oil_press_warn" to d.oilPressWarn.map { listOf(it.first, it.second) }, "oil_press_min_rpm" to d.oilPressMinRpm,
                    "press_hold_on_s" to d.pressHoldOnS, "flash_s" to d.flashS, "delta_full_scale_s" to d.deltaFullScaleS,
                    "stale_s" to d.staleS, "video_warn_min" to d.videoWarnMin, "rpm_bar_start" to d.rpmBarStart,
                    "shift_rpm" to d.shiftRpm, "rpm_segments" to d.rpmSegments, "limit_rpm" to d.limitRpm,
                    "pit_speed_limit_kmh" to d.pitSpeedLimitKmh, "pit_speed_warn_kmh" to d.pitSpeedWarnKmh,
                    "pit_lane_max_kmh" to d.pitLaneMaxKmh, "batt_low_run_v" to d.battLowRunV, "batt_low_off_v" to d.battLowOffV,
                    "batt_high_v" to d.battHighV, "batt_run_rpm" to d.battRunRpm, "batt_hold_s" to d.battHoldS)
                val want = case.getJSONObject("expect").getJSONObject("Circuit.kt").getJSONArray("results").getJSONObject(0)
                val keys = want.getJSONArray("config").let { a -> (0 until a.length()).map { a.getJSONArray(it).getString(0) } }
                keys.forEach { assertTrue("CircuitConfig has no $it", have.containsKey(it)) }
                listOf(mapOf(
                    "config" to keys.map { listOf(it, have[it]) },
                    "constants" to mapOf("STOPPED_KMH" to CircuitModel.STOPPED_KMH, "LR_MAX" to LapRef.MAX,
                        "LR_MATCH_M" to LapRef.MATCH_M, "LR_EDGE_S" to LapRef.EDGE_S),
                    "dash_model_only" to plain(want.getJSONObject("dash_model_only"))))
            }
            else -> error("unknown kind ${case.getString("kind")}")
        }
    }

    @Test
    fun circuitMatchesTheSamples() {
        val cases = samples().getJSONArray("cases")
        assertTrue(cases.length() >= 30)
        var compared = 0
        val failures = ArrayList<String>()
        for (i in 0 until cases.length()) {
            val case = cases.getJSONObject(i)
            val id = case.getString("id")
            val want = case.getJSONObject("expect").getJSONObject("Circuit.kt")
            if (want.has("skip")) continue
            compared++
            val exp = plain(want.getJSONArray("results")) as List<*>
            val got = plain(answers(case)) as List<*>
            if (got.size != exp.size) { failures.add("$id: ${got.size} answers, want ${exp.size}"); continue }
            for (k in exp.indices) {
                val g = got[k]; val w = exp[k]
                if (same(g, w)) continue
                if (g is Map<*, *> && w is Map<*, *>) {
                    val keys = (g.keys + w.keys).filter { !same(g[it], w[it]) }
                    failures.add("$id[$k]: " + keys.joinToString("; ") { "$it got ${g[it]} want ${w[it]}" })
                } else failures.add("$id[$k]: got $g want $w")
            }
        }
        assertTrue(compared > 0)
        assertEquals("", failures.joinToString("\n"))
    }

    /** Every case says, for the phone, either what it expects or why it does not apply, and why where it differs. */
    @Test
    fun everyCaseHasAnExpectationForThePhone() {
        val cases = samples().getJSONArray("cases")
        for (i in 0 until cases.length()) {
            val case = cases.getJSONObject(i)
            val want = case.getJSONObject("expect").optJSONObject("Circuit.kt")
            assertNotNull(case.getString("id"), want)
            assertTrue(want!!.has("skip") || want.has("results"))
            if (want.has("results") && !same(plain(want.getJSONArray("results")),
                    plain(case.getJSONObject("expect").getJSONObject("dash_model.py").getJSONArray("results")))) {
                assertTrue(case.getString("id"), want.optString("differs").isNotEmpty())
            }
        }
    }
}
