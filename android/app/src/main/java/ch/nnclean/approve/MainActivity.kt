package ch.nnclean.approve

import android.Manifest
import android.content.Context
import android.content.Intent
import android.content.res.Configuration
import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.activity.result.contract.ActivityResultContracts
import androidx.activity.viewModels
import ch.nnclean.approve.push.Push
import ch.nnclean.approve.report.Reminder
import ch.nnclean.approve.report.ReportStore
import ch.nnclean.approve.ui.App
import ch.nnclean.approve.ui.AppViewModel
import ch.nnclean.approve.ui.NncleanTheme
import java.util.Locale

class MainActivity : ComponentActivity() {
    private val vm: AppViewModel by viewModels()
    private val askNotifications = registerForActivityResult(ActivityResultContracts.RequestPermission()) { }

    /** The app is German only: also show Android's own parts (date picker) in German on any phone. */
    override fun attachBaseContext(base: Context) {
        super.attachBaseContext(base)
        applyOverrideConfiguration(Configuration().apply {
            fontScale = 0f // 0 = keep the phone's text size
            setLocale(Locale.forLanguageTag("de-CH"))
        })
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        enableEdgeToEdge()
        Push.setUp(this)
        Reminder.schedule(this)
        val notifies = Push.available(this) || ReportStore(this).configured
        if (notifies && Push.needsPermission(this)) askNotifications.launch(Manifest.permission.POST_NOTIFICATIONS)
        if (savedInstanceState == null) openFrom(intent)
        setContent { NncleanTheme { App(vm) } }
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        openFrom(intent)
    }

    private fun openFrom(intent: Intent?) {
        if (Reminder.opensReport(intent)) vm.openReportForm()
        else Push.postIdFrom(intent)?.let(vm::openFromNotification)
    }
}
