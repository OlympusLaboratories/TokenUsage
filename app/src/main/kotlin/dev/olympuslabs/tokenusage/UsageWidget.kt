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
import android.util.TypedValue
import android.view.View
import android.widget.RemoteViews

const val USAGE = "usage"

class UsageWidget : AppWidgetProvider() {
    override fun onReceive(context: Context, intent: Intent) = context.drawUsage()
}

fun Context.usagePreferences(): SharedPreferences = getSharedPreferences("usage", Context.MODE_PRIVATE)

@Synchronized
fun Context.drawUsage() {
    val widgets = AppWidgetManager.getInstance(this)
    val widget = ComponentName(this, UsageWidget::class.java)
    if (widgets.getAppWidgetIds(widget).isEmpty()) return
    val usages = parse(usagePreferences().getString(USAGE, null) ?: "{}")
    val now = System.currentTimeMillis()
    val views = RemoteViews(packageName, R.layout.usage_widget)
    views.setViewVisibility(R.id.no_reading, if (usages.isEmpty()) View.VISIBLE else View.GONE)
    views.removeAllViews(R.id.providers)
    for ((provider, usage) in usages) {
        views.addView(R.id.providers, providerViews(PROVIDERS.getValue(provider), usage, now))
    }
    widgets.updateAppWidget(widget, views)
    nextChangeAt(usages.values, now)?.let { redrawAt(elapsed(it, now)) }
}

private fun elapsed(time: Long, now: Long) = SystemClock.elapsedRealtime() + time - now

private fun Context.redrawAt(elapsed: Long) {
    val alarms = getSystemService(AlarmManager::class.java)
    val redraw = PendingIntent.getBroadcast(this, 0, Intent(this, UsageWidget::class.java), PendingIntent.FLAG_IMMUTABLE)
    if (alarms.canScheduleExactAlarms()) {
        alarms.setExact(AlarmManager.ELAPSED_REALTIME, elapsed, redraw)
    } else {
        alarms.set(AlarmManager.ELAPSED_REALTIME, elapsed, redraw)
    }
}

private fun Context.providerViews(name: String, usage: Usage, now: Long): RemoteViews {
    val views = RemoteViews(packageName, R.layout.usage_provider)
    views.setTextViewText(R.id.provider, name)
    if (usage.readAt != null) {
        val timer = age(usage.readAt, now)
        if (isOld(usage.readAt, now)) {
            views.showTimer(R.id.age, timer, getString(R.string.old_age, timer.format), now)
            views.setColor(R.id.age, "setTextColor", R.color.warning)
        } else {
            views.showTimer(R.id.age, timer, getString(R.string.age, timer.format), now)
        }
    }
    if (usage.failure != null) {
        val rateLimited = usage.failure.kind == "rate_limited"
        views.setViewVisibility(R.id.failure, View.VISIBLE)
        views.setTextViewText(R.id.reason, if (rateLimited) getString(R.string.rate_limited) else usage.failure.reason)
        usage.nextTryAt?.let { countdown(it, now) }?.let {
            views.showTimer(R.id.next_try, it, getString(R.string.next_try, it.format), now)
        }
    }
    for (limit in usage.limits) {
        views.addView(R.id.limits, limitViews(limit, now))
    }
    usage.creditLine?.let { views.addView(R.id.limits, creditViews(it)) }
    return views
}

private fun Context.limitViews(limit: Limit, now: Long): RemoteViews {
    val views = RemoteViews(packageName, R.layout.usage_limit)
    views.setTextViewText(R.id.window, WINDOWS[limit.windowMinutes])
    views.setProgressBar(R.id.used, 100, limit.percent, false)
    views.setTextViewText(R.id.percent, "${limit.percent}%")
    val timer = limit.resetsAt?.let { countdown(it, now) }
    if (timer != null) {
        views.showTimer(R.id.time_left, timer, timer.format, now)
    } else {
        views.setTextViewText(R.id.time_left, if (limit.resetsAt == null) "" else getString(R.string.reset_passed))
    }
    return views
}

private fun Context.creditViews(line: CreditLine): RemoteViews {
    val views = RemoteViews(packageName, R.layout.usage_limit)
    views.setTextViewText(R.id.window, getString(R.string.credit))
    if (line.percent == null) {
        views.setViewVisibility(R.id.used, View.INVISIBLE)
    } else {
        views.setProgressBar(R.id.used, 100, line.percent, false)
    }
    views.setTextViewText(R.id.percent, line.text)
    views.setViewLayoutMargin(R.id.percent, RemoteViews.MARGIN_START, 8f, TypedValue.COMPLEX_UNIT_DIP)
    views.setViewVisibility(R.id.time_left, View.GONE)
    return views
}

private fun RemoteViews.showTimer(id: Int, timer: Timer, format: String, now: Long) {
    setChronometer(id, elapsed(timer.base, now), format, true)
    setViewVisibility(id, View.VISIBLE)
}
