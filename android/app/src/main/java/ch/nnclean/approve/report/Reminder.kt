package ch.nnclean.approve.report

import android.app.AlarmManager
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.os.Build
import androidx.core.app.NotificationCompat
import androidx.core.app.NotificationManagerCompat
import ch.nnclean.approve.MainActivity
import ch.nnclean.approve.R
import ch.nnclean.approve.push.Push
import java.time.LocalDate
import java.time.LocalTime
import java.time.ZonedDateTime

/** Daily "please fill in the report" notification. Runs on the phone alone: no server, no Firebase. */
object Reminder {
    private const val CHANNEL = "report"
    private const val EXTRA_OPEN = "open_report"
    const val ACTION_FIRE = "ch.nnclean.approve.REPORT_REMINDER"

    /** Sets the next alarm, or removes it if the reminder is off. Safe to call at any time. */
    fun schedule(context: Context) {
        val store = ReportStore(context)
        val alarms = context.getSystemService(AlarmManager::class.java)
        val fire = PendingIntent.getBroadcast(context, 0, Intent(context, ReminderReceiver::class.java).setAction(ACTION_FIRE),
            PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT)
        if (!store.configured || !store.reminderOn) {
            alarms.cancel(fire)
            return
        }
        val at = nextAt(ZonedDateTime.now(), store.reminderTime).toInstant().toEpochMilli()
        // Without the exact-alarm permission Android may deliver up to an hour late.
        if (Build.VERSION.SDK_INT < 31 || alarms.canScheduleExactAlarms())
            alarms.setExactAndAllowWhileIdle(AlarmManager.RTC_WAKEUP, at, fire)
        else alarms.setAndAllowWhileIdle(AlarmManager.RTC_WAKEUP, at, fire)
    }

    fun nextAt(now: ZonedDateTime, time: LocalTime): ZonedDateTime {
        val today = now.toLocalDate().atTime(time).atZone(now.zone)
        return if (today.isAfter(now)) today else now.toLocalDate().plusDays(1).atTime(time).atZone(now.zone)
    }

    fun opensReport(intent: Intent?): Boolean = intent?.getBooleanExtra(EXTRA_OPEN, false) == true

    fun show(context: Context) {
        val store = ReportStore(context)
        if (!store.configured || !store.reminderOn || store.doneOn == LocalDate.now().toString()) return
        if (Push.needsPermission(context)) return
        val manager = context.getSystemService(NotificationManager::class.java)
        manager.createNotificationChannel(NotificationChannel(CHANNEL, "Tagesrapport", NotificationManager.IMPORTANCE_HIGH)
            .apply { description = "Tägliche Erinnerung an den Tagesrapport" })
        val open = Intent(context, MainActivity::class.java)
            .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_SINGLE_TOP or Intent.FLAG_ACTIVITY_CLEAR_TOP)
            .setAction(ACTION_FIRE) // keeps this PendingIntent apart from the ones for posts
            .putExtra(EXTRA_OPEN, true)
        val n = NotificationCompat.Builder(context, CHANNEL)
            .setSmallIcon(R.drawable.ic_notification)
            .setContentTitle("Tagesrapport ausfüllen")
            .setContentText("Bitte die Arbeiten von heute eintragen.")
            .setAutoCancel(true)
            .setContentIntent(PendingIntent.getActivity(context, 0, open,
                PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT))
            .setPriority(NotificationCompat.PRIORITY_HIGH)
            .build()
        try {
            NotificationManagerCompat.from(context).notify(CHANNEL, 1, n)
        } catch (_: SecurityException) { // permission revoked in the meantime
        }
    }

    fun dismiss(context: Context) = NotificationManagerCompat.from(context).cancel(CHANNEL, 1)
}

/** The daily alarm, plus the events after which Android has dropped alarms or the clock has changed. */
class ReminderReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        if (intent.action == Reminder.ACTION_FIRE) Reminder.show(context)
        Reminder.schedule(context)
    }
}
