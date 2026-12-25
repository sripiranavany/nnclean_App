package ch.nnclean.approve.report

import ch.nnclean.approve.data.AppJson
import ch.nnclean.approve.data.GitHubClient
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import kotlinx.serialization.builtins.ListSerializer
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.booleanOrNull
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.doubleOrNull
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import kotlinx.serialization.json.put
import okhttp3.HttpUrl
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody
import java.io.IOException

/** Message is German and safe to show. */
class ReportException(message: String) : IOException(message)

/**
 * Talks to the Apps Script web app of the owner's Google Sheet (sheets/Code.gs), directly over HTTPS.
 * Report data never goes through GitHub: that repo is public. The key is only in the request body.
 */
class ReportClient(
    private val url: HttpUrl,
    private val key: String,
    http: OkHttpClient = GitHubClient.defaultHttp,
    private val answerFrom: (HttpUrl) -> Boolean = { it.isHttps && it.host == "script.googleusercontent.com" },
) {
    // Redirects are followed by hand, so the key can't be forwarded to another address.
    private val http = http.newBuilder().followRedirects(false).build()

    suspend fun ping() {
        call("ping", null)
    }

    /** Returns the row's "No". */
    suspend fun save(draft: ReportDraft): Int =
        call("save", draft.toJson())["no"]?.jsonPrimitive?.doubleOrNull?.toInt() ?: throw ReportException(UNEXPECTED)

    /** Entries of the last 31 days (limit set in Code.gs). */
    suspend fun list(): List<ReportEntry> {
        val entries = call("list", null)["entries"] ?: throw ReportException(UNEXPECTED)
        return runCatching { AppJson.decodeFromJsonElement(ListSerializer(ReportEntry.serializer()), entries) }
            .getOrElse { throw ReportException(UNEXPECTED) }
    }

    private suspend fun call(action: String, entry: JsonObject?): JsonObject = withContext(Dispatchers.IO) {
        val body = buildJsonObject {
            put("key", key)
            put("action", action)
            if (entry != null) put("entry", entry)
        }.toString().toRequestBody(JSON)
        // Apps Script runs doPost, then answers with a redirect to where the result can be fetched.
        val answerUrl = http.newCall(Request.Builder().url(url).post(body).build()).execute().use { resp ->
            if (resp.code == 404) throw ReportException("Web-App nicht gefunden. Bitte die URL prüfen.")
            if (resp.code !in setOf(302, 303)) throw ReportException(UNEXPECTED)
            resp.header("Location")?.let(url::resolve)
        }
        if (answerUrl == null || !answerFrom(answerUrl)) throw ReportException(NOT_PUBLIC)
        val text = http.newCall(Request.Builder().url(answerUrl).build()).execute().use { resp ->
            if (!resp.isSuccessful) throw ReportException(UNEXPECTED)
            resp.peekBody(1024 * 1024).string()
        }
        val answer = runCatching { AppJson.parseToJsonElement(text).jsonObject }.getOrNull() ?: throw ReportException(UNEXPECTED)
        if (answer["ok"]?.jsonPrimitive?.booleanOrNull != true) throw ReportException(
            when (answer["error"]?.jsonPrimitive?.content) {
                "unauthorized" -> "Zugangsschlüssel ungültig. Bitte in den Rapport-Einstellungen neu eintragen."
                "invalid" -> if (action == "list") OUTDATED else "Die Tabelle hat den Eintrag abgelehnt. Bitte die Angaben prüfen."
                else -> "Fehler in der Google-Tabelle. Bitte später erneut senden."
            }
        )
        answer
    }

    private companion object {
        val JSON = "application/json; charset=utf-8".toMediaType()
        const val UNEXPECTED = "Unerwartete Antwort von Google. Bitte später erneut senden."
        const val OUTDATED = "Das Skript der Google-Tabelle ist veraltet. Bitte den neuen Code.gs einfügen und als neue Version bereitstellen."
        const val NOT_PUBLIC = "Google verlangt eine Anmeldung. In der Bereitstellung muss «Zugriff: Jeder» gewählt sein."
    }
}
