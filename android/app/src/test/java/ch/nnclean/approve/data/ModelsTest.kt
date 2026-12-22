package ch.nnclean.approve.data

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class ModelsTest {
    @Test fun parsesStagedPostAndIgnoresUnknownFields() {
        val json = """
            {"id": "2027-03-15", "status": "approved_pending", "revision": 2, "caption": "Hallo\n\n#nnclean",
             "caption_body": "Hallo", "hashtags": ["#nnclean"], "new_field": {"x": 1},
             "banner_text": {"headline": "Frühling", "headline_accent": "in Bern", "ribbon": "R", "subline": "S",
                             "highlights": [{"icon": "eco", "text": "Gründlich"}]},
             "images": {"feed": "feed-0123456789.jpg", "story": "story-abcdef0123.jpg"},
             "content_sha256": "${"a".repeat(64)}", "photo_credit": null, "publish": {"facebook": null}}
        """.trimIndent()
        val p = AppJson.decodeFromString(PendingPost.serializer(), json)
        assertEquals("2027-03-15", p.id)
        assertEquals("in Bern", p.bannerText.headlineAccent)
        assertEquals("eco", p.bannerText.highlights.single().icon)
        assertTrue(p.canApprove && p.canChange && p.canRegenerate)
    }

    @Test fun statusRules() {
        val published = PendingPost(id = "2027-01-01", status = Status.PUBLISHED)
        assertFalse(published.canApprove || published.canChange || published.canRegenerate)
        val partial = PendingPost(id = "2027-01-01", status = Status.PARTIAL)
        assertTrue(partial.canApprove); assertFalse(partial.canChange)
        val rejected = PendingPost(id = "2027-01-01", status = Status.REJECTED)
        assertTrue(rejected.canRegenerate); assertFalse(rejected.canApprove)
    }

    @Test fun postIdsAndImageNames() {
        assertEquals("2027-03-15", PostIds.fromFileName("2027-03-15.json"))
        assertEquals("2027-03-15-2", PostIds.fromFileName("2027-03-15-2.json"))
        for (bad in listOf("../x.json", "2027-03-15.json.bak", "README.md", "2027-3-15.json")) assertNull(bad, PostIds.fromFileName(bad))
        assertTrue(PostIds.isValidImageName("feed-0123456789.jpg"))
        assertTrue(PostIds.isValidImageName("feed.jpg"))
        for (bad in listOf("../feed.jpg", "feed.png", "a/b.jpg", "FEED.jpg", ".jpg")) assertFalse(bad, PostIds.isValidImageName(bad))
    }

    @Test fun repoConfigValidation() {
        assertTrue(RepoConfig.isValid("someone", "nnclean", "main"))
        assertFalse(RepoConfig.isValid("some one", "nnclean", "main"))
        assertFalse(RepoConfig.isValid("someone", "..", "main"))
        assertFalse(RepoConfig.isValid("someone", "nnclean", "../main"))
        assertFalse(RepoConfig.isValid("", "nnclean", "main"))
    }

    @Test fun onlyFineGrainedTokens() {
        assertNull(Tokens.problem("github_pat_11ABCDEFG0_abcdefghijklmnopqrstuvwxyz"))
        assertTrue(Tokens.problem("ghp_abcdefghijklmnopqrstuvwxyz0123456789") != null)
        assertTrue(Tokens.problem("") != null)
        assertTrue(Tokens.problem("github_pat_ab cd") != null)
    }

    @Test fun greetingScheduleAndLimits() {
        val json = """
            {"id": "2026-12-25-1", "status": "scheduled", "kind": "greeting",
             "publish_at": "2026-12-25T07:00:00+00:00", "publish_until": "2026-12-26T22:59:00+00:00"}
        """.trimIndent()
        val p = AppJson.decodeFromString(PendingPost.serializer(), json)
        assertTrue(p.isGreeting)
        assertEquals("Geplant", Status.label(p.status))
        assertEquals("25.12.2026, 08:00", swissTime(p.publishAt))           // winter: UTC+1
        assertEquals("01.08.2027, 08:00", swissTime("2027-08-01T06:00:00+00:00"))  // summer: UTC+2
        assertNull(swissTime("not a date"))
        assertFalse(p.canApprove)
        assertTrue(p.canChange && p.canRegenerate)  // still editable/rejectable until posted
        assertTrue(p.approvalSchedules(java.time.Instant.parse("2026-12-24T12:00:00Z")))
        assertFalse(p.approvalSchedules(java.time.Instant.parse("2026-12-25T07:30:00Z")))
        assertEquals(120, Limits().forPost(p).captionMin)
        assertEquals(250, Limits().forPost(p.copy(kind = null)).captionMin)
    }
}
