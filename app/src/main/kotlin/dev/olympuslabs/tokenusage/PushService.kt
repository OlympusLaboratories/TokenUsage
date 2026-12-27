package dev.olympuslabs.tokenusage

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import android.content.SharedPreferences
import android.text.format.DateFormat
import android.util.Log
import com.google.firebase.messaging.FirebaseMessagingService
import com.google.firebase.messaging.RemoteMessage
import java.time.ZoneId
import org.json.JSONException

const val PUSH_ID = "push_id"
const val COPIED_PUSH_ID = "copied_push_id"
const val PUSH_ID_NOTIFICATION = 1
private const val PUSH_ID_CHANNEL = "push_id"
private const val LIMIT_ALERT_CHANNEL = "limit_alert"
private const val SENT_AT = "sent_at"

fun Context.pushPreferences(): SharedPreferences = getSharedPreferences("push", Context.MODE_PRIVATE)

fun needsStoring(copiedId: String?, currentId: String) = copiedId != null && copiedId != currentId

class PushService : FirebaseMessagingService() {
    override fun onRegistered(installationId: String) {
        val preferences = pushPreferences()
        preferences.edit().putString(PUSH_ID, installationId).apply()
        if (needsStoring(preferences.getString(COPIED_PUSH_ID, null), installationId)) {
            notifyPushIdChanged()
        }
    }

    override fun onMessageReceived(message: RemoteMessage) {
        try {
            alertIn(message.data)?.let(::notifyLimitAlert)
        } catch (_: JSONException) {
            Log.w("PushService", "The alert message cannot be read")
        }
        val received = message.data["usage"] ?: return
        val preferences = usagePreferences()
        if (message.sentTime < preferences.getLong(SENT_AT, 0)) return
        val usage = try {
            merge(preferences.getString(USAGE, null), received)
        } catch (_: JSONException) {
            Log.w("PushService", "The usage message cannot be read")
            return
        }
        preferences.edit().putString(USAGE, usage).putLong(SENT_AT, message.sentTime).apply()
        drawUsage()
    }

    private fun notifyPushIdChanged() = show(
        null,
        PUSH_ID_NOTIFICATION,
        NotificationChannel(PUSH_ID_CHANNEL, getString(R.string.push_id_channel), NotificationManager.IMPORTANCE_HIGH),
        android.R.drawable.stat_notify_sync,
        getString(R.string.push_id_changed),
        getString(R.string.push_id_store_again),
    )

    private fun notifyLimitAlert(alert: Alert) = show(
        alert.provider,
        alert.limit.windowMinutes,
        NotificationChannel(LIMIT_ALERT_CHANNEL, getString(R.string.limit_alert_channel), NotificationManager.IMPORTANCE_HIGH),
        android.R.drawable.stat_sys_warning,
        alert.title,
        alert.text(ZoneId.systemDefault(), DateFormat.is24HourFormat(this)),
    )

    private fun show(tag: String?, id: Int, channel: NotificationChannel, icon: Int, title: String, text: String?) {
        val notifications = getSystemService(NotificationManager::class.java)
        notifications.createNotificationChannel(channel)
        val openApp = PendingIntent.getActivity(this, 0, Intent(this, MainActivity::class.java), PendingIntent.FLAG_IMMUTABLE)
        notifications.notify(
            tag,
            id,
            Notification.Builder(this, channel.id)
                .setSmallIcon(icon)
                .setContentTitle(title)
                .setContentText(text)
                .setContentIntent(openApp)
                .setAutoCancel(true)
                .build(),
        )
    }
}
