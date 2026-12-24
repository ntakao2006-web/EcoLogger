package jp.ecorun.logger

import kotlin.math.ceil
import kotlin.math.floor

/**
 * Burn-and-coast pacing for the four-wheeler (ER-11-21): the driver accelerates up to a "stop"
 * speed, coasts down to a "restart" speed and repeats. With the seconds each 1 km/h takes, coasting
 * and accelerating, a pair of speeds gives the average speed of the lap; [restartFor] turns it
 * around: the restart speed that makes the target average for a chosen stop speed.
 *
 * The same sums as the pit's tools/home_telemetry/glide.py, which also makes [MAJESTA] from a run's
 * log. tools/dev/parity/glide.json holds both to the same answers. No screen uses it yet.
 */
object Glide {
    /** The table's first step is 10 to 11 km/h. */
    const val FIRST_KMH = 10

    /** Seconds coasting and accelerating through each 1 km/h; the Motegi practice of 2026-10-24. */
    val MAJESTA: List<Pair<Double, Double>> = listOf(
        3.13 to 0.9, 3.5 to 0.45, 3.29 to 0.54, 3.24 to 0.43,
        3.77 to 0.39, 4.04 to 0.58, 3.89 to 0.45, 3.82 to 0.51,
        4.77 to 0.46, 3.22 to 0.44, 3.64 to 0.37, 3.5 to 0.29,
        3.13 to 0.3, 2.94 to 0.25, 3.01 to 0.25, 3.45 to 0.25,
        3.54 to 0.22, 3.19 to 0.23, 3.17 to 0.23, 2.83 to 0.22,
        2.73 to 0.23, 2.39 to 0.23, 2.37 to 0.23, 2.1 to 0.25,
        2.06 to 0.27, 1.98 to 0.32, 1.97 to 0.35, 1.92 to 0.28,
        1.97 to 0.38, 1.74 to 0.5, 1.71 to 0.33, 1.73 to 0.47,
    )

    data class Cycle(val avgKmh: Double, val seconds: Double, val metres: Double)

    /** One coast and one burn between the speeds, or null unless [stopKmh] is above [restartKmh]. */
    fun cycle(table: List<Pair<Double, Double>>, stopKmh: Double, restartKmh: Double): Cycle? {
        if (!(restartKmh >= 0 && restartKmh < stopKmh)) return null
        var seconds = 0.0; var weighted = 0.0
        for (k in floor(restartKmh).toInt() until ceil(stopKmh).toInt()) {
            val a = maxOf(restartKmh, k.toDouble()); val b = minOf(stopKmh, k + 1.0)
            if (b <= a) continue
            // Outside the table the nearest step stands in.
            val (coast, power) = table[(k - FIRST_KMH).coerceIn(0, table.size - 1)]
            val t = (b - a) * (coast + power)
            seconds += t; weighted += t * (a + b) / 2
        }
        return Cycle(weighted / seconds, seconds, weighted / 3.6)
    }

    /**
     * The restart speed that averages [targetKmh] with this [stopKmh], or null when no restart speed
     * from [FIRST_KMH] up to 1 km/h below the stop speed does (the target is too slow or too fast for it).
     */
    fun restartFor(table: List<Pair<Double, Double>>, stopKmh: Double, targetKmh: Double): Double? {
        var low = FIRST_KMH.toDouble(); var high = stopKmh - 1
        if (high <= low) return null
        if (targetKmh !in cycle(table, stopKmh, low)!!.avgKmh..cycle(table, stopKmh, high)!!.avgKmh) return null
        repeat(40) { // a higher restart always raises the average
            val middle = (low + high) / 2
            if (cycle(table, stopKmh, middle)!!.avgKmh < targetKmh) low = middle else high = middle
        }
        return (low + high) / 2
    }
}
