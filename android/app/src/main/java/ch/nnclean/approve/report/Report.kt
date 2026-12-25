package ch.nnclean.approve.report

import android.content.Context
import androidx.core.content.edit
import ch.nnclean.approve.data.KeystoreTokenStore
import kotlinx.serialization.Serializable
import kotlinx.serialization.json.JsonNull
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put
import java.time.LocalDate
import java.time.LocalTime
import java.util.UUID

/**
 * One row of the daily report as typed. "No" is assigned by the sheet. The ID stays the same until the
 * entry is stored, so sending again after a lost connection replaces the row instead of adding a second.
 */
@Serializable
data class ReportDraft(
    val id: String = UUID.randomUUID().toString(),
    val date: String = LocalDate.now().toString(),
    val work: String = "",
    val invoice: String = "",
    val cash: String = "",
    val hours: String = "",
) {
    fun problem(today: LocalDate = LocalDate.now()): String? = when {
        LocalDate.parse(date) > today -> "Das Datum liegt in der Zukunft."
        work.isBlank() -> "Bitte die Tätigkeit eintragen."
        work.trim().length > MAX_WORK -> "Tätigkeit: höchstens $MAX_WORK Zeichen."
        invoice.trim().length > MAX_INVOICE -> "Rechnungsbeleg: höchstens $MAX_INVOICE Zeichen."
        cash.isNotBlank() && amount(cash) == null -> "Barzahlung: bitte einen Betrag eingeben, z. B. 120.50."
        hours.isNotBlank() && (amount(hours) ?: 1000.0) > 999 -> "Mitarbeit: bitte Stunden eingeben, z. B. 7.5."
        else -> null
    }

    fun toJson(): JsonObject = buildJsonObject {
        put("id", id)
        put("date", date)
        put("work", work.trim())
        // One column for both: an amount is stored as a number, anything else (e.g. "RE-0012") as text.
        val ref = invoice.trim()
        put("invoice", if (ref.isEmpty()) JsonNull else amount(ref)?.let(::JsonPrimitive) ?: JsonPrimitive(ref))
        put("cash", amount(cash)?.let(::JsonPrimitive) ?: JsonNull)
        put("hours", amount(hours)?.let(::JsonPrimitive) ?: JsonNull)
    }

    companion object {
        const val MAX_WORK = 1000
        const val MAX_INVOICE = 200
        // No leading zeros: "0012" is a receipt number, not an amount.
        private val AMOUNT = Regex("""(0|[1-9]\d{0,6})([.,]\d{1,2})?""")

        /** "1'200.50", "1200,5" or "80"; null if it isn't a plain amount. */
        fun amount(s: String): Double? =
            s.trim().replace("'", "").replace("’", "").takeIf { AMOUNT.matches(it) }?.replace(',', '.')?.toDouble()
    }
}

object ReportConfig {
    // The second form is what Google Workspace accounts get.
    private val URL = Regex("""https://script\.google\.com/(macros|a/macros/[A-Za-z0-9.-]+)/s/[A-Za-z0-9_-]{20,200}/exec""")
    private val KEY = Regex("[0-9a-f]{64}")

    fun urlProblem(url: String): String? =
        if (URL.matches(url)) null else "Die Web-App-URL beginnt mit https://script.google.com/macros/s/ und endet mit /exec."

    fun keyProblem(key: String): String? =
        if (KEY.matches(key)) null else "Der Zugangsschlüssel hat 64 Zeichen (0–9, a–f)."
}

/** Settings on this phone. The key is encrypted with the Android Keystore, like the GitHub token. */
class ReportStore(context: Context) {
    private val prefs = context.getSharedPreferences("report", Context.MODE_PRIVATE)
    private val keys = KeystoreTokenStore(context, "secure_report_key", "nnclean_report_key")

    val url: String? get() = prefs.getString("url", null)
    val configured: Boolean get() = url != null
    fun key(): String? = keys.load()

    fun connect(url: String, key: String) {
        keys.save(key)
        prefs.edit(commit = true) { putString("url", url) }
    }

    fun disconnect() {
        keys.clear()
        prefs.edit(commit = true) { remove("url") }
    }

    var reminderOn: Boolean
        get() = prefs.getBoolean("reminder_on", true)
        set(v) = prefs.edit { putBoolean("reminder_on", v) }

    var reminderTime: LocalTime
        get() = LocalTime.ofSecondOfDay(prefs.getInt("reminder_minute", 18 * 60) * 60L)
        set(v) = prefs.edit { putInt("reminder_minute", v.hour * 60 + v.minute) }

    /** Last day for which an entry was stored on that same day: no reminder needed any more. */
    var doneOn: String?
        get() = prefs.getString("done_on", null)
        set(v) = prefs.edit { putString("done_on", v) }
}
