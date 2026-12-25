package ch.nnclean.approve.ui

import android.view.WindowManager
import androidx.activity.compose.BackHandler
import androidx.activity.compose.LocalActivity
import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.consumeWindowInsets
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.imePadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.text.input.TextFieldState
import androidx.compose.foundation.text.input.clearText
import androidx.compose.foundation.text.selection.SelectionContainer
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.Card
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.ExtendedFloatingActionButton
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.NavigationBar
import androidx.compose.material3.NavigationBarItem
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedSecureTextField
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Scaffold
import androidx.compose.material3.SecondaryTabRow
import androidx.compose.material3.Tab
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.material3.TopAppBar
import androidx.compose.material3.TopAppBarDefaults
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import androidx.lifecycle.viewmodel.compose.viewModel
import ch.nnclean.approve.R
import ch.nnclean.approve.data.ContentHash
import ch.nnclean.approve.data.Limits
import ch.nnclean.approve.data.PendingPost
import ch.nnclean.approve.data.Status
import ch.nnclean.approve.data.WorkflowRun
import ch.nnclean.approve.data.swissTime
import ch.nnclean.approve.share.WhatsAppShare

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun App(vm: AppViewModel = viewModel(), reportVm: ReportViewModel = viewModel()) {
    val s by vm.state.collectAsStateWithLifecycle()
    val r by reportVm.state.collectAsStateWithLifecycle()
    val isReport = s.screen in setOf(Screen.Report, Screen.ReportForm, Screen.ReportSetup)
    // Start page of a tab: shows the tabs, and "back" leaves the app.
    val top = when (s.screen) {
        Screen.List, Screen.Report -> true
        Screen.Setup -> !s.hasGitHub
        Screen.ReportSetup -> r.url == null
        else -> false
    }
    BackHandler(enabled = !top) { vm.back() }

    val title = when (val sc = s.screen) {
        Screen.Setup -> if (top) "Beiträge einrichten" else "Einstellungen Beiträge"
        Screen.List -> "Beiträge"
        is Screen.Detail -> "Beitrag ${sc.id}"
        is Screen.Edit -> "Bearbeiten ${sc.id}"
        Screen.Report -> "Tagesrapport"
        Screen.ReportForm -> "Neuer Eintrag"
        Screen.ReportSetup -> if (top) "Rapport einrichten" else "Einstellungen Rapport"
    }
    Scaffold(
        topBar = {
            TopAppBar(
                title = { Text(title, fontWeight = FontWeight.Bold, maxLines = 1, overflow = TextOverflow.Ellipsis) },
                colors = TopAppBarDefaults.topAppBarColors(containerColor = BrandPrimary, titleContentColor = Color.White,
                    actionIconContentColor = Color.White, navigationIconContentColor = Color.White),
                navigationIcon = { if (!top) BarIcon(R.drawable.ic_back, "Zurück", vm::back) },
                actions = {
                    if (s.screen == Screen.Report) {
                        BarIcon(R.drawable.ic_refresh, "Neu laden", reportVm::load)
                        BarIcon(R.drawable.ic_settings, "Einstellungen") { vm.navigate(Screen.ReportSetup) }
                    }
                    if (s.screen == Screen.List) {
                        BarIcon(R.drawable.ic_refresh, "Neu laden", vm::refresh)
                        BarIcon(R.drawable.ic_settings, "Einstellungen") { vm.navigate(Screen.Setup) }
                    }
                },
            )
        },
        bottomBar = {
            if (top) NavigationBar(containerColor = Color.White) {
                NavigationBarItem(selected = isReport, onClick = vm::openReport, label = { Text("Rapport") },
                    icon = { Icon(painterResource(R.drawable.ic_report), null) })
                NavigationBarItem(selected = !isReport, onClick = vm::openPosts, label = { Text("Beiträge") },
                    icon = { Icon(painterResource(R.drawable.ic_posts), null) })
            }
        },
        floatingActionButton = {
            if (s.screen == Screen.Report) ExtendedFloatingActionButton(
                onClick = { vm.navigate(Screen.ReportForm) }, containerColor = BrandPrimary, contentColor = Color.White,
                // The button hides its text from screen readers, so the icon carries the label.
                icon = { Icon(painterResource(R.drawable.ic_add), "Neuer Eintrag") }, text = { Text("Neuer Eintrag") })
        },
    ) { pad ->
        Column(Modifier.padding(pad).consumeWindowInsets(pad).imePadding().fillMaxSize()) {
            if (if (isReport) r.busy || r.loading else s.loading || s.busy) LinearProgressIndicator(Modifier.fillMaxWidth())
            if (isReport) Banner(r.error, r.message, reportVm::dismissMessages) else Banner(s.error, s.message, vm::dismissMessages)
            Box(Modifier.weight(1f)) {
                when (val sc = s.screen) {
                    Screen.Setup -> SetupScreen(s, vm)
                    Screen.List -> ListScreen(s, vm)
                    is Screen.Detail -> DetailScreen(s, vm)
                    is Screen.Edit -> s.detail?.takeIf { it.post.id == sc.id }?.let { EditScreen(it.post, s.limits, s.busy, vm) }
                    Screen.Report -> ReportListScreen(r, reportVm)
                    Screen.ReportForm -> ReportFormScreen(r, reportVm, onSaved = vm::openReport)
                    Screen.ReportSetup -> ReportSetupScreen(r, reportVm, onConnected = vm::openReport)
                }
            }
        }
    }
}

