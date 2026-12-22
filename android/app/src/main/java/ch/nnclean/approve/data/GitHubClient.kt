package ch.nnclean.approve.data

import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.int
import kotlinx.serialization.json.intOrNull
import kotlinx.serialization.json.jsonArray
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import kotlinx.serialization.json.put
import kotlinx.serialization.json.putJsonObject
import okhttp3.HttpUrl
import okhttp3.HttpUrl.Companion.toHttpUrl
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody
import okhttp3.Response
import java.io.IOException
import java.util.concurrent.TimeUnit

class GitHubException(val code: Int, message: String) : IOException(message)

data class AccessInfo(val workflows: Set<String>, val tokenExpires: String?)

/**
 * The only GitHub calls the app makes. The token needs just "Actions: read and write" on this one
 * repo: reading pending posts works because the repo is public (fine-grained tokens can always read
 * public repos), and Approve / Edit / Regenerate / Reject are workflow_dispatch calls.
 * The token goes only into the Authorization header and is never logged or shown.
 */
class GitHubClient(
    private val repo: RepoConfig,
    private val token: String,
    private val http: OkHttpClient = defaultHttp,
    private val apiBase: HttpUrl = "https://api.github.com/".toHttpUrl(),
) {
    init {
        require(RepoConfig.isValid(repo.owner, repo.repo, repo.branch)) { "invalid repository settings" }
    }

    private fun url(vararg segments: String, query: Map<String, String> = emptyMap()): HttpUrl {
        val b = apiBase.newBuilder().addPathSegment("repos").addPathSegment(repo.owner).addPathSegment(repo.repo)
        segments.forEach { b.addPathSegment(it) } // each segment is encoded: no "../" injection
        query.forEach { (k, v) -> b.addQueryParameter(k, v) }
        return b.build()
    }

    private fun request(url: HttpUrl, accept: String = "application/vnd.github+json") = Request.Builder()
        .url(url)
        .header("Authorization", "Bearer $token")
        .header("Accept", accept)
        .header("X-GitHub-Api-Version", API_VERSION)
        .header("User-Agent", "nnclean-approve-app")

    private suspend fun <T> call(req: Request, notFoundOk: Boolean = false, read: (Response) -> T): T? =
        withContext(Dispatchers.IO) {
            http.newCall(req).execute().use { resp ->
                when {
                    resp.isSuccessful -> read(resp)
                    resp.code == 404 && notFoundOk -> null
                    else -> throw GitHubException(resp.code, errorText(resp))
                }
            }
        }

    private fun errorText(resp: Response): String {
        val detail = runCatching {
            AppJson.parseToJsonElement(resp.body.string()).jsonObject["message"]?.jsonPrimitive?.content
        }.getOrNull()?.take(200)
        val base = when (resp.code) {
            401 -> "Token ungültig oder abgelaufen. Bitte in den Einstellungen einen neuen Token eintragen."
            403 -> "Keine Berechtigung (Token braucht Actions: Read and write für dieses Repository)."
            404 -> "Nicht gefunden (Repository-Name oder Workflow prüfen)."
            422 -> "GitHub hat die Anfrage abgelehnt."
            429 -> "Zu viele Anfragen, bitte später erneut versuchen."
            else -> "GitHub-Fehler ${resp.code}."
        }
        return if (detail.isNullOrBlank()) base else "$base ($detail)"
    }

    /** Checks the token and that both workflows exist. Also returns the token's expiry date. */
    suspend fun checkAccess(): AccessInfo = call(request(url("actions", "workflows")).get().build()) { resp ->
        val body = AppJson.parseToJsonElement(resp.body.string()).jsonObject
        val paths = body["workflows"]?.jsonArray.orEmpty().mapNotNull {
            it.jsonObject["path"]?.jsonPrimitive?.content?.substringAfterLast('/')
        }.toSet()
        AccessInfo(paths, resp.header("github-authentication-token-expiration"))
    }!!

    /** IDs of all files in pending/, newest first. */
    suspend fun listPendingIds(): List<String> =
        call(request(url("contents", "pending", query = mapOf("ref" to repo.branch))).get().build(), notFoundOk = true) { resp ->
            val items = AppJson.parseToJsonElement(resp.body.string()) as? JsonArray ?: JsonArray(emptyList())
            items.mapNotNull { item ->
                val o = item.jsonObject
                if (o["type"]?.jsonPrimitive?.content != "file") null
                else PostIds.fromFileName(o["name"]?.jsonPrimitive?.content.orEmpty())
            }.sortedDescending()
        } ?: emptyList()

    /** Raw bytes of a repo file at the branch tip (not cached by a CDN, so always the current revision). */
    suspend fun raw(vararg path: String): ByteArray =
        call(request(url("contents", *path, query = mapOf("ref" to repo.branch)), "application/vnd.github.raw+json").get().build()) {
            val bytes = it.body.bytes()
            if (bytes.size > MAX_FILE_BYTES) throw IOException("file too large")
            bytes
        }!!

    suspend fun pendingPost(id: String): PendingPost {
        require(PostIds.isValid(id)) { "invalid post id" }
        val post = AppJson.decodeFromString(PendingPost.serializer(), raw("pending", "$id.json").decodeToString())
        if (post.id != id) throw IOException("post id does not match its file")
        return post
    }

    suspend fun image(id: String, name: String): ByteArray {
        require(PostIds.isValid(id) && PostIds.isValidImageName(name)) { "invalid image" }
        return raw("docs", "posts", id, name)
    }

    suspend fun config(): JsonObject =
        AppJson.parseToJsonElement(raw("generator", "config.json").decodeToString()).jsonObject

    /** workflow_dispatch: the approve / review trigger. Only strings from the app's own UI go in. */
    suspend fun dispatch(workflow: String, inputs: Map<String, String>) {
        require(workflow in WORKFLOWS) { "unknown workflow" }
        val body = buildJsonObject {
            put("ref", repo.branch)
            putJsonObject("inputs") { inputs.forEach { (k, v) -> put(k, v) } }
        }.toString().toRequestBody(JSON)
        call(request(url("actions", "workflows", workflow, "dispatches")).post(body).build()) { }
    }

    suspend fun recentRuns(limit: Int = 8): List<WorkflowRun> =
        call(request(url("actions", "runs", query = mapOf("per_page" to "$limit"))).get().build()) { resp ->
            val o = AppJson.parseToJsonElement(resp.body.string()).jsonObject
            o["workflow_runs"]?.jsonArray.orEmpty().map { AppJson.decodeFromJsonElement(WorkflowRun.serializer(), it) }
        } ?: emptyList()

    companion object {
        const val API_VERSION = "2022-11-28"
        const val PUBLISH = "publish.yml"
        const val REVIEW = "review.yml"
        val WORKFLOWS = setOf(PUBLISH, REVIEW)
        private const val MAX_FILE_BYTES = 12 * 1024 * 1024
        private val JSON = "application/json; charset=utf-8".toMediaType()

        val defaultHttp: OkHttpClient by lazy {
            OkHttpClient.Builder()
                .connectTimeout(20, TimeUnit.SECONDS)
                .readTimeout(60, TimeUnit.SECONDS)
                .followRedirects(true)
                .followSslRedirects(false) // never follow an https -> http redirect
                .build()
        }

        fun limits(config: JsonObject): Limits {
            val l = config["limits"]?.jsonObject ?: return Limits()
            fun n(key: String, def: Int) = l[key]?.jsonPrimitive?.intOrNull ?: def
            val d = Limits()
            return Limits(
                headline = n("headline_max_chars", d.headline),
                accent = n("accent_max_chars", d.accent),
                ribbon = n("ribbon_max_chars", d.ribbon),
                sublineMin = n("subline_min_chars", d.sublineMin),
                sublineMax = n("subline_max_chars", d.sublineMax),
                highlight = n("highlight_max_chars", d.highlight),
                captionMin = n("caption_min_chars", d.captionMin),
                captionMax = n("caption_max_chars", d.captionMax),
                hashtagsMax = n("hashtags_max", d.hashtagsMax),
                greetingCaptionMin = config["greetings"]?.jsonObject?.get("caption_min_chars")?.jsonPrimitive?.intOrNull
                    ?: d.greetingCaptionMin,
                greetingCaptionMax = config["greetings"]?.jsonObject?.get("caption_max_chars")?.jsonPrimitive?.intOrNull
                    ?: d.greetingCaptionMax,
            )
        }
    }
}
