package ch.nnclean.approve.ui

import android.view.WindowManager
import androidx.activity.compose.LocalActivity
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.text.input.TextFieldState
import androidx.compose.foundation.text.input.clearText
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.DatePicker
import androidx.compose.material3.DatePickerDialog
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedSecureTextField
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.SelectableDates
import androidx.compose.material3.Switch
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.material3.TimeInput
import androidx.compose.material3.rememberDatePickerState
import androidx.compose.material3.rememberTimePickerState
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.KeyboardCapitalization
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.LifecycleResumeEffect
import ch.nnclean.approve.report.ReportEntry
import java.time.Instant
import java.time.LocalDate
import java.time.LocalTime
import java.time.ZoneOffset
import java.time.format.DateTimeFormatter
import java.util.Locale

private val DAY = DateTimeFormatter.ofPattern("dd.MM.yyyy")
private val CLOCK = DateTimeFormatter.ofPattern("HH:mm")

private val WEEKDAY = DateTimeFormatter.ofPattern("EEEE, dd.MM.yyyy", Locale.GERMAN)

private fun dayName(date: String): String {
    val day = runCatching { LocalDate.parse(date) }.getOrNull() ?: return date
    val today = LocalDate.now()
    return when (day) {
        today -> "Heute, ${day.format(DAY)}"
        today.minusDays(1) -> "Gestern, ${day.format(DAY)}"
        else -> day.format(WEEKDAY)
    }
}

// --- List ------------------------------------------------------------------------------------------

@Composable
internal fun ReportListScreen(s: ReportState, vm: ReportViewModel) {
    // Also when the app comes back to the foreground: the sheet may have changed, or the day.
    LifecycleResumeEffect(Unit) {
        vm.load()
        onPauseOrDispose { }
    }
    var open by remember { mutableStateOf<ReportEntry?>(null) }
    val days = remember(s.entries) { ReportEntry.byDay(s.entries.orEmpty()) }

    LazyColumn(Modifier.fillMaxSize(), contentPadding = PaddingValues(16.dp, 16.dp, 16.dp, 96.dp), // space for the button
        verticalArrangement = Arrangement.spacedBy(8.dp)) {
        item { TodayCard(s, days[LocalDate.now().toString()].orEmpty()) }
        days.forEach { (date, entries) ->
            item(key = date) {
                Text(dayName(date), style = MaterialTheme.typography.titleSmall, color = BrandNavy,
                    modifier = Modifier.padding(top = 12.dp))
            }
            items(entries) { EntryCard(it) { open = it } }
        }
        if (s.entries != null) item {
            Text(if (s.entries.isEmpty()) "Keine Einträge in den letzten 31 Tagen."
                else "Einträge der letzten 31 Tage. Ältere Einträge und Korrekturen: in der Google-Tabelle.",
                style = MaterialTheme.typography.bodySmall, color = Color.Gray, modifier = Modifier.padding(top = 12.dp))
        }
    }
    open?.let { EntryDialog(it) { open = null } }
}

/** Is there an entry for today? Never claims "none" unless the sheet has really been read. */
@Composable
private fun TodayCard(s: ReportState, today: List<ReportEntry>) {
    val (color, title, text) = when {
        s.listError != null -> Triple(Warn, "Einträge nicht geladen", s.listError)
        s.entries == null -> Triple(Color.Gray, "Einträge werden geladen …", null)
        today.isEmpty() -> Triple(Pending, "Heute noch kein Eintrag", "Bitte die Arbeiten von heute eintragen.")
        else -> Triple(Ok, if (today.size == 1) "✓ Heute: 1 Eintrag" else "✓ Heute: ${today.size} Einträge", ReportEntry.totals(today))
    }
    Column(Modifier.fillMaxWidth().clip(RoundedCornerShape(12.dp)).background(color.copy(alpha = 0.10f)).padding(16.dp)) {
        Text(title, color = color, style = MaterialTheme.typography.titleMedium, fontWeight = FontWeight.Bold)
        if (text != null) Text(text, style = MaterialTheme.typography.bodyMedium, modifier = Modifier.padding(top = 2.dp))
    }
}

@Composable
private fun EntryCard(e: ReportEntry, onClick: () -> Unit) {
    Card(onClick = onClick, modifier = Modifier.fillMaxWidth(), colors = CardDefaults.cardColors(containerColor = Color.White),
        elevation = CardDefaults.cardElevation(1.dp)) {
        Row(Modifier.padding(14.dp)) {
            Text("Nr. ${e.no}", color = BrandPrimary, fontWeight = FontWeight.Bold, modifier = Modifier.widthIn(min = 56.dp))
            Column(Modifier.weight(1f)) {
                Text(e.work, maxLines = 2, overflow = TextOverflow.Ellipsis)
                val facts = listOfNotNull(e.hoursLabel, e.cashLabel?.let { "$it bar" }, e.invoiceLabel?.let { "Rechnung $it" })
                if (facts.isNotEmpty()) Text(facts.joinToString(" · "), style = MaterialTheme.typography.bodySmall, color = Color.Gray)
            }
        }
    }
}

