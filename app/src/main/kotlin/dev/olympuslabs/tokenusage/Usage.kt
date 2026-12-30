package dev.olympuslabs.tokenusage

import java.text.NumberFormat
import java.time.Instant
import java.time.LocalDate
import java.time.LocalTime
import java.time.ZoneId
import java.time.format.DateTimeFormatter
import java.time.format.TextStyle
import java.util.Locale
import org.json.JSONArray
import org.json.JSONException
import org.json.JSONObject

val PROVIDERS = mapOf("claude" to "Claude", "codex" to "Codex")
const val WEEK_MINUTES = 10080
val WINDOWS = mapOf(300 to "5-hour", WEEK_MINUTES to "7-day")
private const val MINUTE = 60_000L
private const val HOUR = 60 * MINUTE
private const val DAY = 24 * HOUR
private const val OLD_AFTER = 12 * MINUTE
private const val SHOWN_STEP = 5 * MINUTE
private const val FIVE_HOURS = 5
private const val RECENT_PART = 7
private const val END_OF_YEAR_9999 = 253_402_300_799

data class Point(val x: Float, val y: Float)

data class Day(val name: String, val midnight: Float, val noon: Float)

data class History(val start: Long, val step: Long, val percents: List<Float?>, val fiveHour: List<History> = emptyList())

data class RecentPace(val percentPerDay: Int, val covers: Long, val percentAtReset: Int)

data class Pace(val evenPercentPerDay: Int, val recent: RecentPace? = null)

data class Limit(
    val windowMinutes: Int,
    val percent: Int,
    val resetsAt: Long?,
    val history: History? = null,
    val pace: Pace? = null,
)

data class Failure(val kind: String, val reason: String)

data class CreditLine(val text: String, val percent: Int? = null, val short: String = text)

data class Usage(
    val readAt: Long?,
    val limits: List<Limit>,
    val failure: Failure?,
    val nextTryAt: Long?,
    val creditLine: CreditLine? = null,
    val plan: String? = null,
) {
    val fullest get() = limits.maxByOrNull { it.percent }
}

private data class Amount(val value: Double, val unit: String) {
    override fun toString() = when (unit) {
        "credits" -> NumberFormat.getInstance(Locale.US).format(value) + " credits"
        "USD" -> "$%,.2f".format(Locale.US, value)
        else -> "%,.2f".format(Locale.US, value) + " $unit"
    }
}

fun parse(message: String, refuseUnreadable: Boolean = false): Map<String, Usage> {
    val json = JSONObject(message)
    return PROVIDERS.keys.filterNot(json::isNull).associateWith { usage(it, json.getJSONObject(it), refuseUnreadable) }
}

fun merge(stored: String?, received: String): String {
    val new = JSONObject(received)
    val merged = JSONObject(stored ?: "{}")
    for (provider in parse(received, refuseUnreadable = true).keys) {
        val entry = new.getJSONObject(provider)
        val kept = merged.optJSONObject(provider)
        if (kept != null && entry.isNull("read_at")) {
            kept.put("failure", entry.opt("failure"))
            kept.put("next_try_at", entry.opt("next_try_at"))
        } else {
            merged.put(provider, entry)
        }
    }
    return merged.toString()
}

private fun usage(provider: String, json: JSONObject, refuseUnreadable: Boolean): Usage {
    val readAt = json.time("read_at")
    val limits = if (readAt == null) emptyList() else json.getJSONArray("limits").let { limits ->
        List(limits.length()) { index -> orNull(refuseUnreadable) { limit(limits.getJSONObject(index), refuseUnreadable) } }
    }.filterNotNull().filter { it.windowMinutes in WINDOWS }.sortedBy { it.windowMinutes }
    val creditLine = orNull(refuseUnreadable) { json.optJSONObject("credits")?.let { creditLine(provider, it) } }
    return Usage(
        readAt,
        limits,
        json.optJSONObject("failure")?.let { Failure(it.getString("kind"), it.getString("reason")) },
        json.time("next_try_at"),
        creditLine?.takeIf { limits.any { it.percent == 100 } },
        json.optString("plan").takeIf { !json.isNull("plan") },
    )
}

private fun <T> orNull(refuseUnreadable: Boolean, read: () -> T?): T? = try {
    read()
} catch (error: JSONException) {
    if (refuseUnreadable) throw error
    null
}

