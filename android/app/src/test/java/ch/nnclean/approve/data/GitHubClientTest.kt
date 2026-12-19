package ch.nnclean.approve.data

import kotlinx.coroutines.test.runTest
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import mockwebserver3.MockResponse
import mockwebserver3.MockWebServer
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Assert.fail
import org.junit.Before
import org.junit.Test

class GitHubClientTest {
    private val server = MockWebServer()
    private val token = "github_pat_TESTTOKEN_do_not_leak"
    private lateinit var gh: GitHubClient

    @Before fun setUp() {
        server.start()
        gh = GitHubClient(RepoConfig("owner", "nnclean"), token, apiBase = server.url("/"))
    }

    @After fun tearDown() = server.close()

    private fun respond(code: Int, body: String = "", headers: Map<String, String> = emptyMap()) {
        val b = MockResponse.Builder().code(code).body(body)
        headers.forEach { (k, v) -> b.addHeader(k, v) }
        server.enqueue(b.build())
    }

    @Test fun approveDispatchSendsOnlyIdAndHash() = runTest {
        respond(204)
        val hash = "b".repeat(64)
        gh.dispatch(GitHubClient.PUBLISH, mapOf("post_id" to "2027-03-15", "content_sha256" to hash))
        val req = server.takeRequest()
        assertEquals("POST", req.method)
        assertEquals("/repos/owner/nnclean/actions/workflows/publish.yml/dispatches", req.url.encodedPath)
        assertEquals("Bearer $token", req.headers["Authorization"])
        assertFalse("token must never be in the URL", req.url.toString().contains(token))
        val body = AppJson.parseToJsonElement(req.body!!.utf8()).jsonObject
        assertEquals("main", body["ref"]!!.jsonPrimitive.content)
        val inputs = body["inputs"]!!.jsonObject
        assertEquals(setOf("post_id", "content_sha256"), inputs.keys)
        assertEquals(hash, inputs["content_sha256"]!!.jsonPrimitive.content)
    }

    @Test fun unknownWorkflowRefused() = runTest {
        try {
            gh.dispatch("generate.yml", emptyMap()); fail()
        } catch (_: IllegalArgumentException) {
        }
        assertEquals(0, server.requestCount)
    }

    @Test fun listsOnlyPostFilesNewestFirst() = runTest {
        respond(200, """[{"name":"2027-03-08.json","type":"file"},{"name":"2027-03-15.json","type":"file"},
            {"name":"backgrounds","type":"dir"},{"name":"notes.txt","type":"file"}]""")
        assertEquals(listOf("2027-03-15", "2027-03-08"), gh.listPendingIds())
        val req = server.takeRequest()
        assertEquals("/repos/owner/nnclean/contents/pending", req.url.encodedPath)
        assertEquals("main", req.url.queryParameter("ref"))
    }

    @Test fun noPendingFolderIsEmpty() = runTest {
        respond(404, """{"message":"Not Found"}""")
        assertTrue(gh.listPendingIds().isEmpty())
    }

    @Test fun imageUsesRawContentsApi() = runTest {
        respond(200, "JPEGDATA")
        assertEquals("JPEGDATA", gh.image("2027-03-15", "feed-0123456789.jpg").decodeToString())
        val req = server.takeRequest()
        assertEquals("/repos/owner/nnclean/contents/docs/posts/2027-03-15/feed-0123456789.jpg", req.url.encodedPath)
        assertEquals("application/vnd.github.raw+json", req.headers["Accept"])
    }

    @Test fun pathInjectionBlocked() = runTest {
        for ((id, name) in listOf("../../x" to "feed.jpg", "2027-03-15" to "../../../secrets.jpg")) {
            try {
                gh.image(id, name); fail("$id $name")
            } catch (_: IllegalArgumentException) {
            }
        }
        assertEquals(0, server.requestCount)
    }

    @Test fun postIdMustMatchFile() = runTest {
        respond(200, """{"id":"2027-01-01","status":"approved_pending"}""")
        try {
            gh.pendingPost("2027-03-15"); fail()
        } catch (_: java.io.IOException) {
        }
    }

    @Test fun errorsAreFriendlyAndNeverContainToken() = runTest {
        respond(401, """{"message":"Bad credentials"}""")
        try {
            gh.listPendingIds(); fail()
        } catch (e: GitHubException) {
            assertEquals(401, e.code)
            assertTrue(e.message!!.startsWith("Token ungültig"))
            assertFalse(e.message!!.contains(token))
        }
    }

    @Test fun checkAccessReadsWorkflowsAndExpiry() = runTest {
        respond(200, """{"total_count":2,"workflows":[{"path":".github/workflows/publish.yml"},{"path":".github/workflows/review.yml"}]}""",
            mapOf("github-authentication-token-expiration" to "2027-03-19 12:00:00 UTC"))
        val access = gh.checkAccess()
        assertEquals(setOf("publish.yml", "review.yml"), access.workflows)
        assertEquals("2027-03-19 12:00:00 UTC", access.tokenExpires)
    }

    @Test fun limitsFromConfig() {
        val cfg = AppJson.parseToJsonElement("""{"limits":{"headline_max_chars":30,"caption_max_chars":900}}""").jsonObject
        val l = GitHubClient.limits(cfg)
        assertEquals(30, l.headline)
        assertEquals(900, l.captionMax)
        assertEquals(Limits().ribbon, l.ribbon)
    }
}
