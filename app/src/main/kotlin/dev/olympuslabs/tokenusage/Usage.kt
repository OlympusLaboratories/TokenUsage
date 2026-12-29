package dev.olympuslabs.tokenusage

import java.text.NumberFormat
import java.util.Locale
import org.json.JSONException
import org.json.JSONObject

val PROVIDERS = mapOf("claude" to "Claude", "codex" to "Codex")
val WINDOWS = mapOf(300 to "5-hour", 10080 to "7-day")
private const val OLD_AFTER = 12 * 60_000L
private const val DAY = 24 * 60 * 60_000L

data class Limit(val windowMinutes: Int, val percent: Int, val resetsAt: Long?)

data class Failure(val kind: String, val reason: String)

data class CreditLine(val text: String, val percent: Int? = null)

data class Usage(
    val readAt: Long?,
    val limits: List<Limit>,
    val failure: Failure?,
    val nextTryAt: Long?,
    val creditLine: CreditLine? = null,
)

private data class Amount(val value: Double, val unit: String) {
    override fun toString() = when (unit) {
        "credits" -> NumberFormat.getInstance(Locale.US).format(value) + " credits"
        "USD" -> "$%,.2f".format(Locale.US, value)
        else -> "%,.2f".format(Locale.US, value) + " $unit"
    }
}

data class Timer(val days: Long, val base: Long) {
    val format = if (days == 0L) "%s" else "${days}d %s"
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
        List(limits.length()) { index -> orNull(refuseUnreadable) { limit(limits.getJSONObject(index)) } }
    }.filterNotNull().filter { it.windowMinutes in WINDOWS }.sortedBy { it.windowMinutes }
    val creditLine = orNull(refuseUnreadable) { json.optJSONObject("credits")?.let { creditLine(provider, it) } }
    return Usage(
        readAt,
        limits,
        json.optJSONObject("failure")?.let { Failure(it.getString("kind"), it.getString("reason")) },
        json.time("next_try_at"),
        creditLine?.takeIf { limits.any { it.percent == 100 } },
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
        else -> percent((total.value - left.value) / total.value * 100).let { CreditLine("$it% ($left left of $total)", it) }
    }
}

private fun JSONObject.amount(name: String) = optJSONObject(name)?.let {
    Amount(it.finite("value"), it.getString("unit"))
}

private fun JSONObject.finite(name: String) = getDouble(name).also {
    if (!it.isFinite()) throw JSONException("The $name is not a finite number")
}

fun limit(json: JSONObject) = Limit(
    json.getInt("window_minutes"),
    percent(json.finite("percent")),
    json.time("resets_at"),
)

private fun percent(value: Double) = Math.round(value.coerceIn(0.0, 100.0)).toInt()

private fun JSONObject.time(name: String) = if (isNull(name)) null else getLong(name) * 1000

fun isOld(readAt: Long, now: Long) = now - readAt > OLD_AFTER

fun age(readAt: Long, now: Long): Timer {
    val start = minOf(readAt, now)
    val days = (now - start) / DAY
    return Timer(days, start + days * DAY)
}

fun countdown(until: Long, now: Long): Timer? {
    if (now >= until) return null
    val days = (until - now - 1) / DAY
    return Timer(days, until - days * DAY)
}

fun nextChangeAt(usages: Collection<Usage>, now: Long): Long? = usages.flatMap { usage ->
    val countdowns = usage.limits.map { it.resetsAt } + usage.nextTryAt.takeIf { usage.failure != null }
    countdowns.filterNotNull().mapNotNull { countdown(it, now)?.base } +
        listOfNotNull(usage.readAt).flatMap { listOf(it + OLD_AFTER + 1, age(it, now).base + DAY) }
}.filter { it > now }.minOrNull()
