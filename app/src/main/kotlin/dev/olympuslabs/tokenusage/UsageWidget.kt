package dev.olympuslabs.tokenusage

import android.app.AlarmManager
import android.app.PendingIntent
import android.appwidget.AppWidgetManager
import android.appwidget.AppWidgetProvider
import android.content.ComponentName
import android.content.Context
import android.content.Intent
import android.content.SharedPreferences
import android.os.SystemClock
import java.time.ZoneId

const val USAGE = "usage"

class UsageWidget : AppWidgetProvider() {
    override fun onReceive(context: Context, intent: Intent) = context.drawUsage()
}

fun Context.usagePreferences(): SharedPreferences = getSharedPreferences("usage", Context.MODE_PRIVATE)

fun Context.savedUsages() = parse(usagePreferences().getString(USAGE, null) ?: "{}")

@Synchronized
fun Context.drawUsage() {
    val widgets = AppWidgetManager.getInstance(this)
    val widget = ComponentName(this, UsageWidget::class.java)
    if (widgets.getAppWidgetIds(widget).isEmpty()) return
    val usages = savedUsages()
    val now = System.currentTimeMillis()
    widgets.updateAppWidget(widget, UsageViews(this, now).widget(usages))
    nextChangeAt(usages.values, now, ZoneId.systemDefault())?.let { redrawAt(SystemClock.elapsedRealtime() + it - now) }
}

private fun Context.redrawAt(elapsed: Long) {
    val alarms = getSystemService(AlarmManager::class.java)
    val redraw = PendingIntent.getBroadcast(this, 0, Intent(this, UsageWidget::class.java), PendingIntent.FLAG_IMMUTABLE)
    if (alarms.canScheduleExactAlarms()) {
        alarms.setExact(AlarmManager.ELAPSED_REALTIME, elapsed, redraw)
    } else {
        alarms.set(AlarmManager.ELAPSED_REALTIME, elapsed, redraw)
    }
}