private fun creditLine(provider: String, credits: JSONObject): CreditLine? {
    val left = credits.amount("left")
    val total = credits.amount("total")?.takeIf { it.value > 0 }
    val spent = credits.amount("spent")
    val cap = credits.amount("cap")?.takeIf { it.value > 0 }
    return when {
        provider == "codex" -> left?.takeIf { it.value > 0 }?.let {
            CreditLine("$it left", if (spent != null && cap != null) percent(spent.value / cap.value * 100) else null)
        }
        left == null -> spent?.let { CreditLine("$it spent") }
        total == null -> CreditLine("$left left")
        else -> percent((total.value - left.value) / total.value * 100).let { CreditLine("$it% ($left left of $total)", it, "$left left") }
    }
}

private fun JSONObject.amount(name: String) = optJSONObject(name)?.let {
    Amount(it.finite("value"), it.getString("unit"))
}

private fun JSONObject.finite(name: String) = finite(name, getDouble(name))

private fun JSONObject.rounded(name: String) = Math.round(finite(name)).toInt()

private fun finite(name: String, value: Double) = value.also {
    if (!it.isFinite()) throw JSONException("The $name is not a finite number")
}

fun limit(json: JSONObject, refuseUnreadable: Boolean = false): Limit {
    val windowMinutes = json.getInt("window_minutes")
    val week = json.takeIf { windowMinutes == WEEK_MINUTES }
    return Limit(
        windowMinutes,
        percent(json.finite("percent")),
        json.time("resets_at"),
        orNull(refuseUnreadable) { week?.optJSONObject("history")?.let(::history) },
        orNull(refuseUnreadable) { week?.optJSONObject("pace")?.let(::pace) },
    )
}

private fun pace(json: JSONObject) = Pace(
    json.getJSONObject("even").rounded("percent_per_day"),
    json.optJSONObject("recent")?.let {
        RecentPace(
            it.rounded("percent_per_day"),
            it.within("covers_minutes", 0L..WEEK_MINUTES) * MINUTE,
            it.rounded("percent_at_reset"),
        )
    },
)

private fun history(json: JSONObject): History {
    val start = json.within("start", 0..END_OF_YEAR_9999) * 1000
    val fiveHour = if (json.isNull("five_hour")) JSONArray() else json.getJSONArray("five_hour")
    return History(
        start,
        json.within("step_minutes", 1L..WEEK_MINUTES) * MINUTE,
        json.getJSONArray("percents").percents(),
        List(fiveHour.length()) { fiveHourWindow(fiveHour.getJSONArray(it), start) },
    )
}

private fun fiveHourWindow(json: JSONArray, weekStart: Long): History {
    val start = within("five_hour", json.getLong(0), -FIVE_HOURS * 60L..WEEK_MINUTES)
    val percents = json.percents().drop(1).map { it?.takeIf { percent -> percent > 0 } }
    within("five_hour", percents.size.toLong(), 1L..FIVE_HOURS)
    return History(weekStart + start * MINUTE, HOUR, percents)
}

private fun JSONArray.percents() = List(length()) { index ->
    if (isNull(index)) null else finite("history", getDouble(index)).coerceIn(0.0, 100.0).toFloat()
}

private fun JSONObject.within(name: String, range: LongRange) = within(name, getLong(name), range)

private fun within(name: String, value: Long, range: LongRange) = value.also {
    if (it !in range) throw JSONException("The $name is out of range")
}

private fun percent(value: Double) = Math.round(value.coerceIn(0.0, 100.0)).toInt()

private fun JSONObject.time(name: String) = if (isNull(name)) null else getLong(name) * 1000

fun isOld(readAt: Long, now: Long) = now - readAt > OLD_AFTER

fun timeLeft(until: Long, now: Long): String? {
    val left = until - now
    val hours = left % DAY / HOUR
    val minutes = left % HOUR / SHOWN_STEP * SHOWN_STEP / MINUTE
    return when {
        left <= 0 -> null
        left >= DAY -> "${left / DAY}d ${hours}h"
        left >= HOUR -> "${hours}h ${minutes}m"
        left >= SHOWN_STEP -> "${minutes}m"
        else -> "<5m"
    }
}

fun clock(time: Long, zone: ZoneId, is24Hour: Boolean, withDay: Boolean): String {
    val pattern = (if (withDay) "EEE " else "") + if (is24Hour) "HH:mm" else "h:mm a"
    return DateTimeFormatter.ofPattern(pattern, Locale.ENGLISH).format(Instant.ofEpochMilli(time).atZone(zone))
}

