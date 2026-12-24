package jp.ecorun.logger

/**
 * Tells the pit which lines this phone counts with (ER-8-12), inside the telemetry rows: three rows
 * in a row carry LineNo 1 (control), 2 (start) and 3 (goal) with the line's place, heading and width.
 * A line that is not set is sent as its number alone, a heading not known yet is left out. The set
 * goes out at the start, when a line changes and once a minute (rows are dropped while there is no
 * link). tools/home_telemetry/live_bridge.py (PhoneLines) puts the three together again.
 */
class LineTeller(private val every: Int = 600) {
    private var sent: List<Gate?>? = null
    private var step = 0
    private var since = 0

    /** What to add to this row; call once per row. Nothing without a control line. */
    fun next(c: LapConfig): Map<String, Double?> {
        if (c.control == null) { sent = null; return emptyMap() }
        val lines = listOf(c.control, c.start, c.goal)
        if (lines != sent || since >= every) { sent = lines; step = 0; since = 0 }
        since++
        if (step >= lines.size) return emptyMap()
        val g = lines[step++]
        return mapOf("LineNo" to step.toDouble(), "LineLat" to g?.lat, "LineLon" to g?.lon,
            "LineBearing" to g?.bearing, "LineWidth" to g?.widthM)
    }
}
