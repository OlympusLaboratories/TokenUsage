package dev.olympuslabs.tokenusage

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

private const val RELEASES = "https://github.com/OlympusLaboratories/TokenUsage/releases"

class UpdateTest {
    private fun newer(tag: String, installed: String) = newerVersion("$RELEASES/tag/$tag", installed)

    @Test
    fun onlyAHigherVersionIsNewer() {
        assertEquals("0.7.1", newer("v0.7.1", "0.7.0"))
        assertEquals("0.10.0", newer("v0.10.0", "0.9.9"))
        assertEquals("1.0.0", newer("v1.0.0", "0.99.99"))
        assertNull(newer("v0.7.0", "0.7.0"))
        assertNull(newer("v0.6.9", "0.7.0"))
    }

    @Test
    fun aPageThatNamesNoVersionIsNoUpdate() {
        for (page in listOf(null, "", RELEASES, "$RELEASES/tag/nightly", "$RELEASES/tag/v2", "https://github.com/login")) {
            assertNull(page, newerVersion(page, "0.7.0"))
        }
    }

    @Test
    fun aVersionThatTheAppCannotHaveIsNoUpdate() {
        for (tag in listOf("v0.7.100", "v0.100.0", "v10000.0.0", "v99999999999999999999.0.0")) {
            assertNull(tag, newer(tag, "0.7.0"))
        }
    }
}
