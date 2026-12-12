package io.github.denizstyy.discorderisim

import android.content.Context
import android.os.Build
import org.json.JSONObject
import java.net.HttpURLConnection
import java.net.URL

/**
 * GitHub'daki son sürümü denetler (masaüstündeki kendiliğinden güncellemenin karşılığı).
 * Android, uygulamanın kendini sessizce güncellemesine izin vermediği için yeni sürüm
 * varsa ana ekranda indirme kutusu gösterilir; yükleme bir dokunuşla yapılır.
 */
object Updater {
    private const val API = "https://api.github.com/repos/Denizstyy/discord-bypass/releases/latest"
    const val APK_URL = "https://github.com/Denizstyy/discord-bypass/releases/latest/download/DiscordErisim.apk"
    private const val INTERVAL_MS = 6 * 3600 * 1000L

    @Volatile private var lastCheck = 0L
    @Volatile private var cached: String? = null

    fun currentVersion(ctx: Context): String {
        val pm = ctx.packageManager
        val info = if (Build.VERSION.SDK_INT >= 33)
            pm.getPackageInfo(ctx.packageName, android.content.pm.PackageManager.PackageInfoFlags.of(0))
        else @Suppress("DEPRECATION") pm.getPackageInfo(ctx.packageName, 0)
        return info.versionName ?: "0"
    }

    /** Daha yeni bir sürüm varsa numarasını döner (ağ işlemi: ana iş parçacığında çağırmayın). */
    fun newerVersion(ctx: Context): String? {
        val now = System.currentTimeMillis()
        if (now - lastCheck > INTERVAL_MS) {
            fetch()?.let { cached = it; lastCheck = now }
        }
        val latest = cached ?: return null
        return if (isNewer(latest, currentVersion(ctx))) latest else null
    }

    private fun fetch(): String? = try {
        val c = URL(API).openConnection() as HttpURLConnection
        c.connectTimeout = 8_000
        c.readTimeout = 8_000
        c.setRequestProperty("Accept", "application/vnd.github+json")
        try {
            if (c.responseCode != 200) null
            else JSONObject(c.inputStream.bufferedReader().readText())
                .optString("tag_name").removePrefix("v").ifEmpty { null }
        } finally {
            c.disconnect()
        }
    } catch (_: Exception) {
        null
    }

    /** "2.10" > "2.9" gibi sayısal karşılaştırma. */
    internal fun isNewer(a: String, b: String): Boolean {
        val x = a.split('.').map { it.toIntOrNull() ?: 0 }
        val y = b.split('.').map { it.toIntOrNull() ?: 0 }
        for (i in 0 until maxOf(x.size, y.size)) {
            val d = x.getOrElse(i) { 0 } - y.getOrElse(i) { 0 }
            if (d != 0) return d > 0
        }
        return false
    }
}
