package ch.nnclean.approve.ui

import android.app.Application
import android.content.Context
import android.graphics.Bitmap
import android.graphics.BitmapFactory
import androidx.core.content.edit
import androidx.lifecycle.AndroidViewModel
import androidx.lifecycle.viewModelScope
import ch.nnclean.approve.data.ContentHash
import ch.nnclean.approve.data.GitHubClient
import ch.nnclean.approve.data.KeystoreTokenStore
import ch.nnclean.approve.data.Limits
import ch.nnclean.approve.data.PendingPost
import ch.nnclean.approve.data.RepoConfig
import ch.nnclean.approve.data.Tokens
import ch.nnclean.approve.data.WorkflowRun
import ch.nnclean.approve.data.swissTime
import ch.nnclean.approve.report.ReportStore
import kotlinx.coroutines.Job
import kotlinx.coroutines.async
import kotlinx.coroutines.awaitAll
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.launch
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put
import kotlinx.serialization.json.putJsonArray
import kotlinx.serialization.json.addJsonObject
import java.io.IOException

sealed interface Screen {
    data object Setup : Screen
    data object List : Screen
    data class Detail(val id: String) : Screen
    data class Edit(val id: String) : Screen
    data object Report : Screen
    data object ReportForm : Screen
    data object ReportSetup : Screen
}

/** A post with the banners as downloaded and the hash recomputed on this phone. */
data class LoadedPost(
    val post: PendingPost,
    val images: Map<String, ByteArray>,
    val bitmaps: Map<String, Bitmap>,
    val localHash: String,
) {
    /** True only if what is on screen is exactly what the workflow will publish. */
    val verified: Boolean get() = localHash == post.contentSha256 && ContentHash.isValid(localHash)
}

data class UiState(
    val screen: Screen = Screen.List,
    val repo: RepoConfig? = null,
    val hasToken: Boolean = false,
    val tokenExpires: String? = null,
    val posts: List<PendingPost> = emptyList(),
    val runs: List<WorkflowRun> = emptyList(),
    val detail: LoadedPost? = null,
    val limits: Limits = Limits(),
    val sharedIds: Set<String> = emptySet(), // posts already shared to WhatsApp Status (this phone only)
    val loading: Boolean = false,
    val busy: Boolean = false,
    val message: String? = null,
    val error: String? = null,
) {
    /** Approving posts is set up. The daily report works without it (e.g. on a staff phone). */
    val hasGitHub: Boolean get() = repo != null && hasToken
}

/** Fields the owner can change on the edit screen; only changed ones are sent. */
data class EditDraft(
    val headline: String,
    val headlineAccent: String,
    val ribbon: String,
    val subline: String,
    val highlights: kotlin.collections.List<String>,
    val caption: String,
    val hashtags: String,
) {
    companion object {
        fun of(p: PendingPost) = EditDraft(
            headline = p.bannerText.headline,
            headlineAccent = p.bannerText.headlineAccent,
            ribbon = p.bannerText.ribbon,
            subline = p.bannerText.subline,
            highlights = p.bannerText.highlights.map { it.text },
            caption = p.captionBody.orEmpty(),
            hashtags = p.hashtags.joinToString(" "),
        )
    }
}

/** JSON for review.yml "edits": only the fields that changed. Null if nothing changed. */
fun editsJson(post: PendingPost, draft: EditDraft): String? {
    val before = EditDraft.of(post)
    val obj: JsonObject = buildJsonObject {
        if (draft.headline != before.headline) put("headline", draft.headline.trim())
        if (draft.headlineAccent != before.headlineAccent) put("headline_accent", draft.headlineAccent.trim())
        if (draft.ribbon != before.ribbon) put("ribbon", draft.ribbon.trim())
        if (draft.subline != before.subline) put("subline", draft.subline.trim())
        if (draft.highlights != before.highlights) putJsonArray("highlights") {
            post.bannerText.highlights.zip(draft.highlights).forEach { (h, text) ->
                if (text.isNotBlank()) addJsonObject { put("icon", h.icon); put("text", text.trim()) }
            }
        }
        if (draft.caption != before.caption) put("caption", draft.caption.trim())
        if (draft.hashtags != before.hashtags) putJsonArray("hashtags") {
            draft.hashtags.split(Regex("\\s+")).filter { it.isNotBlank() }.forEach { add(kotlinx.serialization.json.JsonPrimitive(it)) }
        }
    }
    return if (obj.isEmpty()) null else obj.toString()
}

class AppViewModel(app: Application) : AndroidViewModel(app) {
    private val tokens = KeystoreTokenStore(app)
    private val reports = ReportStore(app)
    private val prefs = app.getSharedPreferences("settings", Context.MODE_PRIVATE)
    private val _state = MutableStateFlow(UiState())
    val state: StateFlow<UiState> = _state
    private var loadJob: Job? = null

