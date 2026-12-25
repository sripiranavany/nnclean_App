package ch.nnclean.approve.ui

import android.app.Application
import androidx.lifecycle.AndroidViewModel
import androidx.lifecycle.SavedStateHandle
import androidx.lifecycle.viewModelScope
import ch.nnclean.approve.data.AppJson
import ch.nnclean.approve.report.Reminder
import ch.nnclean.approve.report.ReportClient
import ch.nnclean.approve.report.ReportConfig
import ch.nnclean.approve.report.ReportDraft
import ch.nnclean.approve.report.ReportException
import ch.nnclean.approve.report.ReportStore
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.launch
import okhttp3.HttpUrl.Companion.toHttpUrl
import java.io.IOException
import java.time.LocalDate
import java.time.LocalTime

data class ReportState(
    val url: String? = null,
    val reminderOn: Boolean = true,
    val reminderTime: LocalTime = LocalTime.of(18, 0),
    val draft: ReportDraft = ReportDraft(),
    val busy: Boolean = false,
    val message: String? = null,
    val error: String? = null,
)

class ReportViewModel(app: Application, private val saved: SavedStateHandle) : AndroidViewModel(app) {
    private val store = ReportStore(app)
    private val _state = MutableStateFlow(
        ReportState(store.url, store.reminderOn, store.reminderTime, restoredDraft() ?: ReportDraft())
    )
    val state: StateFlow<ReportState> = _state

    /** A half-filled form survives Android closing the app in the background. */
    private fun restoredDraft(): ReportDraft? = saved.get<String>(DRAFT)
        ?.let { runCatching { AppJson.decodeFromString(ReportDraft.serializer(), it) }.getOrNull() }

    fun edit(draft: ReportDraft) {
        saved[DRAFT] = AppJson.encodeToString(ReportDraft.serializer(), draft)
        _state.update { it.copy(draft = draft) }
    }

    /** An untouched form left open overnight should show today, not yesterday. */
    fun formOpened() {
        val d = _state.value.draft
        if (d == ReportDraft(id = d.id, date = d.date)) edit(ReportDraft())
    }

    fun dismissMessages() = _state.update { it.copy(message = null, error = null) }

    fun connect(url: String, key: String, onDone: () -> Unit) {
        val u = url.trim()
        val k = key.trim().ifEmpty { store.key().orEmpty() }
        (ReportConfig.urlProblem(u) ?: ReportConfig.keyProblem(k))?.let { msg ->
            _state.update { it.copy(error = msg, message = null) }
            return
        }
        run {
            ReportClient(u.toHttpUrl(), k).ping()
            store.connect(u, k)
            Reminder.schedule(getApplication())
            _state.update { it.copy(url = u, message = "Mit der Google-Tabelle verbunden.") }
            onDone()
        }
    }

    fun disconnect() {
        store.disconnect()
        Reminder.schedule(getApplication())
        _state.update { it.copy(url = null, message = "Verbindung gelöscht.", error = null) }
    }

    fun setReminder(on: Boolean, time: LocalTime) {
        store.reminderOn = on
        store.reminderTime = time
        Reminder.schedule(getApplication())
        _state.update { it.copy(reminderOn = on, reminderTime = time) }
    }

    fun submit() {
        val draft = _state.value.draft
        val url = store.url
        val key = store.key()
        val problem = draft.problem() ?: if (url == null || key == null) "Bitte zuerst die Google-Tabelle verbinden (⚙)." else null
        if (problem != null) {
            _state.update { it.copy(error = problem, message = null) }
            return
        }
        run {
            val no = ReportClient(url!!.toHttpUrl(), key!!).save(draft)
            if (draft.date == LocalDate.now().toString()) {
                store.doneOn = draft.date
                Reminder.dismiss(getApplication())
            }
            edit(ReportDraft())
            _state.update { it.copy(message = "Eintrag Nr. $no gespeichert.") }
        }
    }

    private fun run(block: suspend () -> Unit) {
        if (_state.value.busy) return
        _state.update { it.copy(busy = true, error = null, message = null) }
        viewModelScope.launch {
            try {
                block()
            } catch (e: ReportException) {
                _state.update { it.copy(error = e.message) }
            } catch (_: IOException) {
                _state.update { it.copy(error = "Keine Verbindung. Ihre Angaben bleiben stehen, bitte erneut senden.") }
            } catch (e: CancellationException) {
                throw e
            } catch (e: Exception) { // e.g. Android Keystore trouble
                _state.update { it.copy(error = "Fehler: ${e.javaClass.simpleName}") }
            } finally {
                _state.update { it.copy(busy = false) }
            }
        }
    }

    private companion object {
        const val DRAFT = "report_draft"
    }
}