@Composable
private fun BarIcon(icon: Int, label: String, onClick: () -> Unit) =
    IconButton(onClick = onClick) { Icon(painterResource(icon), contentDescription = label) }

@Composable
private fun Banner(error: String?, message: String?, dismiss: () -> Unit) {
    val text = error ?: message ?: return
    val bg = if (error != null) Color(0xFFFDE7E9) else Color(0xFFE6F4EA)
    val fg = if (error != null) Warn else Ok
    Row(
        Modifier.fillMaxWidth().background(bg).clickable(onClick = dismiss).padding(12.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Text(text, color = fg, modifier = Modifier.weight(1f))
        Text("✕", color = fg, modifier = Modifier.padding(start = 8.dp))
    }
}

// --- Setup -----------------------------------------------------------------------------------------

@Composable
private fun SetupScreen(s: UiState, vm: AppViewModel) {
    // No screenshots / recent-apps preview while a token can be on screen.
    val activity = LocalActivity.current
    DisposableEffect(Unit) {
        activity?.window?.addFlags(WindowManager.LayoutParams.FLAG_SECURE)
        onDispose { activity?.window?.clearFlags(WindowManager.LayoutParams.FLAG_SECURE) }
    }
    var owner by rememberSaveable { mutableStateOf(s.repo?.owner.orEmpty()) }
    var repo by rememberSaveable { mutableStateOf(s.repo?.repo ?: "nnclean") }
    var branch by rememberSaveable { mutableStateOf(s.repo?.branch ?: "main") }
    val token = remember { TextFieldState() } // not saveable: never written to the saved state bundle
    var confirmDelete by remember { mutableStateOf(false) }

    Column(Modifier.verticalScroll(rememberScrollState()).padding(16.dp), verticalArrangement = Arrangement.spacedBy(12.dp)) {
        Text("GitHub-Repository", style = MaterialTheme.typography.titleMedium)
        OutlinedTextField(owner, { owner = it }, label = { Text("Benutzer / Organisation") }, singleLine = true, modifier = Modifier.fillMaxWidth())
        OutlinedTextField(repo, { repo = it }, label = { Text("Repository") }, singleLine = true, modifier = Modifier.fillMaxWidth())
        OutlinedTextField(branch, { branch = it }, label = { Text("Branch") }, singleLine = true, modifier = Modifier.fillMaxWidth())

        Text("Zugangs-Token", style = MaterialTheme.typography.titleMedium)
        Card {
            Text(
                "GitHub → Settings → Developer settings → Fine-grained tokens → Generate new token\n" +
                    "• Repository access: Only select repositories → nur dieses Repository\n" +
                    "• Permissions → Actions: Read and write (sonst nichts)\n" +
                    "• Expiration: 90 Tage, danach neuen Token erstellen\n\n" +
                    "Der Token wird verschlüsselt nur auf diesem Telefon gespeichert.",
                style = MaterialTheme.typography.bodySmall, modifier = Modifier.padding(12.dp),
            )
        }
        // Secure field: masked, no copy/cut, no autocorrect learning.
        OutlinedSecureTextField(
            state = token,
            label = { Text(if (s.hasToken) "Neuer Token (leer lassen = behalten)" else "Token (github_pat_…)") },
            keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Password, autoCorrectEnabled = false),
            modifier = Modifier.fillMaxWidth(),
        )
        if (s.hasToken) {
            Text("Token gespeichert" + (s.tokenExpires?.let { ", läuft ab: $it" } ?: ""), color = Ok,
                style = MaterialTheme.typography.bodySmall)
        }
        Button(onClick = { vm.saveSettings(owner, repo, branch, token.text.toString()); token.clearText() }, enabled = !s.busy,
            modifier = Modifier.fillMaxWidth()) { Text("Prüfen und speichern") }
        if (s.hasToken) {
            OutlinedButton(onClick = { confirmDelete = true }, modifier = Modifier.fillMaxWidth(),
                colors = ButtonDefaults.outlinedButtonColors(contentColor = Warn)) { Text("Token löschen") }
        }
    }
    if (confirmDelete) Confirm("Token löschen?", "Danach können keine Beiträge mehr freigegeben werden, bis ein neuer Token eingetragen ist.",
        "Löschen", onYes = { confirmDelete = false; vm.deleteToken() }, onNo = { confirmDelete = false })
}

