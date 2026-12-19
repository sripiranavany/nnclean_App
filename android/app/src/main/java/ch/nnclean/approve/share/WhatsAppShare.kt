package ch.nnclean.approve.share

import android.content.ActivityNotFoundException
import android.content.ClipData
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import androidx.core.content.FileProvider
import ch.nnclean.approve.data.PostIds
import java.io.File

/**
 * WhatsApp Status has no API: the app hands the story banner (1080x1920) to WhatsApp with a share
 * Intent and the owner picks "Mein Status". Only the exact bytes the app downloaded and hash-checked
 * are shared, from a private cache folder exposed through a FileProvider (no storage permission).
 */
object WhatsAppShare {
    data class Target(val packageName: String, val label: String)

    val KNOWN = listOf(
        Target("com.whatsapp.w4b", "WhatsApp Business"),
        Target("com.whatsapp", "WhatsApp"),
    )

    /** Installed WhatsApp variants, Business first (the owner's business account). */
    fun targets(installed: (String) -> Boolean): List<Target> = KNOWN.filter { installed(it.packageName) }

    fun installed(context: Context): List<Target> = targets { pkg ->
        try {
            context.packageManager.getPackageInfo(pkg, 0); true
        } catch (_: PackageManager.NameNotFoundException) {
            false
        }
    }

    fun fileName(postId: String): String {
        require(PostIds.isValid(postId)) { "invalid post id" }
        return "nnclean-status-$postId.jpg"
    }

    /** Writes the banner to cache/share/ (older files removed) and returns a content:// URI. */
    private fun stage(context: Context, postId: String, jpeg: ByteArray): android.net.Uri {
        val dir = File(context.cacheDir, "share").apply { mkdirs() }
        dir.listFiles()?.forEach { it.delete() }
        val file = File(dir, fileName(postId)).apply { writeBytes(jpeg) }
        return FileProvider.getUriForFile(context, "${context.packageName}.share", file)
    }

    /**
     * Opens WhatsApp (or WhatsApp Business) with the image. With [target] null, Android's share sheet
     * is shown instead (e.g. no WhatsApp installed). Returns false if nothing could handle it.
     */
    fun share(context: Context, postId: String, jpeg: ByteArray, target: Target?): Boolean {
        val uri = stage(context, postId, jpeg)
        val send = Intent(Intent.ACTION_SEND).apply {
            type = "image/jpeg"
            putExtra(Intent.EXTRA_STREAM, uri)
            clipData = ClipData.newRawUri("", uri)
            addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
            target?.let { setPackage(it.packageName) }
        }
        val intent = if (target == null) Intent.createChooser(send, "Status-Bild teilen") else send
        return try {
            context.startActivity(intent.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)); true
        } catch (_: ActivityNotFoundException) {
            false
        }
    }
}