fun clockSeenAt(now: Long, time: Long, zone: ZoneId, is24Hour: Boolean) =
    clock(time, zone, is24Hour, withDay = date(time, zone) != date(now, zone))

private fun date(time: Long, zone: ZoneId): LocalDate = Instant.ofEpochMilli(time).atZone(zone).toLocalDate()

fun nextChangeAt(usages: Collection<Usage>, now: Long, zone: ZoneId): Long? {
    val shownTimes = usages.flatMap { listOfNotNull(it.readAt, it.nextTryAt.takeIf { _ -> it.failure != null }) }
    val midnight = date(now, zone).plusDays(1).atStartOfDay(zone).toInstant().toEpochMilli().takeIf { shownTimes.isNotEmpty() }
    val timesLeft = usages.flatMap { it.limits }.mapNotNull { it.resetsAt }.filter { it > now }.map { nextStep(it, now) }
    val fiveHourEnds = usages.flatMap { it.limits }.flatMap { it.history?.fiveHour.orEmpty() }.map(::endOf)
    val oldAt = usages.mapNotNull { it.readAt }.map { it + OLD_AFTER + 1 }
    return (timesLeft + fiveHourEnds + oldAt + shownTimes + listOfNotNull(midnight)).filter { it > now }.minOrNull()
}

private fun nextStep(until: Long, now: Long): Long {
    val left = until - now
    val step = if (left >= DAY) HOUR else SHOWN_STEP
    return if (left < step) until else until - left / step * step + 1
}

fun evenPercent(start: Long, windowMinutes: Int, now: Long) = percent((now - start) * 100.0 / (windowMinutes * MINUTE))

fun lines(history: History, windowMinutes: Int, graphStart: Long = history.start): List<List<Point>> {
    val lines = mutableListOf(mutableListOf<Point>())
    history.percents.forEachIndexed { index, percent ->
        if (percent == null) {
            lines += mutableListOf<Point>()
        } else {
            lines.last() += Point((history.start - graphStart + index * history.step).toFloat() / (windowMinutes * MINUTE), percent / 100)
        }
    }
    return lines.filter { it.isNotEmpty() }
}

fun paceAt(now: Long, limit: Limit) = limit.pace?.takeIf { limit.resetsAt != null && now < limit.resetsAt }

fun coversAll(recent: RecentPace, windowMinutes: Int) = recent.covers * RECENT_PART >= windowMinutes * MINUTE

fun forecast(limit: Limit, now: Long): List<Point> {
    val recent = paceAt(now, limit)?.recent?.takeIf { coversAll(it, limit.windowMinutes) }
    val newest = limit.history?.let { lines(it, limit.windowMinutes) }?.lastOrNull()?.last()
    if (recent == null || newest == null || limit.resetsAt == null) return emptyList()
    val nowX = 1 - (limit.resetsAt - now).toFloat() / (limit.windowMinutes * MINUTE)
    val from = if (newest.x < 1) newest else newest.copy(x = nowX)
    return listOf(from, Point(1f, recent.percentAtReset / 100f))
}

private fun endOf(fiveHour: History) = fiveHour.start + FIVE_HOURS * HOUR

fun fiveHourLines(week: History, windowMinutes: Int, now: Long): List<List<Point>> = week.fiveHour.flatMap { window ->
    val percentAtStart = window.percents.first()?.let { 0f }
    val lines = lines(window.copy(percents = listOf(percentAtStart) + window.percents), windowMinutes, week.start)
    val isComplete = window.percents.getOrNull(FIVE_HOURS - 1) != null
    if (isComplete && endOf(window) <= now) {
        lines.dropLast(1) + listOf(lines.last() + lines.last().last().copy(y = 0f))
    } else {
        lines
    }
}

fun days(start: Long, windowMinutes: Int, zone: ZoneId): List<Day> {
    val window = windowMinutes * MINUTE
    fun place(date: LocalDate, time: LocalTime) =
        (date.atTime(time).atZone(zone).toInstant().toEpochMilli() - start).toFloat() / window
    return generateSequence(date(start, zone)) { it.plusDays(1) }
        .takeWhile { it <= date(start + window, zone) }
        .map { Day(it.dayOfWeek.getDisplayName(TextStyle.SHORT, Locale.ENGLISH), place(it, LocalTime.MIDNIGHT), place(it, LocalTime.NOON)) }
        .toList()
}
