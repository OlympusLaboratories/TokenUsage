package dev.olympuslabs.tokenusage

import org.junit.Assert.assertEquals
import org.junit.Test

class ThemeTest {
    @Test
    fun onlyMatchDeviceDiffersBetweenALightAndADarkDevice() {
        assertEquals("light" to "dark", Theme.DEVICE.onLightAndDarkDevice("light", "dark"))
        assertEquals("light" to "light", Theme.LIGHT.onLightAndDarkDevice("light", "dark"))
        assertEquals("dark" to "dark", Theme.DARK.onLightAndDarkDevice("light", "dark"))
    }

    @Test
    fun aSavedThemeIsReadAndAnUnknownOneMatchesTheDevice() {
        for (theme in Theme.entries) assertEquals(theme, themeNamed(theme.name))
        for (name in listOf(null, "", "BLUE")) assertEquals(Theme.DEVICE, themeNamed(name))
    }
}