// --- List ------------------------------------------------------------------------------------------

@Composable
private fun ListScreen(s: UiState, vm: AppViewModel) {
    LazyColumn(Modifier.fillMaxSize(), contentPadding = androidx.compose.foundation.layout.PaddingValues(12.dp),
        verticalArrangement = Arrangement.spacedBy(10.dp)) {
        if (s.posts.isEmpty() && !s.loading) item {
            Text("Keine Beiträge gefunden. Der wöchentliche Entwurf erscheint hier.", modifier = Modifier.padding(8.dp))
        }
        items(s.posts, key = { it.id }) { p -> PostCard(p) { vm.openPost(p.id) } }
        if (s.runs.isNotEmpty()) {
            item { Text("Letzte Abläufe", style = MaterialTheme.typography.titleSmall, modifier = Modifier.padding(top = 12.dp)) }
            items(s.runs) { RunRow(it) }
        }
    }
}

@Composable
private fun PostCard(p: PendingPost, onClick: () -> Unit) {
    Card(Modifier.fillMaxWidth().clickable(onClick = onClick)) {
        Column(Modifier.padding(14.dp)) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Text(p.id, fontWeight = FontWeight.Bold, modifier = Modifier.weight(1f))
                StatusChip(p.status)
            }
            Spacer(Modifier.height(4.dp))
            Text("${p.bannerText.headline} ${p.bannerText.headlineAccent}".trim(), style = MaterialTheme.typography.bodyLarge)
            if (p.isGreeting) swissTime(p.publishAt)?.let {
                Text("Grussbeitrag · erscheint am $it", style = MaterialTheme.typography.bodySmall)
            }
            p.lastError?.let { Text("Fehler: $it", color = Warn, style = MaterialTheme.typography.bodySmall) }
        }
    }
}

@Composable
private fun StatusChip(status: String) {
    val color = when (status) {
        Status.WAITING -> BrandPrimary
        Status.SCHEDULED -> Color(0xFF6A4FB3)
        Status.PUBLISHED -> Ok
        Status.PARTIAL, Status.REJECTED -> Warn
        else -> Color.Gray
    }
    Text(Status.label(status), color = Color.White, style = MaterialTheme.typography.labelMedium,
        modifier = Modifier.clip(RoundedCornerShape(50)).background(color).padding(horizontal = 10.dp, vertical = 4.dp))
}

@Composable
private fun RunRow(r: WorkflowRun) {
    Row(Modifier.fillMaxWidth().padding(vertical = 2.dp)) {
        Text("${r.name ?: "?"} · ${r.createdAt?.take(16)?.replace('T', ' ') ?: ""}", style = MaterialTheme.typography.bodySmall,
            modifier = Modifier.weight(1f))
        Text(r.label, style = MaterialTheme.typography.bodySmall,
            color = when (r.conclusion) { "success" -> Ok; "failure" -> Warn; else -> Color.Gray })
    }
}

// --- Detail ----------------------------------------------------------------------------------------

