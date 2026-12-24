package jp.ecorun.logger

import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Assert.fail
import org.junit.Test
import java.io.File

/** The pit's glide.py and [Glide] on the same samples (tools/dev/parity/glide.json). A missing file fails. */
class GlideParityTest {
    private fun samples(): JSONObject {
        var dir: File? = File(System.getProperty("user.dir")!!).absoluteFile
        while (dir != null) {
            val f = File(dir, "tools/dev/parity/glide.json")
            if (f.isFile) return JSONObject(f.readText(Charsets.UTF_8))
            dir = dir.parentFile
        }
        fail("tools/dev/parity/glide.json not found above ${System.getProperty("user.dir")}")
        throw IllegalStateException()
    }

    @Test
    fun sameTable() {
        val data = samples()
        assertEquals(data.getInt("first_kmh"), Glide.FIRST_KMH)
        val rows = data.getJSONArray("table")
        assertEquals((0 until rows.length()).map { rows.getJSONArray(it).let { r -> r.getDouble(0) to r.getDouble(1) } }, Glide.MAJESTA)
    }

    @Test
    fun sameCycles() {
        val cases = samples().getJSONArray("cycles")
        assertTrue(cases.length() >= 8)
        for (i in 0 until cases.length()) {
            val c = cases.getJSONObject(i)
            val got = Glide.cycle(Glide.MAJESTA, c.getDouble("stop"), c.getDouble("restart"))
            if (c.isNull("expect")) { assertNull("$c", got); continue }
            val want = c.getJSONObject("expect")
            assertNotNull("$c", got)
            assertEquals("$c", want.getDouble("avg_kmh"), got!!.avgKmh, 1e-5)
            assertEquals("$c", want.getDouble("seconds"), got.seconds, 1e-5)
            assertEquals("$c", want.getDouble("metres"), got.metres, 1e-5)
        }
    }

    @Test
    fun sameRestartSpeeds() {
        val cases = samples().getJSONArray("restarts")
        assertTrue(cases.length() >= 8)
        for (i in 0 until cases.length()) {
            val c = cases.getJSONObject(i)
            val got = Glide.restartFor(Glide.MAJESTA, c.getDouble("stop"), c.getDouble("target"))
            if (c.isNull("restart_kmh")) assertNull("$c", got)
            else { assertNotNull("$c", got); assertEquals("$c", c.getDouble("restart_kmh"), got!!, 1e-5) }
        }
    }
}
