package dev.olympuslabs.tokenusage

import java.io.IOException
import java.net.HttpURLConnection
import java.net.URL

const val DOWNLOAD_PAGE = "https://github.com/OlympusLaboratories/TokenUsage/releases/latest"
private const val ANSWER_MILLIS = 10_000
private val VERSION = Regex("""(\d{1,4})\.(\d{1,2})\.(\d{1,2})""")

fun newerVersion(releasePage: String?, installed: String): String? {
    val newest = releasePage?.substringAfter("/releases/tag/v", "") ?: return null
    return newest.takeIf { number(newest) > number(installed) }
}

private fun number(version: String) = VERSION.matchEntire(version)?.destructured?.let { (major, minor, patch) ->
    major.toLong() * 10_000 + minor.toLong() * 100 + patch.toLong()
} ?: -1

fun newestReleasePage(): String? = try {
    val connection = URL(DOWNLOAD_PAGE).openConnection() as HttpURLConnection
    connection.instanceFollowRedirects = false
    connection.connectTimeout = ANSWER_MILLIS
    connection.readTimeout = ANSWER_MILLIS
    try {
        connection.getHeaderField("Location")
    } finally {
        connection.disconnect()
    }
} catch (_: IOException) {
    null
}
