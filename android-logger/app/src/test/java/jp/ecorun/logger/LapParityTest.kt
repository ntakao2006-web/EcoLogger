package jp.ecorun.logger

import org.json.JSONArray
import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertTrue
import org.junit.Assert.fail
import org.junit.Test
import java.io.File

/**
 * The shared lap-line samples (RF-2-1, tools/dev/parity/lap_crossings.json): the Ver.2 logger's
 * lap.py and the PC export read the same file. Each case is a list of GNSS fixes; this feeds them to
 * [LapTimer] and compares the laps with the case's "LapTimer.kt" expectation. Where the phone counts
 * on purpose differently from lap.py the expectation says why ("differs"); tools/dev/parity/README.md
 * lists them. A missing file fails the test (it is never skipped).
 */
class LapParityTest {
    private fun samples(): JSONObject {
        var dir: File? = File(System.getProperty("user.dir")!!).absoluteFile
        while (dir != null) {
            val f = File(dir, "tools/dev/parity/lap_crossings.json")
            if (f.isFile) return JSONObject(f.readText(Charsets.UTF_8))
            dir = dir.parentFile
        }
        fail("tools/dev/parity/lap_crossings.json not found above ${System.getProperty("user.dir")}")
        throw IllegalStateException()
    }

    private fun JSONArray.optNumber(i: Int): Double? = if (isNull(i)) null else getDouble(i)
    private fun JSONObject.optLongOrNull(key: String): Long? = if (isNull(key)) null else getLong(key)
    private fun JSONObject.optDoubleOrNull(key: String): Double? = if (isNull(key)) null else getDouble(key)

    @Test
    fun lapTimerMatchesTheSamples() {
        val data = samples()
        val base = data.getLong("base_utc_ms")
        val cases = data.getJSONArray("cases")
        assertTrue(cases.length() >= 10)
        var compared = 0
        val failures = ArrayList<String>()
        for (i in 0 until cases.length()) {
            val case = cases.getJSONObject(i)
            val id = case.getString("id")
            val want = case.getJSONObject("expect").getJSONObject("LapTimer.kt")
            if (want.has("skip")) continue
            compared++
            val line = case.getJSONObject("line")
            val config = LapConfig(
                control = Gate(line.getDouble("lat"), line.getDouble("lon"), line.optDoubleOrNull("bearing"), line.getDouble("width_m")),
                minLapS = case.getDouble("min_lap_s"), maxLapS = case.getDouble("max_lap_s"))
            val timer = LapTimer(config)
            val fixes = case.getJSONArray("fixes")
            for (k in 0 until fixes.length()) {
                val f = fixes.getJSONArray(k)
                timer.update(Fix(base + f.getLong(0), f.getDouble(1), f.getDouble(2), f.optNumber(3), f.optNumber(4), f.optNumber(5)), 0L)
            }
            val s = timer.state
            val laps = want.getJSONArray("laps_s").let { a -> (0 until a.length()).map { a.getDouble(it) } }
            val got = listOf(s.count, s.laps.size, s.raceStartMs?.minus(base), s.lapStartMs?.minus(base), timer.config.control?.bearing)
            val exp = listOf(want.getInt("count"), laps.size, want.optLongOrNull("race_start_ms"), want.optLongOrNull("lap_start_ms"),
                want.optDoubleOrNull("bearing"))
            val lapsOk = laps.size == s.laps.size && laps.zip(s.laps).all { (a, b) -> Math.abs(a - b) < 1e-6 }
            if (got != exp || !lapsOk) {
                failures.add("$id: got count/laps/race_start/lap_start/bearing $got ${s.laps}, want $exp $laps")
            }
        }
        assertTrue(compared > 0)
        assertEquals("", failures.joinToString("\n"))
    }

    /** Every case says, for the phone, either what it expects or why it does not apply. */
    @Test
    fun everyCaseHasAnExpectationForThePhone() {
        val cases = samples().getJSONArray("cases")
        for (i in 0 until cases.length()) {
            val want = cases.getJSONObject(i).getJSONObject("expect").optJSONObject("LapTimer.kt")
            assertNotNull(cases.getJSONObject(i).getString("id"), want)
            assertTrue(want!!.has("skip") || want.has("laps_s"))
        }
    }
}
