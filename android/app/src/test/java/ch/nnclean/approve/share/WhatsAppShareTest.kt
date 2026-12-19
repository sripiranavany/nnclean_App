package ch.nnclean.approve.share

import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class WhatsAppShareTest {
    @Test fun businessFirstOnlyInstalled() {
        assertEquals(listOf("com.whatsapp.w4b", "com.whatsapp"), WhatsAppShare.targets { true }.map { it.packageName })
        assertEquals(listOf("com.whatsapp"), WhatsAppShare.targets { it == "com.whatsapp" }.map { it.packageName })
        assertTrue(WhatsAppShare.targets { false }.isEmpty())
    }

    @Test fun fileNameOnlyFromValidIds() {
        assertEquals("nnclean-status-2027-03-15.jpg", WhatsAppShare.fileName("2027-03-15"))
        try {
            WhatsAppShare.fileName("../../x"); throw AssertionError("accepted a path")
        } catch (_: IllegalArgumentException) {
        }
    }
}