    init {
        val repo = savedRepo()
        val hasToken = tokens.load() != null
        _state.value = UiState(
            screen = when {
                reports.configured -> Screen.Report // used every day; posts only once a week
                repo != null && hasToken -> Screen.List
                else -> Screen.Setup
            },
            repo = repo, hasToken = hasToken, tokenExpires = prefs.getString("token_expires", null),
            sharedIds = prefs.getStringSet("whatsapp_shared", emptySet()).orEmpty().toSet(),
        )
        if (repo != null && hasToken) refresh()
    }

    private fun savedRepo(): RepoConfig? {
        val owner = prefs.getString("owner", null) ?: return null
        val repo = prefs.getString("repo", null) ?: return null
        val branch = prefs.getString("branch", "main") ?: "main"
        return if (RepoConfig.isValid(owner, repo, branch)) RepoConfig(owner, repo, branch) else null
    }

    private fun client(): GitHubClient? {
        val repo = _state.value.repo ?: return null
        val token = tokens.load() ?: run {
            _state.update { it.copy(hasToken = false, screen = Screen.Setup, error = "Bitte Token eintragen.") }
            return null
        }
        return GitHubClient(repo, token)
    }

    private fun friendly(e: Throwable): String = when (e) {
        is ch.nnclean.approve.data.GitHubException -> e.message ?: "GitHub-Fehler"
        is IOException -> "Keine Verbindung zu GitHub. Internet prüfen und erneut versuchen."
        else -> "Fehler: ${e.javaClass.simpleName}"
    }

    fun dismissMessages() = _state.update { it.copy(message = null, error = null) }

    fun navigate(screen: Screen) {
        _state.update { it.copy(screen = screen, error = null, message = null) }
        when (screen) {
            is Screen.Detail -> if (_state.value.detail?.post?.id != screen.id) openPost(screen.id)
            Screen.List -> {}
            else -> {}
        }
    }

    fun back() {
        when (val s = _state.value.screen) {
            is Screen.Edit -> navigate(Screen.Detail(s.id))
            is Screen.Detail -> navigate(Screen.List)
            Screen.Setup -> if (_state.value.hasToken && _state.value.repo != null) navigate(Screen.List)
            Screen.ReportForm -> navigate(Screen.Report)
            Screen.ReportSetup -> if (reports.configured) navigate(Screen.Report)
            Screen.Report, Screen.List -> {}
        }
    }

    // The two tabs. Each shows its own settings first if it isn't set up yet.
    fun openPosts() = navigate(if (_state.value.hasGitHub) Screen.List else Screen.Setup)
    fun openReport() = navigate(if (reports.configured) Screen.Report else Screen.ReportSetup)

    /** Reminder tap: straight to a new entry. */
    fun openReportForm() = navigate(if (reports.configured) Screen.ReportForm else Screen.ReportSetup)

    // --- Settings -------------------------------------------------------------------------------

    fun saveSettings(owner: String, repo: String, branch: String, token: String) {
        val o = owner.trim(); val r = repo.trim(); val b = branch.trim().ifEmpty { "main" }
        if (!RepoConfig.isValid(o, r, b)) {
            _state.update { it.copy(error = "Benutzer-, Repository- oder Branch-Name ist ungültig.") }
            return
        }
        val newToken = token.trim()
        val useToken = if (newToken.isEmpty()) tokens.load() else newToken
        if (useToken == null) {
            _state.update { it.copy(error = Tokens.problem("")) }
            return
        }
        if (newToken.isNotEmpty()) Tokens.problem(newToken)?.let { msg ->
            _state.update { it.copy(error = msg) }
            return
        }
        val cfg = RepoConfig(o, r, b)
        _state.update { it.copy(busy = true, error = null) }
        viewModelScope.launch {
            try {
                val access = GitHubClient(cfg, useToken).checkAccess()
                val missing = GitHubClient.WORKFLOWS - access.workflows
                if (missing.isNotEmpty()) {
                    _state.update { it.copy(busy = false, error = "Workflow fehlt im Repository: ${missing.joinToString()}") }
                    return@launch
                }
                if (newToken.isNotEmpty()) tokens.save(newToken)
                prefs.edit {
                    putString("owner", o); putString("repo", r); putString("branch", b)
                    putString("token_expires", access.tokenExpires)
                }
                _state.update {
                    it.copy(busy = false, repo = cfg, hasToken = true, tokenExpires = access.tokenExpires,
                        screen = Screen.List, message = "Gespeichert. Zugriff funktioniert.")
                }
                refresh()
            } catch (e: Exception) {
                _state.update { it.copy(busy = false, error = friendly(e)) }
            }
        }
    }

    fun deleteToken() {
        tokens.clear()
        prefs.edit { remove("token_expires") }
        _state.update { it.copy(hasToken = false, tokenExpires = null, screen = Screen.Setup, posts = emptyList(), detail = null) }
    }

    // --- Loading --------------------------------------------------------------------------------

