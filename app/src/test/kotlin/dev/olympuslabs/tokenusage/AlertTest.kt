package dev.olympuslabs.tokenusage

import java.io.File
import java.time.ZoneId
import java.time.ZoneOffset
import org.json.JSONException
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertThrows
import org.junit.Test

private const val SUNDAY_14_30 = 1_798_381_800L

class AlertTest {
    private fun alert(provider: String = "claude", windowMinutes: Int = 300, resetsAt: Long? = SUNDAY_14_30) = mapOf(
        "alert" to """{"provider": "$provider", "window_minutes": $windowMinutes, "percent": 90.4, "resets_at": $resetsAt}""",
    )

    @Test
    fun theAlertNamesTheLimitThePercentAndTheResetTime() {
        val alert = alertIn(alert())!!
        assertEquals("Claude 5-hour limit: 90% used", alert.title)
        assertEquals("Resets Sun 14:30", alert.text(ZoneOffset.UTC, is24Hour = true))
    }

    @Test
    fun theAlertNamesTheOtherProviderAndWindow() {
        assertEquals("Codex 7-day limit: 90% used", alertIn(alert("codex", 10080))?.title)
    }

    @Test
    fun theResetTimeFollowsTheClockStyleAndTheTimeZone() {
        val alert = alertIn(alert())!!
        assertEquals("Resets Sun 2:30 PM", alert.text(ZoneOffset.UTC, is24Hour = false))
        assertEquals("Resets Mon 03:30", alert.text(ZoneId.of("Pacific/Auckland"), is24Hour = true))
    }

    @Test
    fun anAlertWithoutAResetTimeHasOnlyATitle() {
        val alert = alertIn(alert(resetsAt = null))!!
        assertEquals("Claude 5-hour limit: 90% used", alert.title)
        assertNull(alert.text(ZoneOffset.UTC, is24Hour = true))
    }

    @Test
    fun aReadingIsNoAlert() {
        val reading = """{"claude": {"read_at": 1, "limits": [{"window_minutes": 300, "percent": 95.0}]}, "codex": {}}"""
        assertNull(alertIn(mapOf("usage" to reading)))
    }

    @Test
    fun anUnknownProviderOrWindowIsIgnored() {
        assertNull(alertIn(alert(provider = "other")))
        assertNull(alertIn(alert(windowMinutes = 60)))
    }

    @Test
    fun anAlertThatCannotBeReadIsRefused() {
        val unreadable = listOf(
            "",
            "[]",
            """{"window_minutes": 300, "percent": 90.0}""",
            """{"provider": "claude", "percent": 90.0}""",
            """{"provider": "claude", "window_minutes": 300}""",
            """{"provider": "claude", "window_minutes": 300, "percent": "NaN"}""",
        )
        for (alert in unreadable) {
            assertThrows(alert, JSONException::class.java) { alertIn(mapOf("alert" to alert)) }
        }
    }

    @Test
    fun theExampleInTheFormatPageCanBeRead() {
        val example = Regex("""\{"provider".*""").findAll(File("../docs/push-message.md").readText()).single().value
        val alert = alertIn(mapOf("alert" to example))!!
        assertEquals("Claude 5-hour limit: 90% used", alert.title)
        assertEquals("Resets Sun 06:30", alert.text(ZoneOffset.UTC, is24Hour = true))
    }
}
