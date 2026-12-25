package ch.nnclean.approve.ui

import android.view.WindowManager
import androidx.activity.compose.LocalActivity
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.text.input.TextFieldState
import androidx.compose.foundation.text.input.clearText
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.Card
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
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.unit.dp
import java.time.Instant
import java.time.LocalDate
import java.time.LocalTime
import java.time.ZoneOffset
import java.time.format.DateTimeFormatter

private val DAY = DateTimeFormatter.ofPattern("dd.MM.yyyy")
private val CLOCK = DateTimeFormatter.ofPattern("HH:mm")

@Composable
internal fun ReportScreen(s: ReportState, vm: ReportViewModel) {
    LaunchedEffect(Unit) { vm.formOpened() }
    val d = s.draft
    var pickDate by remember { mutableStateOf(false) }

    Column(Modifier.verticalScroll(rememberScrollState()).padding(16.dp), verticalArrangement = Arrangement.spacedBy(12.dp)) {
        OutlinedButton(onClick = { pickDate = true }, enabled = !s.busy, modifier = Modifier.fillMaxWidth()) {
            Text("Datum: ${LocalDate.parse(d.date).format(DAY)}")
        }
        OutlinedTextField(d.work, { vm.edit(d.copy(work = it)) }, label = { Text("Tätigkeit") }, minLines = 3,
            enabled = !s.busy, modifier = Modifier.fillMaxWidth())
        OutlinedTextField(d.invoice, { vm.edit(d.copy(invoice = it)) }, label = { Text("Rechnungsbeleg oder Rechnungsbetrag") },
            supportingText = { Text("Belegnummer oder Betrag in CHF") }, singleLine = true, enabled = !s.busy,
            modifier = Modifier.fillMaxWidth())
        NumberField("Barzahlung (CHF)", d.cash, !s.busy) { vm.edit(d.copy(cash = it)) }
        NumberField("Mitarbeit (Std)", d.hours, !s.busy) { vm.edit(d.copy(hours = it)) }
        Button(onClick = vm::submit, enabled = !s.busy, modifier = Modifier.fillMaxWidth().height(52.dp)) {
            Text(if (s.busy) "Wird gespeichert …" else "Speichern", fontWeight = FontWeight.Bold)
        }
        Text("Nur Datum und Tätigkeit sind Pflicht. Die Nummer vergibt die Tabelle. Mehrere Einträge pro Tag sind möglich.",
            style = MaterialTheme.typography.bodySmall)
    }
    if (pickDate) PickDate(LocalDate.parse(d.date), onPick = { vm.edit(d.copy(date = it.toString())); pickDate = false },
        onClose = { pickDate = false })
}

@Composable
private fun NumberField(label: String, value: String, enabled: Boolean, onChange: (String) -> Unit) =
    OutlinedTextField(value, onChange, label = { Text(label) }, singleLine = true, enabled = enabled,
        keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Decimal), modifier = Modifier.fillMaxWidth())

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
