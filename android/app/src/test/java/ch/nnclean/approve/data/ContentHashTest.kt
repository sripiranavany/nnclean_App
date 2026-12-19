package ch.nnclean.approve.data

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class ContentHashTest {
    // Vectors computed with generator/store.py content_hash(): both sides must agree byte for byte.
    @Test fun matchesPythonGenerator() {
        val images = mapOf("story" to "abc".toByteArray(), "feed" to byteArrayOf(0, 1, 2, -1))
        assertEquals(
            "655ced17b81d18800d4d5ee8be623ffc1899b33b204f3f71108a37999c76ee7e",
            ContentHash.compute("Grüezi Bern – Frühling!\n\n#nnclean", images),
        )
    }

    @Test fun noImages() {
        assertEquals("df4eaa908c33a7939c6635d22f1c6cd0800a84a571f3dc03b971804bc1315fa9", ContentHash.compute("x", emptyMap()))
    }

    @Test fun anyChangeChangesHash() {
        val base = ContentHash.compute("a", mapOf("feed" to byteArrayOf(1)))
        assertTrue(base != ContentHash.compute("b", mapOf("feed" to byteArrayOf(1))))
        assertTrue(base != ContentHash.compute("a", mapOf("feed" to byteArrayOf(2))))
        assertTrue(base != ContentHash.compute("a", mapOf("story" to byteArrayOf(1))))
    }

    @Test fun validAndShort() {
        assertTrue(ContentHash.isValid("a".repeat(64)))
        assertFalse(ContentHash.isValid("A".repeat(64)))
        assertFalse(ContentHash.isValid(null))
        assertEquals("655c ed17 b81d", ContentHash.short("655ced17b81d18800d4d"))
    }
}