    fun refresh() {
        val gh = client() ?: return
        loadJob?.cancel()
        _state.update { it.copy(loading = true, error = null) }
        loadJob = viewModelScope.launch {
            try {
                val ids = gh.listPendingIds().take(MAX_POSTS)
                val posts = ids.map { id -> async { runCatching { gh.pendingPost(id) }.getOrNull() } }.awaitAll().filterNotNull()
                val runs = runCatching { gh.recentRuns() }.getOrDefault(emptyList())
                val limits = runCatching { GitHubClient.limits(gh.config()) }.getOrDefault(_state.value.limits)
                _state.update { it.copy(loading = false, posts = posts, runs = runs, limits = limits) }
            } catch (e: Exception) {
                _state.update { it.copy(loading = false, error = friendly(e)) }
            }
        }
    }

    /** WhatsApp has no API, so "shared" is only remembered on this phone as a reminder. */
    fun markShared(id: String) {
        val ids = (_state.value.sharedIds + id).sorted().takeLast(60).toSet()
        prefs.edit { putStringSet("whatsapp_shared", ids) }
        _state.update { it.copy(sharedIds = ids) }
    }

    fun showError(text: String) = _state.update { it.copy(error = text) }

    /** Notification tap: open the post if the app is set up (otherwise settings stay first). */
    fun openFromNotification(id: String) {
        if (_state.value.repo != null && _state.value.hasToken) openPost(id)
    }

    fun openPost(id: String) {
        val gh = client() ?: return
        _state.update { it.copy(screen = Screen.Detail(id), detail = null, loading = true, error = null) }
        viewModelScope.launch {
            try {
                val post = gh.pendingPost(id)
                val images = post.images.entries.map { (kind, name) -> async { kind to gh.image(id, name) } }
                    .awaitAll().toMap()
                val hash = ContentHash.compute(post.caption, images)
                val bitmaps = images.mapNotNull { (k, bytes) -> decode(bytes)?.let { k to it } }.toMap()
                _state.update { it.copy(loading = false, detail = LoadedPost(post, images, bitmaps, hash)) }
            } catch (e: Exception) {
                _state.update { it.copy(loading = false, error = friendly(e)) }
            }
        }
    }

    private fun decode(bytes: ByteArray): Bitmap? {
        val opts = BitmapFactory.Options().apply { inSampleSize = 2 } // 540 px wide is plenty on a phone
        return BitmapFactory.decodeByteArray(bytes, 0, bytes.size, opts)
    }

    // --- Actions --------------------------------------------------------------------------------

    /** Approve = start publish.yml with the hash computed HERE from what the owner sees. */
    fun approve() {
        val d = _state.value.detail ?: return
        if (!d.verified || !d.post.canApprove) {
            _state.update { it.copy(error = "Dieser Beitrag kann nicht freigegeben werden (Inhalt nicht bestätigt).") }
            return
        }
        val done = if (d.post.approvalSchedules())
            "Freigegeben. Der Beitrag wird am ${swissTime(d.post.publishAt)} automatisch auf Facebook und Instagram veröffentlicht."
        else "Freigegeben. Der Beitrag wird in 1–3 Minuten auf Facebook und Instagram veröffentlicht."
        dispatch(GitHubClient.PUBLISH, mapOf("post_id" to d.post.id, "content_sha256" to d.localHash), done)
    }

    fun reject() = review("reject", null, "Abgelehnt.")

    fun regenerate(what: String) {
        val action = when (what) { "text" -> "regenerate_text"; "photo" -> "regenerate_photo"; else -> "regenerate" }
        review(action, null, "Neuer Entwurf wird erstellt. In ca. 2 Minuten neu laden.")
    }

    fun submitEdit(draft: EditDraft) {
        val d = _state.value.detail ?: return
        val edits = editsJson(d.post, draft)
        if (edits == null) {
            _state.update { it.copy(error = "Nichts geändert.") }
            return
        }
        review("edit", edits, "Änderungen gesendet. Die Banner werden neu erstellt, in ca. 1–2 Minuten neu laden.")
    }

    private fun review(action: String, edits: String?, done: String) {
        val d = _state.value.detail ?: return
        // A changed post can only be acted on from the exact version on screen.
        if (!d.verified) {
            _state.update { it.copy(error = "Inhalt nicht bestätigt. Bitte neu laden.") }
            return
        }
        val inputs = buildMap {
            put("post_id", d.post.id)
            put("action", action)
            put("content_sha256", d.localHash)
            if (edits != null) put("edits", edits)
        }
        dispatch(GitHubClient.REVIEW, inputs, done)
    }

    private fun dispatch(workflow: String, inputs: Map<String, String>, done: String) {
        val gh = client() ?: return
        _state.update { it.copy(busy = true, error = null) }
        viewModelScope.launch {
            try {
                gh.dispatch(workflow, inputs)
                _state.update { it.copy(busy = false, message = done, screen = Screen.List, detail = null) }
                refresh()
            } catch (e: Exception) {
                _state.update { it.copy(busy = false, error = friendly(e)) }
            }
        }
    }

    private companion object {
        const val MAX_POSTS = 12
    }
}
