package ch.nnclean.approve.push

import android.Manifest
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.os.Build
import androidx.core.app.NotificationCompat
import androidx.core.app.NotificationManagerCompat
import androidx.core.content.ContextCompat
import ch.nnclean.approve.MainActivity
import ch.nnclean.approve.R
import ch.nnclean.approve.data.PostIds
import com.google.firebase.FirebaseApp
import com.google.firebase.messaging.FirebaseMessaging
import com.google.firebase.messaging.FirebaseMessagingService
import com.google.firebase.messaging.RemoteMessage

/**
 * Weekly "new draft" push (generator/notify.py). The message carries only a post ID; it can open a
 * preview and nothing else, so a spoofed message could not approve or change anything.
 */
object Push {
    /** Must match generator/config.json notify.topic / notify.channel_id. */
    const val TOPIC = "nnclean-posts"
    const val CHANNEL = "posts"
    const val EXTRA_POST_ID = "post_id"

    /** False when the APK was built without google-services.json. */
    fun available(context: Context): Boolean = FirebaseApp.getApps(context).isNotEmpty()

    fun setUp(context: Context) {
        createChannel(context)
        if (available(context)) FirebaseMessaging.getInstance().subscribeToTopic(TOPIC)
    }

    fun createChannel(context: Context) {
        val channel = NotificationChannel(CHANNEL, "Neue Beiträge", NotificationManager.IMPORTANCE_HIGH)
            .apply { description = "Wöchentlicher Entwurf wartet auf Freigabe" }
        context.getSystemService(NotificationManager::class.java).createNotificationChannel(channel)
    }

    fun needsPermission(context: Context): Boolean =
        Build.VERSION.SDK_INT >= 33 &&
            ContextCompat.checkSelfPermission(context, Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED

    /** Post ID from a notification tap (validated: it comes from outside the app). */
    fun postIdFrom(intent: Intent?): String? = intent?.getStringExtra(EXTRA_POST_ID)?.takeIf { PostIds.isValid(it) }

    fun show(context: Context, postId: String, title: String, body: String) {
        if (needsPermission(context)) return
        val open = Intent(context, MainActivity::class.java)
            .addFlags(Intent.FLAG_ACTIVITY_SINGLE_TOP or Intent.FLAG_ACTIVITY_CLEAR_TOP)
            .putExtra(EXTRA_POST_ID, postId)
        val pending = PendingIntent.getActivity(context, postId.hashCode(), open,
            PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT)
        val n = NotificationCompat.Builder(context, CHANNEL)
            .setSmallIcon(R.drawable.ic_notification)
            .setContentTitle(title)
            .setContentText(body)
            .setAutoCancel(true)
            .setContentIntent(pending)
            .setPriority(NotificationCompat.PRIORITY_HIGH)
            .build()
        try {
            NotificationManagerCompat.from(context).notify("post-$postId", 1, n)
        } catch (_: SecurityException) { // permission revoked in the meantime
        }
    }
}

class PushService : FirebaseMessagingService() {
    /** Called when the app is in the foreground (in the background Android shows the notification itself). */
    override fun onMessageReceived(message: RemoteMessage) {
        val postId = message.data[Push.EXTRA_POST_ID]?.takeIf { PostIds.isValid(it) } ?: return
        Push.show(this, postId, message.notification?.title ?: "Neuer Beitrag zur Freigabe",
            message.notification?.body ?: "Ein Beitrag wartet auf Ihre Freigabe.")
    }

    // No onNewToken: topic messaging, so no device token is stored anywhere.
}
