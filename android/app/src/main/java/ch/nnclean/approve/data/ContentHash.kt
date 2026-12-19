package ch.nnclean.approve.data

import java.security.MessageDigest

/**
 * Same hash as generator/store.py content_hash():
 * sha256("caption\0" + caption, then for each image name in sorted order: "\0" + name + "\0" + bytes).
 * The app recomputes it from the downloaded caption and banners, so the hash it shows (and sends
 * with Approve) belongs to exactly what the owner sees. The publish workflow re-checks it.
 */
object ContentHash {
    fun compute(caption: String, images: Map<String, ByteArray>): String {
        val md = MessageDigest.getInstance("SHA-256")
        md.update("caption\u0000".toByteArray(Charsets.UTF_8))
        md.update(caption.toByteArray(Charsets.UTF_8))
        for (name in images.keys.sorted()) {
            md.update(0)
            md.update(name.toByteArray(Charsets.UTF_8))
            md.update(0)
            md.update(images.getValue(name))
        }
        return md.digest().joinToString("") { "%02x".format(it) }
    }

    private val HEX64 = Regex("^[0-9a-f]{64}$")
    fun isValid(hash: String?): Boolean = hash != null && HEX64.matches(hash)

    /** Short form for the screen, grouped for reading aloud / comparing: "3f9a 12c0 7be4". */
    fun short(hash: String): String = hash.take(12).chunked(4).joinToString(" ")
}
