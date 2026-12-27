package dev.olympuslabs.tokenusage

import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class PushIdTest {
    @Test
    fun aChangedIdNeedsStoring() {
        assertTrue(needsStoring(copiedId = "old", currentId = "new"))
    }

    @Test
    fun theCopiedIdDoesNotNeedStoring() {
        assertFalse(needsStoring(copiedId = "same", currentId = "same"))
    }

    @Test
    fun aStrangerWhoNeverCopiedIsNotAsked() {
        assertFalse(needsStoring(copiedId = null, currentId = "new"))
    }
}
