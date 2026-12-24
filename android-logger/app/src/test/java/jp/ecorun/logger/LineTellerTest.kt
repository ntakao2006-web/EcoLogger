package jp.ecorun.logger

import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class LineTellerTest {
    private val control = Gate(36.5337042, 140.2255918, 154.2, 30.0)
    private val start = Gate(36.5314816, 140.2274018, null, 25.0)
    private val config = LapConfig(control = control, start = start)

    private fun numbers(t: LineTeller, c: LapConfig, rows: Int) = (0 until rows).map { t.next(c)["LineNo"]?.toInt() ?: 0 }

    @Test
    fun threeRowsThenQuietUntilTheNextMinute() {
        val t = LineTeller(every = 6)
        assertEquals(listOf(1, 2, 3, 0, 0, 0, 1, 2, 3, 0, 0, 0), numbers(t, config, 12))
    }

    @Test
    fun aMissingLineIsItsNumberAlone() {
        val t = LineTeller()
        assertEquals(mapOf("LineNo" to 1.0, "LineLat" to 36.5337042, "LineLon" to 140.2255918, "LineBearing" to 154.2, "LineWidth" to 30.0), t.next(config))
        assertEquals(null, t.next(config)["LineBearing"])
        assertEquals(mapOf("LineNo" to 3.0), t.next(config).filterValues { it != null })
    }

    @Test
    fun aChangeStartsTheSetAgain() {
        val t = LineTeller()
        assertEquals(listOf(1, 2), numbers(t, config, 2))
        assertEquals(listOf(1, 2, 3, 0), numbers(t, config.copy(goal = control), 4))
        // The class settings are not lines.
        assertEquals(listOf(0, 0), numbers(t, config.copy(goal = control, totalLaps = 7), 2))
    }

    @Test
    fun nothingWithoutAControlLine() {
        assertTrue(LineTeller().next(LapConfig(start = start)).isEmpty())
    }

    /** What the bridge's test (tools/home_telemetry/test_live_bridge.py, PhoneLinesTest) reads. */
    @Test
    fun theRowsAsSent() {
        assertEquals(29, PodiumEncoder.CHANNELS.indexOfFirst { it.key == "LineNo" })
        val mask = (1L shl 29) or (1L shl 30) or (1L shl 31)
        assertEquals("[1,36.5337042,140.2255918,154.2,30,$mask,3]", PodiumEncoder.row(LineTeller().next(config)))
    }
}
