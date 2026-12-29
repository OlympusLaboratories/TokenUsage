package dev.olympuslabs.tokenusage

import android.content.Context
import android.text.format.DateFormat
import android.util.SizeF
import android.util.TypedValue
import android.view.View
import android.widget.RemoteViews
import java.time.ZoneId

private val PROVIDER_COLORS = mapOf("claude" to R.color.claude, "codex" to R.color.codex)

fun providerColor(provider: String) = PROVIDER_COLORS.getValue(provider)

class UsageViews(private val context: Context, private val now: Long) {
    private val colors = ThemeColors(context)

    fun widget(usages: Map<String, Usage>): RemoteViews {
        if (usages.isEmpty()) {
            val views = frame(R.layout.usage_widget, usages)
            views.show(R.id.no_reading, context.getString(R.string.no_reading), R.color.text, 14f)
            return views
        }
        val fontScale = context.resources.configuration.fontScale
        val columnsHeight = usages.values.maxOf {
            val credit = if (it.creditLine == null) 0f else 2 + 15 * fontScale
            9 + 30 * fontScale + it.limits.size * (8 + 15 * fontScale) + credit
        }
        return RemoteViews(
            mapOf(
                SizeF(180f, 40f) to columns(usages, fullestOnly = true, wide = false),
                SizeF(270 * fontScale, 40 * fontScale) to columns(usages, fullestOnly = true, wide = true),
                SizeF(270 * fontScale, columnsHeight) to columns(usages, fullestOnly = false, wide = true),
                SizeF(220 * fontScale, boardHeight(usages, fontScale)) to board(usages, 1f),
                SizeF(290 * fontScale, boardHeight(usages, 1.25f * fontScale)) to board(usages, 1.25f),
            ),
        )
    }

    private fun boardHeight(usages: Map<String, Usage>, scale: Float) = 41 + scale * 13 + usages.values.sumOf { usage ->
        val rows = usage.limits.size + if (usage.creditLine == null) 0 else 1
        val lines = if (statusOf(usage) == null) rows else rows + 1
        4.0 + 4 * rows + scale * (17 + 15 * lines)
    }.toFloat()

    fun provider(provider: String, usage: Usage, scale: Float): RemoteViews {
        val views = RemoteViews(context.packageName, R.layout.usage_provider)
        views.show(R.id.provider, PROVIDERS[provider], R.color.text, 14 * scale)
        views.show(R.id.plan, usage.plan, R.color.text_secondary, 14 * scale)
        val hasReset = usage.limits.any { it.resetsAt != null }
        views.show(R.id.resets_in, context.getString(R.string.resets_in).takeIf { hasReset }, R.color.text_secondary, 11 * scale)
        views.show(R.id.reason, statusOf(usage), R.color.warning, 12 * scale)
        val nextTry = usage.nextTryAt?.takeIf { usage.failure != null && it > now }
        views.show(R.id.next_try, nextTry?.let { context.getString(R.string.next_try, clock(it)) }, R.color.warning, 12 * scale)
        for (limit in usage.limits) {
            val row = RemoteViews(context.packageName, R.layout.usage_limit)
            row.show(R.id.window, WINDOWS[limit.windowMinutes], R.color.text, 12 * scale)
            row.show(R.id.percent, "${limit.percent}%", R.color.text, 12 * scale)
            row.show(R.id.time_left, timeOf(limit), R.color.text, 12 * scale)
            row.showBar(provider, limit.percent)
            views.addView(R.id.limits, row)
        }
        usage.creditLine?.let {
            val row = RemoteViews(context.packageName, R.layout.usage_credit)
            row.show(R.id.window, context.getString(R.string.credit), R.color.text, 12 * scale)
            row.show(R.id.credit, it.text, R.color.text, 12 * scale)
            if (it.percent != null) row.showBar(provider, it.percent)
            views.addView(R.id.limits, row)
        }
        return views
    }

    fun updated(usages: Collection<Usage>) = usages.mapNotNull { it.readAt }.maxOrNull()?.let {
        context.getString(R.string.updated, clock(it))
    }

