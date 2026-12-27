package dev.olympuslabs.tokenusage

import org.json.JSONObject

val PROVIDERS = mapOf("claude" to "Claude", "codex" to "Codex")
val WINDOWS = mapOf(300 to "5-hour", 10080 to "7-day")
private const val OLD_AFTER = 12 * 60_000L
private const val DAY = 24 * 60 * 60_000L

data class Limit(val windowMinutes: Int, val percent: Int, val resetsAt: Long?)

data class Failure(val kind: String, val reason: String)

data class Usage(val readAt: Long?, val limits: List<Limit>, val failure: Failure?, val nextTryAt: Long?)

data class Timer(val days: Long, val base: Long) {
    val format = if (days == 0L) "%s" else "${days}d %s"
}

fun parse(message: String): Map<String, Usage> {
    val json = JSONObject(message)
    return PROVIDERS.keys.filterNot(json::isNull).associateWith { usage(json.getJSONObject(it)) }
}

fun merge(stored: String?, received: String): String {
    val new = JSONObject(received)
    val merged = JSONObject(stored ?: "{}")
    for (provider in parse(received).keys) {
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

private fun usage(json: JSONObject): Usage {
    val readAt = json.time("read_at")
    val limits = if (readAt == null) emptyList() else json.getJSONArray("limits").let { limits ->
        List(limits.length()) { limit(limits.getJSONObject(it)) }
    }
    return Usage(
        readAt,
        limits.filter { it.windowMinutes in WINDOWS }.sortedBy { it.windowMinutes },
        json.optJSONObject("failure")?.let { Failure(it.getString("kind"), it.getString("reason")) },
        json.time("next_try_at"),
    )
}

private fun limit(json: JSONObject) = Limit(
    json.getInt("window_minutes"),
    Math.round(json.getDouble("percent").coerceIn(0.0, 100.0)).toInt(),
    json.time("resets_at"),
)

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
