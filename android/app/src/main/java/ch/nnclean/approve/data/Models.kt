package ch.nnclean.approve.data

import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonObject

val AppJson = Json { ignoreUnknownKeys = true; explicitNulls = false }

object Status {
    const val WAITING = "approved_pending"
    const val SCHEDULED = "scheduled"
    const val PARTIAL = "partially_published"
    const val PUBLISHED = "published"
    const val REJECTED = "rejected"
    const val EXPIRED = "expired"

    fun label(status: String?): String = when (status) {
        WAITING -> "Wartet auf Freigabe"
        SCHEDULED -> "Geplant"
        PARTIAL -> "Teilweise veröffentlicht"
        PUBLISHED -> "Veröffentlicht"
        REJECTED -> "Abgelehnt"
        EXPIRED -> "Abgelaufen"
        else -> status ?: "Unbekannt"
    }
}

private val SWISS = java.time.ZoneId.of("Europe/Zurich")
private val SHOWN = java.time.format.DateTimeFormatter.ofPattern("dd.MM.yyyy, HH:mm")

/** "2026-12-25T07:00:00+00:00" -> 25.12.2026, 08:00 (Swiss time); null if missing or malformed. */
fun swissTime(iso: String?): String? = parseInstant(iso)?.atZone(SWISS)?.format(SHOWN)

fun parseInstant(iso: String?): java.time.Instant? =
    iso?.let { runCatching { java.time.OffsetDateTime.parse(it).toInstant() }.getOrNull() }

@Serializable
data class Highlight(val icon: String = "task_alt", val text: String = "")

@Serializable
data class BannerText(
    val headline: String = "",
    @SerialName("headline_accent") val headlineAccent: String = "",
    val ribbon: String = "",
    val subline: String = "",
    val highlights: List<Highlight> = emptyList(),
)

/** pending/<id>.json as written by generator/store.py. Content of a public repo: treat as untrusted. */
@Serializable
data class PendingPost(
    val id: String,
    val status: String = "",
    val revision: Int = 0,
    val caption: String = "",
    @SerialName("caption_body") val captionBody: String? = null,
    val hashtags: List<String> = emptyList(),
    @SerialName("banner_text") val bannerText: BannerText = BannerText(),
    val images: Map<String, String> = emptyMap(),
    @SerialName("content_sha256") val contentSha256: String = "",
    @SerialName("text_source") val textSource: String? = null,
    @SerialName("ai_generated") val aiGenerated: Boolean = false,
    @SerialName("photo_credit") val photoCredit: JsonObject? = null,
    val publish: JsonObject? = null,
    @SerialName("last_error") val lastError: String? = null,
    @SerialName("created_at") val createdAt: String? = null,
    /** "greeting" for holiday greetings (generator/greetings.py), else absent. */
    val kind: String? = null,
    @SerialName("publish_at") val publishAt: String? = null,
    @SerialName("publish_until") val publishUntil: String? = null,
) {
    val canApprove get() = status == Status.WAITING || status == Status.PARTIAL
    /** A scheduled greeting can still be edited or rejected until it is posted (a change needs a new approval). */
    val canChange get() = status == Status.WAITING || status == Status.SCHEDULED
    val canRegenerate get() = status == Status.WAITING || status == Status.SCHEDULED || status == Status.REJECTED
    val isGreeting get() = kind == "greeting"

    /** True if approving now only schedules the post (its publish time is still ahead). */
    fun approvalSchedules(now: java.time.Instant = java.time.Instant.now()): Boolean =
        parseInstant(publishAt)?.isAfter(now) == true
}

@Serializable
data class WorkflowRun(
    val name: String? = null,
    @SerialName("display_title") val displayTitle: String? = null,
    val status: String? = null,
    val conclusion: String? = null,
    @SerialName("created_at") val createdAt: String? = null,
    @SerialName("html_url") val htmlUrl: String? = null,
) {
    val label: String
        get() = when {
            status != "completed" -> "läuft…"
            conclusion == "success" -> "erfolgreich"
            conclusion == "failure" -> "fehlgeschlagen"
            else -> conclusion ?: "?"
        }
}

/** Text limits from generator/config.json ("limits"), so the edit screen matches the validator. */
data class Limits(
    val headline: Int = 24,
    val accent: Int = 26,
    val ribbon: Int = 34,
    val sublineMin: Int = 40,
    val sublineMax: Int = 160,
    val highlight: Int = 26,
    val captionMin: Int = 250,
    val captionMax: Int = 1100,
    val hashtagsMax: Int = 6,
    val greetingCaptionMin: Int = 120,
    val greetingCaptionMax: Int = 700,
) {
    /** Greetings have no ribbon/highlights and their own caption length (config.json "greetings"). */
    fun forPost(post: PendingPost) =
        if (post.isGreeting) copy(captionMin = greetingCaptionMin, captionMax = greetingCaptionMax) else this
}

data class RepoConfig(val owner: String, val repo: String, val branch: String = "main") {
    companion object {
        private val NAME = Regex("^[A-Za-z0-9_.-]{1,100}$")
        private val BRANCH = Regex("^[A-Za-z0-9_./-]{1,100}$")
        fun isValid(owner: String, repo: String, branch: String) =
            NAME.matches(owner) && NAME.matches(repo) && BRANCH.matches(branch) &&
                ".." !in branch && owner != "." && repo != "." && repo != ".."
    }
}

object PostIds {
    private val ID = Regex("^\\d{4}-\\d{2}-\\d{2}(-\\d{1,2})?$")
    private val FILE = Regex("^(\\d{4}-\\d{2}-\\d{2}(-\\d{1,2})?)\\.json$")
    private val IMAGE = Regex("^[a-z]{1,20}(-[0-9a-f]{6,64})?\\.jpg$")

    fun isValid(id: String) = ID.matches(id)
    fun fromFileName(name: String): String? = FILE.matchEntire(name)?.groupValues?.get(1)
    fun isValidImageName(name: String) = IMAGE.matches(name)
}