@Composable
private fun EntryDialog(e: ReportEntry, onClose: () -> Unit) = AlertDialog(
    onDismissRequest = onClose,
    title = { Text("Eintrag Nr. ${e.no}") },
    text = {
        Column(Modifier.verticalScroll(rememberScrollState()), verticalArrangement = Arrangement.spacedBy(10.dp)) {
            listOf("Datum" to dayName(e.date), "Tätigkeit" to e.work, "Mitarbeit" to e.hoursLabel, "Barzahlung" to e.cashLabel,
                "Rechnungsbeleg / Rechnungsbetrag" to e.invoiceLabel).forEach { (label, value) ->
                Column {
                    Text(label, style = MaterialTheme.typography.labelMedium, color = Color.Gray)
                    Text(value ?: "–", style = MaterialTheme.typography.bodyLarge)
                }
            }
        }
    },
    confirmButton = { TextButton(onClick = onClose) { Text("Schliessen") } },
)

// --- Form ------------------------------------------------------------------------------------------

@Composable
internal fun ReportFormScreen(s: ReportState, vm: ReportViewModel, onSaved: () -> Unit) {
    LaunchedEffect(Unit) { vm.formOpened() }
    val d = s.draft
    var pickDate by remember { mutableStateOf(false) }

    Column(Modifier.fillMaxSize()) {
        Column(Modifier.weight(1f).verticalScroll(rememberScrollState()).padding(16.dp),
            verticalArrangement = Arrangement.spacedBy(14.dp)) {
            Card(onClick = { pickDate = true }, enabled = !s.busy, modifier = Modifier.fillMaxWidth(),
                colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.primaryContainer)) {
                Row(Modifier.padding(16.dp), verticalAlignment = Alignment.CenterVertically) {
                    Text(dayName(d.date), Modifier.weight(1f), fontWeight = FontWeight.Bold)
                    Text("Ändern", color = BrandPrimary)
                }
            }
            OutlinedTextField(d.work, { vm.edit(d.copy(work = it)) }, label = { Text("Tätigkeit") }, minLines = 3,
                enabled = !s.busy, keyboardOptions = KeyboardOptions(capitalization = KeyboardCapitalization.Sentences),
                modifier = Modifier.fillMaxWidth())
            Text("Optional", style = MaterialTheme.typography.titleSmall, color = Color.Gray)
            Row(horizontalArrangement = Arrangement.spacedBy(12.dp)) {
                NumberField("Mitarbeit (Std)", d.hours, !s.busy, Modifier.weight(1f)) { vm.edit(d.copy(hours = it)) }
                NumberField("Barzahlung (CHF)", d.cash, !s.busy, Modifier.weight(1f)) { vm.edit(d.copy(cash = it)) }
            }
            OutlinedTextField(d.invoice, { vm.edit(d.copy(invoice = it)) }, label = { Text("Rechnungsbeleg / Rechnungsbetrag") },
                supportingText = { Text("Belegnummer oder Betrag in CHF") }, singleLine = true, enabled = !s.busy,
                modifier = Modifier.fillMaxWidth())
        }
        Button(onClick = { vm.submit(onSaved) }, enabled = !s.busy,
            modifier = Modifier.fillMaxWidth().padding(16.dp).height(52.dp)) {
            Text(if (s.busy) "Wird gespeichert …" else "Speichern", fontWeight = FontWeight.Bold)
        }
    }
    if (pickDate) PickDate(LocalDate.parse(d.date), onPick = { vm.edit(d.copy(date = it.toString())); pickDate = false },
        onClose = { pickDate = false })
}

@Composable
private fun NumberField(label: String, value: String, enabled: Boolean, modifier: Modifier, onChange: (String) -> Unit) =
    OutlinedTextField(value, onChange, label = { Text(label) }, singleLine = true, enabled = enabled,
        keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Decimal), modifier = modifier)

