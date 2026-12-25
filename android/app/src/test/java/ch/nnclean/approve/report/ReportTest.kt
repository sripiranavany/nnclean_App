package ch.nnclean.approve.report

import ch.nnclean.approve.data.AppJson
import kotlinx.coroutines.test.runTest
import kotlinx.serialization.json.JsonNull
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.jsonObject
import mockwebserver3.MockResponse
import mockwebserver3.MockWebServer
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Assert.fail
import org.junit.Before
import org.junit.Test
import java.time.LocalDate
import java.time.LocalTime
import java.time.ZoneId
import java.time.ZonedDateTime

class ReportTest {
    private val server = MockWebServer()
    private val key = "a1".repeat(32)
    private val draft = ReportDraft(date = "2026-12-24", work = " Büro gereinigt ", invoice = "RE-0012", cash = "1'200.50", hours = "7,5")

    @Before fun setUp() = server.start()
    @After fun tearDown() = server.close()

    private fun client() = ReportClient(server.url("/exec"), key, answerFrom = { it.encodedPath == "/answer" })

    private fun redirect(to: String) = server.enqueue(MockResponse.Builder().code(302).addHeader("Location", to).build())
    private fun answer(body: String) {
        redirect("/answer")
        server.enqueue(MockResponse.Builder().code(200).body(body).build())
    }

    @Test fun amounts() {
        assertEquals(1200.5, ReportDraft.amount("1'200.50")!!, 0.0)
        assertEquals(7.5, ReportDraft.amount("7,5")!!, 0.0)
        assertEquals(0.5, ReportDraft.amount("0.5")!!, 0.0)
        listOf("", "0012", "-5", "1.234", "abc", "=1+1", "1e5").forEach { assertNull(it, ReportDraft.amount(it)) }
    }

    @Test fun jsonFields() {
        val o = draft.toJson()
        assertEquals(setOf("id", "date", "work", "invoice", "cash", "hours"), o.keys)
        assertEquals(JsonPrimitive("Büro gereinigt"), o["work"])
        assertEquals(JsonPrimitive("RE-0012"), o["invoice"])
        assertEquals(JsonPrimitive(1200.5), o["cash"])
        assertEquals(JsonPrimitive(80.0), draft.copy(invoice = "80").toJson()["invoice"])
        assertEquals(JsonPrimitive("0012"), draft.copy(invoice = "0012").toJson()["invoice"])
        val empty = ReportDraft(work = "x").toJson()
        listOf("invoice", "cash", "hours").forEach { assertEquals(JsonNull, empty[it]) }
    }

    @Test fun validation() {
        val today = LocalDate.of(2026, 12, 24)
        assertNull(draft.problem(today))
        assertNull(ReportDraft(date = "2026-12-24", work = "x").problem(today))
        assertNotNull(draft.copy(date = "2026-12-25").problem(today))
        assertNotNull(draft.copy(work = "  ").problem(today))
        assertNotNull(draft.copy(cash = "viel").problem(today))
        assertNotNull(draft.copy(hours = "1000").problem(today))
    }

    @Test fun configChecks() {
        val id = "AKfycb" + "x".repeat(40)
        assertNull(ReportConfig.urlProblem("https://script.google.com/macros/s/$id/exec"))
        assertNull(ReportConfig.urlProblem("https://script.google.com/a/macros/nnclean.ch/s/$id/exec"))
        listOf("http://script.google.com/macros/s/$id/exec", "https://script.google.com/macros/s/$id/dev",
            "https://script.google.com.evil.ch/macros/s/$id/exec").forEach { assertNotNull(it, ReportConfig.urlProblem(it)) }
        assertNull(ReportConfig.keyProblem(key))
        assertNotNull(ReportConfig.keyProblem("kurz"))
    }

    @Test fun savesAndFollowsAnswerWithoutTheKey() = runTest {
        answer("""{"ok":true,"no":12}""")
        assertEquals(12, client().save(draft))
        val post = server.takeRequest()
        assertEquals("POST", post.method)
        assertFalse("key must never be in the URL", post.url.toString().contains(key))
        val body = AppJson.parseToJsonElement(post.body!!.utf8()).jsonObject
        assertEquals(JsonPrimitive(key), body["key"])
        assertEquals(draft.toJson(), body["entry"])
        val get = server.takeRequest()
        assertEquals("GET", get.method)
        assertEquals(0L, get.bodySize)
    }

    @Test fun listsEntriesByDay() = runTest {
        answer("""{"ok":true,"entries":[{"no":"1","date":"2026-12-23","work":"A","invoice":"0012","cash":"","hours":"3"},
            {"no":"9","date":"2026-12-24","work":"B","invoice":"","cash":"120","hours":"4.5"},
            {"no":"10","date":"2026-12-24","work":"C","invoice":"","cash":"offen","hours":"3"}]}""")
        val days = ReportEntry.byDay(client().list())
        assertEquals(listOf("2026-12-24", "2026-12-23"), days.keys.toList())
        val (c, b) = days.getValue("2026-12-24")
        assertEquals("10", c.no)
        assertEquals("CHF 120.00", b.cashLabel)
        assertEquals("4.5 Std", b.hoursLabel)
        assertEquals("offen", c.cashLabel) // typed into the sheet by hand
        assertNull(c.invoiceLabel)
        assertEquals("0012", days.getValue("2026-12-23").single().invoiceLabel)
        assertEquals("CHF 1850.50", c.copy(invoice = "1850.5").invoiceLabel)
        assertEquals("7.5 Std · CHF 120.00 bar", ReportEntry.totals(listOf(b, c)))
        assertNull(ReportEntry.totals(emptyList()))
    }

    @Test fun oldScriptIsExplained() = runTest {
        answer("""{"ok":false,"error":"invalid"}""")
        try {
            client().list()
            fail()
        } catch (e: ReportException) {
            assertTrue(e.message!!.contains("veraltet"))
        }
    }

    @Test fun loginRedirectIsNotFollowed() = runTest {
        redirect("/ServiceLogin")
        failsWith("Jeder")
        assertEquals(1, server.requestCount)
    }

    @Test fun errorsAreReported() = runTest {
        answer("""{"ok":false,"error":"unauthorized"}"""); failsWith("Zugangsschlüssel")
        answer("""{"ok":false,"error":"invalid"}"""); failsWith("abgelehnt")
        answer("<html>Fehler</html>"); failsWith("Unerwartete")
    }

    private suspend fun failsWith(text: String) {
        try {
            client().save(draft)
        } catch (e: ReportException) {
            assertTrue(e.message, e.message!!.contains(text))
            return
        }
        fail("expected: $text")
    }

    @Test fun nextReminder() {
        val zone = ZoneId.of("Europe/Zurich")
        val six = LocalTime.of(18, 0)
        fun at(s: String) = ZonedDateTime.of(java.time.LocalDateTime.parse(s), zone)
        assertEquals(at("2026-12-24T18:00"), Reminder.nextAt(at("2026-12-24T09:00"), six))
        assertEquals(at("2026-12-25T18:00"), Reminder.nextAt(at("2026-12-24T18:00"), six))
        assertEquals(at("2027-03-28T18:00"), Reminder.nextAt(at("2027-03-27T18:05"), six)) // clocks change overnight
    }
}
