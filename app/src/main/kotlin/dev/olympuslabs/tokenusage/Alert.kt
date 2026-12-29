package dev.olympuslabs.tokenusage

import java.time.ZoneId
import org.json.JSONObject

data class Alert(val provider: String, val limit: Limit) {
    val title = "${PROVIDERS[provider]} ${WINDOWS[limit.windowMinutes]} limit: ${limit.percent}% used"

    fun text(zone: ZoneId, is24Hour: Boolean): String? {
        return "Resets ${clock(limit.resetsAt ?: return null, zone, is24Hour, withDay = true)}"
    }
}

fun alertIn(data: Map<String, String>): Alert? {
    val json = JSONObject(data["alert"] ?: return null)
    val alert = Alert(json.getString("provider"), limit(json))
    return alert.takeIf { it.provider in PROVIDERS && it.limit.windowMinutes in WINDOWS }
}