    private fun board(usages: Map<String, Usage>, scale: Float): RemoteViews {
        val views = frame(R.layout.usage_widget, usages, scale)
        views.setViewVisibility(R.id.no_reading, View.GONE)
        usages.entries.forEachIndexed { index, (provider, usage) ->
            val block = provider(provider, usage, scale)
            if (index > 0) {
                block.setViewVisibility(R.id.divider, View.VISIBLE)
                colors.setTint(block, R.id.divider, "setBackgroundTintList", R.color.track)
            }
            views.addView(R.id.providers, block)
        }
        return views
    }

    private fun columns(usages: Map<String, Usage>, fullestOnly: Boolean, wide: Boolean): RemoteViews {
        val views = frame(R.layout.usage_widget_short, if (fullestOnly) emptyMap() else usages)
        for ((provider, usage) in usages) {
            val block = RemoteViews(context.packageName, R.layout.usage_provider_short)
            val warning = when {
                usage.readAt != null && isOld(usage.readAt, now) -> R.string.old
                usage.failure != null -> R.string.failed
                else -> null
            }
            block.show(R.id.provider, PROVIDERS[provider], R.color.text, if (fullestOnly) 12f else 14f)
            block.show(R.id.plan, usage.plan ?: "", R.color.text_secondary, if (fullestOnly) 12f else 14f)
            block.show(R.id.reason, warning?.let(context::getString), R.color.warning, 12f)
            for (limit in if (fullestOnly) listOfNotNull(usage.fullest) else usage.limits) {
                val row = RemoteViews(context.packageName, R.layout.usage_limit_short)
                val time = timeOf(limit)
                val left = limit.resetsAt != null && limit.resetsAt > now
                row.show(R.id.window, WINDOWS[limit.windowMinutes].takeIf { wide }, R.color.text_secondary, 12f)
                row.show(R.id.percent, "${limit.percent}%", R.color.text, 12f)
                row.show(R.id.time_left, if (wide && left) context.getString(R.string.left, time) else time, R.color.text, 12f)
                row.showBar(provider, limit.percent)
                block.addView(R.id.limits, row)
            }
            usage.creditLine?.takeUnless { fullestOnly }?.let {
                val row = RemoteViews(context.packageName, R.layout.usage_limit_short)
                row.show(R.id.window, context.getString(R.string.credit), R.color.text_secondary, 12f)
                row.show(R.id.time_left, it.short, R.color.text, 12f)
                block.addView(R.id.limits, row)
            }
            views.addView(R.id.providers, block)
        }
        return views
    }

    private fun frame(layout: Int, usages: Map<String, Usage>, scale: Float = 1f): RemoteViews {
        val views = RemoteViews(context.packageName, layout)
        views.setOnClickPendingIntent(android.R.id.background, context.openApp())
        colors.setTint(views, android.R.id.background, "setBackgroundTintList", R.color.panel)
        views.show(R.id.updated, updated(usages.values), R.color.text_secondary, 11 * scale)
        views.removeAllViews(R.id.providers)
        return views
    }

    private fun statusOf(usage: Usage): String? {
        val old = usage.readAt?.takeIf { isOld(it, now) }?.let { context.getString(R.string.old_since, clock(it)) }
        val reason = usage.failure?.let { if (it.kind == "rate_limited") context.getString(R.string.rate_limited) else it.reason }
        return listOfNotNull(old, reason).joinToString(" · ").ifEmpty { null }
    }

    private fun timeOf(limit: Limit) = when (limit.resetsAt) {
        null -> ""
        else -> timeLeft(limit.resetsAt, now) ?: context.getString(R.string.reset_passed)
    }

    private fun clock(time: Long) = clockSeenAt(now, time, ZoneId.systemDefault(), DateFormat.is24HourFormat(context))

    private fun RemoteViews.show(id: Int, text: String?, color: Int, size: Float) {
        setViewVisibility(id, if (text == null) View.GONE else View.VISIBLE)
        setTextViewText(id, text)
        setTextViewTextSize(id, TypedValue.COMPLEX_UNIT_SP, size)
        colors.setText(this, id, color)
    }

    private fun RemoteViews.showBar(provider: String, percent: Int) {
        setViewVisibility(R.id.used, View.VISIBLE)
        setProgressBar(R.id.used, 100, percent, false)
        colors.setTint(this, R.id.used, "setProgressTintList", providerColor(provider))
        colors.setTint(this, R.id.used, "setProgressBackgroundTintList", R.color.track)
    }
}
