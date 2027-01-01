package dev.olympuslabs.tokenusage

import android.Manifest
import android.app.Activity
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.ActivityNotFoundException
import android.content.ClipData
import android.content.ClipboardManager
import android.content.Context
import android.content.Intent
import android.content.SharedPreferences
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.view.View
import android.view.ViewGroup
import android.widget.Button
import android.widget.RadioGroup
import android.widget.TextView
import android.widget.Toast
import com.google.firebase.FirebaseApp
import com.google.firebase.messaging.FirebaseMessaging
import java.time.ZoneId
import kotlin.concurrent.thread

private val THEME_BUTTONS = mapOf(
    Theme.DEVICE to R.id.theme_device,
    Theme.LIGHT to R.id.theme_light,
    Theme.DARK to R.id.theme_dark,
)

fun Context.openApp(): PendingIntent =
    PendingIntent.getActivity(this, 0, Intent(this, MainActivity::class.java), PendingIntent.FLAG_IMMUTABLE)

class MainActivity : Activity() {
    private val preferences by lazy { pushPreferences() }
    private val onPushIdChange = SharedPreferences.OnSharedPreferenceChangeListener { _, _ -> showPushId() }
    private val onUsageChange = SharedPreferences.OnSharedPreferenceChangeListener { _, _ -> showUsage.run() }
    private val showUsage = Runnable { showUsage() }
    private val page by lazy { findViewById<ViewGroup>(R.id.page) }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContentView(R.layout.main)
        findViewById<RadioGroup>(R.id.theme).apply {
            check(THEME_BUTTONS.getValue(theme()))
            setOnCheckedChangeListener { _, button -> choose(THEME_BUTTONS.entries.first { it.value == button }.key) }
        }
        findViewById<TextView>(R.id.version).text = getString(R.string.version, BuildConfig.VERSION_NAME)
        thread { newerVersion(newestReleasePage(), BuildConfig.VERSION_NAME)?.let { runOnUiThread { showUpdate(it) } } }
        if (FirebaseApp.getApps(this).isNotEmpty()) {
            FirebaseMessaging.getInstance().register()
        }
    }

    override fun onStart() {
        super.onStart()
        preferences.registerOnSharedPreferenceChangeListener(onPushIdChange)
        usagePreferences().registerOnSharedPreferenceChangeListener(onUsageChange)
        showPushId()
        showUsage()
    }

    override fun onStop() {
        preferences.unregisterOnSharedPreferenceChangeListener(onPushIdChange)
        usagePreferences().unregisterOnSharedPreferenceChangeListener(onUsageChange)
        page.removeCallbacks(showUsage)
        super.onStop()
    }

    private fun showUpdate(version: String) {
        findViewById<TextView>(R.id.update_text).text = getString(R.string.update, version, BuildConfig.VERSION_NAME)
        findViewById<Button>(R.id.download).setOnClickListener {
            try {
                startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(DOWNLOAD_PAGE)))
            } catch (_: ActivityNotFoundException) {
                Toast.makeText(this, DOWNLOAD_PAGE, Toast.LENGTH_LONG).show()
            }
        }
        findViewById<View>(R.id.update).visibility = View.VISIBLE
    }

    private fun showUsage() {
        val usages = savedUsages()
        val now = System.currentTimeMillis()
        val views = UsageViews(this, now)
        findViewById<TextView>(R.id.updated).text = views.updated(usages.values) ?: getString(R.string.no_reading_yet)
        val cards = findViewById<ViewGroup>(R.id.cards)
        cards.removeAllViews()
        for ((provider, usage) in usages) {
            val card = layoutInflater.inflate(R.layout.provider_card, cards, false)
            val board = card.findViewById<ViewGroup>(R.id.board)
            board.addView(views.provider(provider, usage, 1.25f).apply(this, board))
            listOf(R.id.reason, R.id.credit).forEach { card.findViewById<TextView>(it)?.isSingleLine = false }
            showWeek(card, provider, usage.limits.find { it.windowMinutes == WEEK_MINUTES }, now)
            cards.addView(card)
        }
        page.removeCallbacks(showUsage)
        nextChangeAt(usages.values, now, ZoneId.systemDefault())?.let { page.postDelayed(showUsage, it - now) }
    }

    private fun showWeek(card: View, provider: String, limit: Limit?, now: Long) {
        val graph = card.findViewById<HistoryGraph>(R.id.graph)
        val history = limit?.history
        card.findViewById<View>(R.id.week).visibility = if (limit == null) View.GONE else View.VISIBLE
        graph.visibility = if (history == null) View.GONE else View.VISIBLE
        card.findViewById<TextView>(R.id.graph_note).text = if (history == null) {
            getString(R.string.no_history)
        } else {
            val even = evenPercent(history.start, limit.windowMinutes, now)
            val forecast = forecast(limit, now)
            graph.show(history, limit.windowMinutes, getColor(providerColor(provider)), now, forecast)
            graph.contentDescription = getString(R.string.graph, PROVIDERS[provider], limit.percent, even)
            listOfNotNull(
                getString(R.string.two_lines).takeIf { history.fiveHour.isNotEmpty() },
                getString(R.string.even_use, even),
                forecast.lastOrNull()?.let { getString(R.string.forecast, Math.round(it.y * 100)) },
            ).joinToString(" ")
        }
        val pace = limit?.let { paceAt(now, it) }
        card.findViewById<View>(R.id.pace).visibility = if (pace == null) View.GONE else View.VISIBLE
        card.findViewById<TextView>(R.id.pace).text = listOfNotNull(
            pace?.recent?.let(::recentPace),
            pace?.let { getString(R.string.even_pace, it.evenPercentPerDay) },
        ).joinToString("\n")
    }

    private fun recentPace(recent: RecentPace) = if (coversAll(recent, WEEK_MINUTES)) {
        getString(R.string.recent_pace, recent.percentPerDay)
    } else {
        getString(R.string.short_recent_pace, recent.percentPerDay, timeLeft(maxOf(recent.covers, 1), 0))
    }

    private fun showPushId() {
        val pushId = preferences.getString(PUSH_ID, null)
        findViewById<TextView>(R.id.push_id).text = pushId ?: getString(R.string.push_id_missing)
        findViewById<Button>(R.id.copy_push_id).apply {
            isEnabled = pushId != null
            setOnClickListener { copy(pushId) }
        }
    }

    private fun copy(pushId: String?) {
        getSystemService(ClipboardManager::class.java)
            .setPrimaryClip(ClipData.newPlainText(getString(R.string.push_id), pushId))
        preferences.edit().putString(COPIED_PUSH_ID, pushId).apply()
        getSystemService(NotificationManager::class.java).cancel(PUSH_ID_NOTIFICATION)
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
            requestPermissions(arrayOf(Manifest.permission.POST_NOTIFICATIONS), 0)
        } else {
            Toast.makeText(this, R.string.push_id_copied, Toast.LENGTH_SHORT).show()
        }
    }
}
