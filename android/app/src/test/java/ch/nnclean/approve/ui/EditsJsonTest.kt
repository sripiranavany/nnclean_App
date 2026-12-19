package ch.nnclean.approve.ui

import ch.nnclean.approve.data.AppJson
import ch.nnclean.approve.data.BannerText
import ch.nnclean.approve.data.Highlight
import ch.nnclean.approve.data.PendingPost
import kotlinx.serialization.json.jsonArray
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

class EditsJsonTest {
    private val post = PendingPost(
        id = "2027-03-15", status = "approved_pending", captionBody = "Alter Text", hashtags = listOf("#nnclean", "#Bern"),
        bannerText = BannerText("Titel", "Zusatz", "Band", "Untertitel", listOf(Highlight("eco", "A"), Highlight("bolt", "B"))),
    )

    @Test fun unchangedIsNull() = assertNull(editsJson(post, EditDraft.of(post)))

    @Test fun onlyChangedFieldsAreSent() {
        val draft = EditDraft.of(post).copy(headline = " Neuer Titel ", hashtags = "#nnclean  #Umzug")
        val o = AppJson.parseToJsonElement(editsJson(post, draft)!!).jsonObject
        assertEquals(setOf("headline", "hashtags"), o.keys)
        assertEquals("Neuer Titel", o["headline"]!!.jsonPrimitive.content)
        assertEquals(listOf("#nnclean", "#Umzug"), o["hashtags"]!!.jsonArray.map { it.jsonPrimitive.content })
    }

    @Test fun highlightsKeepIcons() {
        val draft = EditDraft.of(post).copy(highlights = listOf("A", "Neu"))
        val hl = AppJson.parseToJsonElement(editsJson(post, draft)!!).jsonObject["highlights"]!!.jsonArray
        assertEquals("bolt", hl[1].jsonObject["icon"]!!.jsonPrimitive.content)
        assertEquals("Neu", hl[1].jsonObject["text"]!!.jsonPrimitive.content)
    }
}
