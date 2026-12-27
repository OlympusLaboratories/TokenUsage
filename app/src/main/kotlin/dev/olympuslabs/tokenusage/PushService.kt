package dev.olympuslabs.tokenusage

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import android.content.SharedPreferences
import com.google.firebase.messaging.FirebaseMessagingService

const val PUSH_ID = "push_id"
const val COPIED_PUSH_ID = "copied_push_id"
const val PUSH_ID_NOTIFICATION = 1
private const val PUSH_ID_CHANNEL = "push_id"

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

    private fun notifyPushIdChanged() {
        val notifications = getSystemService(NotificationManager::class.java)
        notifications.createNotificationChannel(
            NotificationChannel(PUSH_ID_CHANNEL, getString(R.string.push_id_channel), NotificationManager.IMPORTANCE_HIGH),
        )
        val openApp = PendingIntent.getActivity(this, 0, Intent(this, MainActivity::class.java), PendingIntent.FLAG_IMMUTABLE)
        notifications.notify(
            PUSH_ID_NOTIFICATION,
            Notification.Builder(this, PUSH_ID_CHANNEL)
                .setSmallIcon(android.R.drawable.stat_notify_sync)
                .setContentTitle(getString(R.string.push_id_changed))
                .setContentText(getString(R.string.push_id_store_again))
                .setContentIntent(openApp)
                .setAutoCancel(true)
                .build(),
        )
    }
}