@Composable
private fun DetailScreen(s: UiState, vm: AppViewModel) {
    val d = s.detail
    if (d == null) {
        if (s.loading) Box(Modifier.fillMaxSize(), contentAlignment = Alignment.Center) { CircularProgressIndicator() }
        return
    }
    val p = d.post
    var tab by rememberSaveable { mutableIntStateOf(0) }
    var confirm by remember { mutableStateOf<String?>(null) }

    Column(Modifier.verticalScroll(rememberScrollState()).padding(12.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            StatusChip(p.status)
            Spacer(Modifier.size(8.dp))
            Text("Version ${p.revision + 1}" + (p.textSource?.let { " · Text: $it" } ?: ""), style = MaterialTheme.typography.bodySmall)
        }
        if (d.bitmaps.isNotEmpty()) {
            val kinds = listOf("feed", "story").filter { it in d.bitmaps }
            SecondaryTabRow(selectedTabIndex = tab.coerceAtMost(kinds.size - 1)) {
                kinds.forEachIndexed { i, k ->
                    Tab(selected = tab == i, onClick = { tab = i },
                        text = { Text(if (k == "feed") "Facebook / Instagram" else "WhatsApp Status") })
                }
            }
            val bmp = d.bitmaps.getValue(kinds[tab.coerceAtMost(kinds.size - 1)])
            Image(bmp.asImageBitmap(), contentDescription = "Banner", contentScale = ContentScale.FillWidth,
                modifier = Modifier.fillMaxWidth().clip(RoundedCornerShape(8.dp)))
        } else {
            Text("Keine Banner (abgelehnter Beitrag).", style = MaterialTheme.typography.bodySmall)
        }

        Text("Text (genau so wird er veröffentlicht)", style = MaterialTheme.typography.titleSmall)
        Card { SelectionContainer { Text(p.caption, modifier = Modifier.padding(12.dp)) } }

        HashBox(d)
        GreetingInfo(p)
        p.lastError?.let { Text("Letzter Fehler: $it", color = Warn) }
        if (p.aiGenerated) Text("Hinweis: Hintergrundbild ist KI-generiert (wird auf Instagram so markiert).",
            style = MaterialTheme.typography.bodySmall)

        WhatsAppSection(d, shared = p.id in s.sharedIds, vm = vm)

        val enabled = !s.busy && d.verified
        if (p.canApprove) {
            Button(onClick = { confirm = "approve" }, enabled = enabled, modifier = Modifier.fillMaxWidth().height(52.dp),
                colors = ButtonDefaults.buttonColors(containerColor = Ok)) {
                Text(when {
                    p.status == Status.PARTIAL -> "Fehlende Plattform erneut veröffentlichen"
                    p.approvalSchedules() -> "✓ Freigeben (erscheint am ${swissTime(p.publishAt)})"
                    else -> "✓ Freigeben und veröffentlichen"
                }, fontWeight = FontWeight.Bold)
            }
        }
        if (p.canChange) {
            OutlinedButton(onClick = { vm.navigate(Screen.Edit(p.id)) }, enabled = enabled && p.captionBody != null,
                modifier = Modifier.fillMaxWidth()) { Text("Text bearbeiten") }
        }
        if (p.canRegenerate) {
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                OutlinedButton(onClick = { confirm = "regen_text" }, enabled = enabled, modifier = Modifier.weight(1f)) { Text("Neuer Text") }
                OutlinedButton(onClick = { confirm = "regen_photo" }, enabled = enabled, modifier = Modifier.weight(1f)) { Text("Neues Bild") }
            }
            OutlinedButton(onClick = { confirm = "regen" }, enabled = enabled, modifier = Modifier.fillMaxWidth()) { Text("Alles neu erstellen") }
        }
        if (p.canChange) {
            OutlinedButton(onClick = { confirm = "reject" }, enabled = enabled, modifier = Modifier.fillMaxWidth(),
                colors = ButtonDefaults.outlinedButtonColors(contentColor = Warn)) { Text("Ablehnen") }
        }
        Spacer(Modifier.height(24.dp))
    }

    when (confirm) {
        "approve" -> if (p.approvalSchedules()) Confirm("Beitrag freigeben?",
            "Der Beitrag wird am ${swissTime(p.publishAt)} automatisch auf Facebook und Instagram veröffentlicht. " +
                "Bis dahin können Sie ihn noch bearbeiten oder ablehnen.\n\nPrüfcode: ${ContentHash.short(d.localHash)}",
            "Freigeben", onYes = { confirm = null; vm.approve() }, onNo = { confirm = null })
        else Confirm("Jetzt veröffentlichen?",
            "Der Beitrag wird auf Facebook und Instagram veröffentlicht.\n\nPrüfcode: ${ContentHash.short(d.localHash)}",
            "Veröffentlichen", onYes = { confirm = null; vm.approve() }, onNo = { confirm = null })
        "reject" -> Confirm("Beitrag ablehnen?", "Er wird nicht veröffentlicht. Sie können danach einen neuen Entwurf erstellen lassen.",
            "Ablehnen", onYes = { confirm = null; vm.reject() }, onNo = { confirm = null })
        "regen_text", "regen_photo", "regen" -> {
            val what = when (confirm) { "regen_text" -> "text"; "regen_photo" -> "photo"; else -> "both" }
            val label = when (what) { "text" -> "einen neuen Text"; "photo" -> "ein neues Hintergrundbild"; else -> "Text und Bild neu" }
            Confirm("Neu erstellen?", "Es wird $label erstellt. Danach erscheint der neue Entwurf hier zur Freigabe.",
                "Erstellen", onYes = { confirm = null; vm.regenerate(what) }, onNo = { confirm = null })
        }
    }
}

