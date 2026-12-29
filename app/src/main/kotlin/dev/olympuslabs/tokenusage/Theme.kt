package dev.olympuslabs.tokenusage

import android.app.UiModeManager
import android.content.Context
import android.content.SharedPreferences
import android.content.res.ColorStateList
import android.content.res.Configuration
import android.widget.RemoteViews

private const val THEME = "theme"

enum class Theme(val nightMode: Int) {
    DEVICE(UiModeManager.MODE_NIGHT_AUTO),
    LIGHT(UiModeManager.MODE_NIGHT_NO),
    DARK(UiModeManager.MODE_NIGHT_YES),
}

fun themeNamed(name: String?) = Theme.entries.find { it.name == name } ?: Theme.DEVICE

fun <T> Theme.onLightAndDarkDevice(light: T, dark: T): Pair<T, T> = when (this) {
    Theme.DEVICE -> light to dark
    Theme.LIGHT -> light to light
    Theme.DARK -> dark to dark
}

private fun Context.settings(): SharedPreferences = getSharedPreferences("settings", Context.MODE_PRIVATE)

fun Context.theme() = themeNamed(settings().getString(THEME, null))

fun Context.choose(theme: Theme) {
    settings().edit().putString(THEME, theme.name).apply()
    getSystemService(UiModeManager::class.java).setApplicationNightMode(theme.nightMode)
    drawUsage()
}

class ThemeColors(private val context: Context) {
    private val theme = context.theme()
    private val light = inNightMode(Configuration.UI_MODE_NIGHT_NO)
    private val dark = inNightMode(Configuration.UI_MODE_NIGHT_YES)

    fun setText(views: RemoteViews, id: Int, color: Int) {
        val (day, night) = colors(color)
        views.setColorInt(id, "setTextColor", day, night)
    }

    fun setTint(views: RemoteViews, id: Int, method: String, color: Int) {
        val (day, night) = colors(color)
        views.setColorStateList(id, method, ColorStateList.valueOf(day), ColorStateList.valueOf(night))
    }

    private fun colors(color: Int) = theme.onLightAndDarkDevice(light.getColor(color), dark.getColor(color))

    private fun inNightMode(mode: Int): Context {
        val configuration = Configuration(context.resources.configuration)
        configuration.uiMode = configuration.uiMode and Configuration.UI_MODE_NIGHT_MASK.inv() or mode
        return context.createConfigurationContext(configuration)
    }
}
