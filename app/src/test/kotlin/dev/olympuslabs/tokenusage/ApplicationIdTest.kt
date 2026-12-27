package dev.olympuslabs.tokenusage

import org.junit.Assert.assertEquals
import org.junit.Test

class ApplicationIdTest {
    @Test
    fun applicationIdStaysTheSame() {
        assertEquals("dev.olympuslabs.tokenusage", BuildConfig.APPLICATION_ID)
    }
}
