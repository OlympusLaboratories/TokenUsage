package dev.olympuslabs.tokenusage

import android.Manifest
import android.app.Activity
import android.app.NotificationManager
import android.content.ClipData
import android.content.ClipboardManager
import android.content.SharedPreferences
import android.os.Build
import android.os.Bundle
import android.widget.Button
import android.widget.TextView
import android.widget.Toast
import com.google.firebase.FirebaseApp
import com.google.firebase.messaging.FirebaseMessaging

class MainActivity : Activity() {
    private val preferences by lazy { pushPreferences() }
    private val onPushIdChange = SharedPreferences.OnSharedPreferenceChangeListener { _, _ -> showPushId() }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContentView(R.layout.main)
        if (FirebaseApp.getApps(this).isNotEmpty()) {
            FirebaseMessaging.getInstance().register()
        }
    }

    override fun onStart() {
        super.onStart()
        preferences.registerOnSharedPreferenceChangeListener(onPushIdChange)
        showPushId()
    }

    override fun onStop() {
        preferences.unregisterOnSharedPreferenceChangeListener(onPushIdChange)
        super.onStop()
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