/** Publication time of a holiday greeting, and what approving does. */
@Composable
private fun GreetingInfo(p: PendingPost) {
    if (!p.isGreeting) return
    val at = swissTime(p.publishAt) ?: return
    val text = when (p.status) {
        Status.WAITING -> if (p.approvalSchedules()) "Grussbeitrag: erscheint nach Ihrer Freigabe am $at."
            else "Grussbeitrag: der geplante Zeitpunkt ($at) ist vorbei. Freigeben veröffentlicht ihn sofort " +
                "(bis ${swissTime(p.publishUntil) ?: "zum Folgetag"})."
        Status.SCHEDULED -> "Freigegeben. Erscheint automatisch am $at. Bis dahin können Sie ihn noch bearbeiten oder ablehnen."
        Status.EXPIRED -> "Nicht rechtzeitig freigegeben, daher nicht veröffentlicht."
        else -> return
    }
    Text(text, style = MaterialTheme.typography.bodyMedium)
}

/** Step 6: WhatsApp Status. Only for approved posts and only the verified story banner. */
@Composable
private fun WhatsAppSection(d: LoadedPost, shared: Boolean, vm: AppViewModel) {
    val p = d.post
    val story = d.images["story"]
    if (story == null || p.status == Status.REJECTED || p.status == Status.EXPIRED) return
    if (p.status == Status.WAITING) {
        Text("WhatsApp Status: nach der Freigabe hier teilen.", style = MaterialTheme.typography.bodySmall)
        return
    }
    if (p.status == Status.SCHEDULED) {
        Text("WhatsApp Status: am ${swissTime(p.publishAt)} nach der Veröffentlichung hier teilen.",
            style = MaterialTheme.typography.bodySmall)
        return
    }
    val context = LocalContext.current
    val targets = remember { WhatsAppShare.installed(context) }
    Card {
        Column(Modifier.padding(12.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
            Text("WhatsApp Status", style = MaterialTheme.typography.titleSmall)
            Text(
                if (shared) "✓ Bereits geteilt (auf diesem Telefon)." else
                    "Öffnet WhatsApp mit dem Status-Bild. Dort «Mein Status» wählen und senden.",
                style = MaterialTheme.typography.bodySmall, color = if (shared) Ok else Color.Unspecified,
            )
            fun go(target: WhatsAppShare.Target?) {
                if (!d.verified) { vm.showError("Inhalt nicht bestätigt. Bitte neu laden."); return }
                if (WhatsAppShare.share(context, p.id, story, target)) vm.markShared(p.id)
                else vm.showError("WhatsApp konnte nicht geöffnet werden.")
            }
            targets.forEach { t ->
                Button(onClick = { go(t) }, enabled = d.verified, modifier = Modifier.fillMaxWidth(),
                    colors = ButtonDefaults.buttonColors(containerColor = WhatsAppGreen)) { Text("In ${t.label} Status teilen") }
            }
            if (targets.isEmpty()) Text("WhatsApp ist auf diesem Telefon nicht installiert.", style = MaterialTheme.typography.bodySmall)
            TextButton(onClick = { go(null) }, enabled = d.verified) { Text("Mit anderer App teilen …") }
        }
    }
}

@Composable
private fun HashBox(d: LoadedPost) {
    val color = if (d.verified) Ok else Warn
    Column(Modifier.fillMaxWidth().clip(RoundedCornerShape(8.dp)).background(color.copy(alpha = 0.08f)).padding(10.dp)) {
        Text(if (d.verified) "✓ Inhalt bestätigt" else "✕ Inhalt stimmt nicht mit dem gespeicherten Prüfcode überein – nicht freigeben, neu laden.",
            color = color, fontWeight = FontWeight.Bold)
        Text("Prüfcode: ${ContentHash.short(d.localHash)}", fontFamily = FontFamily.Monospace, style = MaterialTheme.typography.bodySmall)
    }
}

// --- Edit ------------------------------------------------------------------------------------------

@Composable
private fun EditScreen(post: PendingPost, allLimits: Limits, busy: Boolean, vm: AppViewModel) {
    val limits = allLimits.forPost(post)
    val initial = remember(post.id, post.revision) { EditDraft.of(post) }
    var headline by rememberSaveable { mutableStateOf(initial.headline) }
    var accent by rememberSaveable { mutableStateOf(initial.headlineAccent) }
    var ribbon by rememberSaveable { mutableStateOf(initial.ribbon) }
    var subline by rememberSaveable { mutableStateOf(initial.subline) }
    var highlights by rememberSaveable { mutableStateOf(initial.highlights) }
    var caption by rememberSaveable { mutableStateOf(initial.caption) }
    var hashtags by rememberSaveable { mutableStateOf(initial.hashtags) }
    val tagCount = hashtags.split(Regex("\\s+")).count { it.isNotBlank() }

    Column(Modifier.verticalScroll(rememberScrollState()).padding(12.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
        Text("Banner", style = MaterialTheme.typography.titleSmall)
        Field("Titel", headline, { headline = it }, 1, limits.headline)
        Field("Titel Zusatz (Schreibschrift)", accent, { accent = it }, 1, limits.accent)
        if (initial.ribbon.isNotEmpty()) Field("Band", ribbon, { ribbon = it }, 1, limits.ribbon)  // greetings have none
        Field("Untertitel", subline, { subline = it }, limits.sublineMin, limits.sublineMax, singleLine = false)
        highlights.forEachIndexed { i, h ->
            Field("Vorteil ${i + 1}", h, { v -> highlights = highlights.toMutableList().also { it[i] = v } }, 1, limits.highlight)
        }
        HorizontalDivider()
        Text("Beitragstext", style = MaterialTheme.typography.titleSmall)
        Field("Text (ohne Kontaktzeile, die wird automatisch angefügt)", caption, { caption = it },
            limits.captionMin, limits.captionMax, singleLine = false, minLines = 6)
        Field("Hashtags (mit Leerzeichen getrennt)", hashtags, { hashtags = it }, 0, Int.MAX_VALUE, singleLine = false,
            extra = "$tagCount / ${limits.hashtagsMax}", extraBad = tagCount > limits.hashtagsMax)
        Text("Keine Telefonnummern, Links, Preise oder Malerarbeiten. Bitte «ss» statt «ß». Die Prüfung erfolgt beim Speichern; " +
            "danach werden die Banner neu erstellt und erscheinen wieder zur Freigabe.", style = MaterialTheme.typography.bodySmall)
        Button(
            onClick = { vm.submitEdit(EditDraft(headline, accent, ribbon, subline, highlights, caption, hashtags)) },
            enabled = !busy, modifier = Modifier.fillMaxWidth().height(50.dp),
        ) { Text("Änderungen senden") }
        Spacer(Modifier.height(24.dp))
    }
}

@Composable
private fun Field(
    label: String, value: String, onChange: (String) -> Unit, min: Int, max: Int,
    singleLine: Boolean = true, minLines: Int = 1, extra: String? = null, extraBad: Boolean = false,
) {
    val bad = extraBad || value.trim().length !in min..max
    OutlinedTextField(
        value, onChange, label = { Text(label) }, singleLine = singleLine, minLines = minLines, isError = bad,
        supportingText = { Text(extra ?: if (max == Int.MAX_VALUE) "" else "${value.trim().length} / $max") },
        modifier = Modifier.fillMaxWidth(),
    )
}

@Composable
internal fun Confirm(title: String, text: String, yes: String, onYes: () -> Unit, onNo: () -> Unit) = AlertDialog(
    onDismissRequest = onNo,
    title = { Text(title) },
    text = { Text(text) },
    confirmButton = { TextButton(onClick = onYes) { Text(yes, fontWeight = FontWeight.Bold) } },
    dismissButton = { TextButton(onClick = onNo) { Text("Abbrechen") } },
)
