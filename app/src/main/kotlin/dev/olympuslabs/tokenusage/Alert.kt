package dev.olympuslabs.tokenusage

import java.time.Instant
import java.time.ZoneId
import java.time.format.DateTimeFormatter
import java.util.Locale
import org.json.JSONObject

data class Alert(val provider: String, val limit: Limit) {
    val title = "${PROVIDERS[provider]} ${WINDOWS[limit.windowMinutes]} limit: ${limit.percent}% used"

    fun text(zone: ZoneId, is24Hour: Boolean): String? {
        val resetsAt = Instant.ofEpochMilli(limit.resetsAt ?: return null).atZone(zone)
        val clock = if (is24Hour) "HH:mm" else "h:mm a"
        return "Resets ${DateTimeFormatter.ofPattern("EEE $clock", Locale.ENGLISH).format(resetsAt)}"
    }
}

fun alertIn(data: Map<String, String>): Alert? {
    val json = JSONObject(data["alert"] ?: return null)
    val alert = Alert(json.getString("provider"), limit(json))
    return alert.takeIf { it.provider in PROVIDERS && it.limit.windowMinutes in WINDOWS }
}