@OptIn(ExperimentalMaterial3Api::class)
@Composable
private fun PickDate(current: LocalDate, onPick: (LocalDate) -> Unit, onClose: () -> Unit) {
    fun millis(d: LocalDate) = d.atStartOfDay(ZoneOffset.UTC).toInstant().toEpochMilli() // the picker works in UTC
    val state = rememberDatePickerState(initialSelectedDateMillis = millis(current), selectableDates = object : SelectableDates {
        override fun isSelectableDate(utcTimeMillis: Long) = utcTimeMillis <= millis(LocalDate.now())
    })
    DatePickerDialog(
        onDismissRequest = onClose,
        confirmButton = {
            TextButton(onClick = {
                state.selectedDateMillis?.let { onPick(Instant.ofEpochMilli(it).atZone(ZoneOffset.UTC).toLocalDate()) }
            }, enabled = state.selectedDateMillis != null) { Text("OK") }
        },
        dismissButton = { TextButton(onClick = onClose) { Text("Abbrechen") } },
    ) { DatePicker(state) }
}

@Composable
internal fun ReportSetupScreen(s: ReportState, vm: ReportViewModel, onConnected: () -> Unit) {
    LaunchedEffect(Unit) { vm.dismissMessages() }
    // No screenshots / recent-apps preview while the key can be on screen.
    val activity = LocalActivity.current
    DisposableEffect(Unit) {
        activity?.window?.addFlags(WindowManager.LayoutParams.FLAG_SECURE)
        onDispose { activity?.window?.clearFlags(WindowManager.LayoutParams.FLAG_SECURE) }
    }
    var url by rememberSaveable { mutableStateOf(s.url.orEmpty()) }
    val key = remember { TextFieldState() } // not saveable: never written to the saved state bundle
    var pickTime by remember { mutableStateOf(false) }
    var confirmDelete by remember { mutableStateOf(false) }

    Column(Modifier.verticalScroll(rememberScrollState()).padding(16.dp), verticalArrangement = Arrangement.spacedBy(12.dp)) {
        Text("Google-Tabelle", style = MaterialTheme.typography.titleMedium)
        Card {
            Text("Beide Angaben stammen aus dem Apps Script der Tabelle (Anleitung: sheets/README.md). " +
                "Der Schlüssel wird verschlüsselt nur auf diesem Telefon gespeichert.",
                style = MaterialTheme.typography.bodySmall, modifier = Modifier.padding(12.dp))
        }
        OutlinedTextField(url, { url = it }, label = { Text("Web-App-URL (…/exec)") }, singleLine = true,
            keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Uri, autoCorrectEnabled = false),
            modifier = Modifier.fillMaxWidth())
        OutlinedSecureTextField(
            state = key,
            label = { Text(if (s.url != null) "Neuer Schlüssel (leer lassen = behalten)" else "Zugangsschlüssel") },
            keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Password, autoCorrectEnabled = false),
            modifier = Modifier.fillMaxWidth(),
        )
        Button(onClick = { vm.connect(url, key.text.toString()) { key.clearText(); onConnected() } }, enabled = !s.busy,
            modifier = Modifier.fillMaxWidth()) { Text("Prüfen und speichern") }

        Text("Tägliche Erinnerung", style = MaterialTheme.typography.titleMedium)
        Row(verticalAlignment = Alignment.CenterVertically) {
            Text("Erinnern, wenn heute noch kein Eintrag gemacht wurde", Modifier.weight(1f))
            Switch(s.reminderOn, { vm.setReminder(it, s.reminderTime) })
        }
        OutlinedButton(onClick = { pickTime = true }, enabled = s.reminderOn, modifier = Modifier.fillMaxWidth()) {
            Text("Uhrzeit: ${s.reminderTime.format(CLOCK)}")
        }
        if (s.url != null) OutlinedButton(onClick = { confirmDelete = true }, enabled = !s.busy, modifier = Modifier.fillMaxWidth(),
            colors = ButtonDefaults.outlinedButtonColors(contentColor = Warn)) { Text("Verbindung löschen") }
    }
    if (pickTime) PickTime(s.reminderTime, onPick = { vm.setReminder(true, it); pickTime = false }, onClose = { pickTime = false })
    if (confirmDelete) Confirm("Verbindung löschen?", "Die Tabelle bleibt erhalten. Auf diesem Telefon sind danach keine Einträge und " +
        "Erinnerungen mehr möglich, bis die Verbindung neu eingetragen ist.", "Löschen",
        onYes = { confirmDelete = false; url = ""; vm.disconnect() }, onNo = { confirmDelete = false })
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
private fun PickTime(current: LocalTime, onPick: (LocalTime) -> Unit, onClose: () -> Unit) {
    val state = rememberTimePickerState(current.hour, current.minute, is24Hour = true)
    AlertDialog(
        onDismissRequest = onClose,
        title = { Text("Uhrzeit der Erinnerung") },
        text = { TimeInput(state) },
        confirmButton = { TextButton(onClick = { onPick(LocalTime.of(state.hour, state.minute)) }) { Text("OK") } },
        dismissButton = { TextButton(onClick = onClose) { Text("Abbrechen") } },
    )
}
