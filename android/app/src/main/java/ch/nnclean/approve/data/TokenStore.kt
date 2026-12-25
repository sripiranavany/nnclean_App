package ch.nnclean.approve.data

import android.content.Context
import android.security.keystore.KeyGenParameterSpec
import android.security.keystore.KeyProperties
import android.util.Base64
import androidx.core.content.edit
import java.security.GeneralSecurityException
import java.security.KeyStore
import javax.crypto.Cipher
import javax.crypto.KeyGenerator
import javax.crypto.SecretKey
import javax.crypto.spec.GCMParameterSpec

interface TokenStore {
    fun load(): String?
    fun save(token: String)
    fun clear()
}

/**
 * A secret (by default the GitHub token), encrypted with an AES-256-GCM key that lives in the Android Keystore
 * (not exportable, never leaves the device). Only the ciphertext is stored in app-private
 * SharedPreferences, which are excluded from backups. The token is never logged.
 */
class KeystoreTokenStore(
    context: Context,
    prefsName: String = "secure_token",
    private val alias: String = "nnclean_github_token",
) : TokenStore {
    private val prefs = context.getSharedPreferences(prefsName, Context.MODE_PRIVATE)

    private fun key(): SecretKey {
        val ks = KeyStore.getInstance(PROVIDER).apply { load(null) }
        (ks.getEntry(alias, null) as? KeyStore.SecretKeyEntry)?.let { return it.secretKey }
        val gen = KeyGenerator.getInstance(KeyProperties.KEY_ALGORITHM_AES, PROVIDER)
        gen.init(
            KeyGenParameterSpec.Builder(alias, KeyProperties.PURPOSE_ENCRYPT or KeyProperties.PURPOSE_DECRYPT)
                .setBlockModes(KeyProperties.BLOCK_MODE_GCM)
                .setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_NONE)
                .setKeySize(256)
                .build()
        )
        return gen.generateKey()
    }

    override fun save(token: String) {
        val cipher = Cipher.getInstance(TRANSFORMATION)
        cipher.init(Cipher.ENCRYPT_MODE, key())
        val ct = cipher.doFinal(token.toByteArray(Charsets.UTF_8))
        prefs.edit(commit = true) { // synchronous: the token must be stored before we continue
            putString(IV, Base64.encodeToString(cipher.iv, Base64.NO_WRAP))
            putString(CT, Base64.encodeToString(ct, Base64.NO_WRAP))
        }
    }

    override fun load(): String? {
        val iv = prefs.getString(IV, null) ?: return null
        val ct = prefs.getString(CT, null) ?: return null
        return try {
            val cipher = Cipher.getInstance(TRANSFORMATION)
            cipher.init(Cipher.DECRYPT_MODE, key(), GCMParameterSpec(128, Base64.decode(iv, Base64.NO_WRAP)))
            String(cipher.doFinal(Base64.decode(ct, Base64.NO_WRAP)), Charsets.UTF_8)
        } catch (_: GeneralSecurityException) {
            clear() // key lost (e.g. device restore): ask for the token again
            null
        } catch (_: IllegalArgumentException) {
            clear()
            null
        }
    }

    override fun clear() {
        prefs.edit(commit = true) { clear() }
        try {
            KeyStore.getInstance(PROVIDER).apply { load(null) }.deleteEntry(alias)
        } catch (_: GeneralSecurityException) {
        } catch (_: java.io.IOException) {
        }
    }

    private companion object {
        const val PROVIDER = "AndroidKeyStore"
        const val TRANSFORMATION = "AES/GCM/NoPadding"
        const val IV = "iv"
        const val CT = "ct"
    }
}

object Tokens {
    /** Only fine-grained tokens: a classic token (ghp_) can't be limited to one repo + Actions. */
    fun problem(token: String): String? = when {
        token.isBlank() -> "Bitte Token eingeben."
        token.startsWith("ghp_") || token.startsWith("gho_") || token.startsWith("ghu_") ->
            "Das ist ein klassischer Token. Bitte einen Fine-grained Token verwenden (beginnt mit github_pat_)."
        !token.startsWith("github_pat_") -> "Ein Fine-grained Token beginnt mit github_pat_."
        token.any { it.isWhitespace() } || token.length > 255 -> "Der Token enthält ungültige Zeichen."
        else -> null
    }
}
