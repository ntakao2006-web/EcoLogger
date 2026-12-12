package jp.ecorun.logger

import org.json.JSONArray
import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertTrue
import org.junit.Assert.fail
import org.junit.Test
import java.io.File
import kotlin.math.abs

/**
 * The shared mounting samples (RF-2-3, tools/dev/parity/imu_mount.json): the Ver.2 logger's
 * EcoCapture-Web/imu_mount.py (its MountParityTest) reads the same file. Each case calls one of the
 * vector helpers, or feeds a fresh [Mount] 0.1 s rows, GNSS fixes, manual 1G calibrations and clears,
 * and compares what it reports (up, forward, the car-axis G of some accelerations) with the case's
 * "Mount.kt" expectation. The vertical G differs in every case on purpose (the phone keeps gravity in
 * it, "systematic" in the file); other places where the phone answers otherwise say why ("differs");
 * tools/dev/parity/README.md lists them. A missing file fails the test (it is never skipped).
 */
class MountParityTest {
    private fun samples(): JSONObject {
        var dir: File? = File(System.getProperty("user.dir")!!).absoluteFile
        while (dir != null) {
            val f = File(dir, "tools/dev/parity/imu_mount.json")
            if (f.isFile) return JSONObject(f.readText(Charsets.UTF_8))
            dir = dir.parentFile
        }
        fail("tools/dev/parity/imu_mount.json not found above ${System.getProperty("user.dir")}")
        throw IllegalStateException()
    }

    private fun JSONArray.num(i: Int): Double? = if (isNull(i)) null else getDouble(i)
    private fun JSONArray.vec(i: Int): DoubleArray = getJSONArray(i).let { a -> DoubleArray(a.length()) { a.getDouble(it) } }

    /** The JSON as plain values: maps, lists, doubles, strings, booleans and null. */
    private fun plain(v: Any?): Any? = when (v) {
        null, JSONObject.NULL -> null
        is JSONObject -> v.keys().asSequence().associateWith { plain(v.get(it)) }
        is JSONArray -> (0 until v.length()).map { plain(v.get(it)) }
        is Number -> v.toDouble()
        is DoubleArray -> v.map { if (it.isNaN()) "NaN" else it }
        is List<*> -> v.map { plain(it) }
        is Map<*, *> -> v.entries.associate { (k, x) -> k.toString() to plain(x) }
        else -> v
    }

    private fun same(a: Any?, b: Any?, tol: Double): Boolean = when {
        a is Double && b is Double -> abs(a - b) <= tol * maxOf(1.0, abs(b))
        a is List<*> && b is List<*> -> a.size == b.size && a.indices.all { same(a[it], b[it], tol) }
        a is Map<*, *> && b is Map<*, *> -> a.keys == b.keys && a.keys.all { same(a[it], b[it], tol) }
        else -> a == b
    }

    private fun call(c: JSONArray): Any? = when (val fn = c.getString(0)) {
        "dot" -> Mount.dot(c.vec(1), c.vec(2))
        "norm" -> Mount.norm(c.vec(1))
        "unit" -> Mount.unit(c.vec(1))
        "cross" -> Mount.cross(c.vec(1), c.vec(2))
        "horizontal" -> Mount.horizontal(c.vec(1), c.vec(2))
        "angle_deg" -> Mount.angleDeg(c.vec(1), c.vec(2))
        else -> fail("unknown fn $fn")
    }

    private fun answers(case: JSONObject): List<Any?> {
        val out = ArrayList<Any?>()
        when (case.getString("kind")) {
            "call" -> {
                val calls = case.getJSONArray("calls")
                for (i in 0 until calls.length()) out.add(plain(call(calls.getJSONArray(i))))
            }
            "mount" -> {
                val m = Mount()
                val ops = case.getJSONArray("ops")
                for (i in 0 until ops.length()) {
                    val op = ops.getJSONArray(i)
                    when (val k = op.getString(0)) {
                        "row" -> { val a = op.vec(1); val g = op.vec(2); val s = op.num(3); repeat(op.getInt(4)) { m.onRow(a, g, s) } }
                        "fix" -> m.onFix(op.getLong(1), op.num(2), op.num(3))
                        "level" -> out.add(m.calibrateNow())
                        "clear" -> m.clearCalibration()
                        "check" -> {
                            val accels = op.getJSONArray(1)
                            out.add(plain(mapOf(
                                "up" to m.up?.copyOf(), "manual" to m.manual, "moved" to m.moved,
                                "forward_weight" to m.forwardWeight, "learned" to m.forwardLearned, "forward" to m.forward(),
                                "vehicle" to (0 until accels.length()).map { m.vehicle(accels.vec(it)) })))
                        }
                        else -> fail("unknown op $k")
                    }
                }
            }
            else -> fail("unknown kind ${case.getString("kind")}")
        }
        return out
    }

    @Test
    fun mountMatchesTheSamples() {
        val data = samples()
        assertEquals(Mount.G, data.getDouble("G"), 0.0)
        val tol = data.getDouble("tolerance")
        val cases = data.getJSONArray("cases")
        assertTrue(cases.length() >= 20)
        var compared = 0
        val failures = ArrayList<String>()
        for (i in 0 until cases.length()) {
            val case = cases.getJSONObject(i)
            val want = case.getJSONObject("expect").getJSONObject("Mount.kt")
            if (want.has("skip")) continue
            compared++
            val got = answers(case)
            val exp = plain(want.getJSONArray("results"))
            if (!same(got, exp, tol)) failures.add("${case.getString("id")}: got $got, want $exp")
        }
        assertTrue(compared > 0)
        assertEquals("", failures.joinToString("\n"))
    }

    /** Every case says, for the phone, either what it expects or why it does not apply. */
    @Test
    fun everyCaseHasAnExpectationForThePhone() {
        val cases = samples().getJSONArray("cases")
        for (i in 0 until cases.length()) {
            val want = cases.getJSONObject(i).getJSONObject("expect").optJSONObject("Mount.kt")
            assertNotNull(cases.getJSONObject(i).getString("id"), want)
            assertTrue(want!!.has("skip") || want.has("results"))
        }
    }
}
