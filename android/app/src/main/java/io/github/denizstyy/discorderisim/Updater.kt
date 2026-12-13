package io.github.denizstyy.discorderisim

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.job.JobInfo
import android.app.job.JobScheduler
import android.content.ComponentName
import android.content.Context
import android.content.Intent
import android.content.pm.PackageInfo
import android.content.pm.PackageInstaller
import android.content.pm.PackageManager
import android.net.Uri
import android.os.Build
import android.provider.Settings
import org.json.JSONObject
import java.io.File
import java.net.HttpURLConnection
import java.net.URL

/**
 * Kendiliğinden güncelleme (masaüstündeki git pull'un karşılığı).
 *
 * 6 saatte bir GitHub'daki son sürüme bakar; yenisi varsa APK'yı indirir, aynı anahtarla
 * imzalandığını ve gerçekten daha yeni olduğunu doğrular, Android'in paket yükleyicisiyle
 * kurar. Android 12+ ve uygulama bir kere kendini güncelledikten sonra soru sormadan kurulur;
 * daha eskilerde ya da ilk seferde Android bir kere "Güncelle" onayı ister.
 */
object Updater {
    private const val API = "https://api.github.com/repos/Denizstyy/discord-bypass/releases/latest"
    const val APK_URL = "https://github.com/Denizstyy/discord-bypass/releases/latest/download/DiscordErisim.apk"
    private const val INTERVAL_MS = 6 * 3600 * 1000L
    private const val JOB_ID = 4201
    private const val CHANNEL = "guncelleme"
    private const val NOTIF_ID = 4202
    const val ACTION_STATUS = "io.github.denizstyy.discorderisim.GUNCELLEME_DURUMU"

    enum class Result { NONE, INSTALLING, NEED_PERMISSION, KEY_CHANGED, FAILED }

    @Volatile private var lastCheck = 0L
    @Volatile private var cached: String? = null
    @Volatile var busy = false
        private set

    // ------------------------------------------------------------ sürüm bilgisi --

    private fun ownInfo(ctx: Context, flags: Long = 0): PackageInfo {
        val pm = ctx.packageManager
        return if (Build.VERSION.SDK_INT >= 33)
            pm.getPackageInfo(ctx.packageName, PackageManager.PackageInfoFlags.of(flags))
        else @Suppress("DEPRECATION") pm.getPackageInfo(ctx.packageName, flags.toInt())
    }

    fun cachedVersion(): String? = cached

    fun currentVersion(ctx: Context): String = ownInfo(ctx).versionName ?: "0"

    /** Daha yeni bir sürüm varsa numarasını döner (ağ işlemi: ana iş parçacığında çağırmayın). */
    fun newerVersion(ctx: Context, force: Boolean = false): String? {
        val now = System.currentTimeMillis()
        if (force || now - lastCheck > INTERVAL_MS) {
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

    // ---------------------------------------------------------------- güncelle --

    fun canInstall(ctx: Context) = ctx.packageManager.canRequestPackageInstalls()

    /** "Bilinmeyen uygulamaları yükle" izni ekranı (bir kere verilir). */
    fun permissionIntent(ctx: Context) =
        Intent(Settings.ACTION_MANAGE_UNKNOWN_APP_SOURCES, Uri.parse("package:" + ctx.packageName))

    /**
     * Yeni sürüm varsa indirip kurar. Arka plan işinden ve ana ekrandan çağrılır;
     * ana iş parçacığında çağırmayın.
     */
    fun update(ctx: Context, force: Boolean = false): Result {
        if (busy) return Result.INSTALLING
        newerVersion(ctx, force) ?: return Result.NONE
        if (!canInstall(ctx)) return Result.NEED_PERMISSION
        busy = true
        try {
            val apk = download(ctx) ?: return Result.FAILED
            when (verify(ctx, apk)) {
                Verify.OK -> Unit
                Verify.KEY_CHANGED -> return Result.KEY_CHANGED
                Verify.NOT_NEWER, Verify.BAD -> return Result.NONE
            }
            // Güncellemeden sonra VPN açıksa yeniden açılsın
            Prefs.setRestartAfterUpdate(ctx, BypassVpnService.state == VpnState.RUNNING)
            install(ctx, apk)
            return Result.INSTALLING
        } catch (_: Exception) {
            return Result.FAILED
        } finally {
            busy = false
        }
    }

    private fun download(ctx: Context): File? {
        val out = File(ctx.cacheDir, "guncelleme.apk")
        var url = URL(APK_URL)
        repeat(5) {
            val c = url.openConnection() as HttpURLConnection
            c.connectTimeout = 15_000
            c.readTimeout = 30_000
            c.instanceFollowRedirects = false
            try {
                when (c.responseCode) {
                    in 300..399 -> { url = URL(url, c.getHeaderField("Location")); return@repeat }
                    200 -> {
                        c.inputStream.use { i -> out.outputStream().use { o -> i.copyTo(o) } }
                        return out
                    }
                    else -> return null
                }
            } finally {
                c.disconnect()
            }
        }
        return null
    }

    private enum class Verify { OK, KEY_CHANGED, NOT_NEWER, BAD }

    /** İndirilen APK bu uygulamanın daha yeni bir sürümü mü, aynı anahtarla mı imzalı? */
    private fun verify(ctx: Context, apk: File): Verify {
        val pm = ctx.packageManager
        val flags = PackageManager.GET_SIGNING_CERTIFICATES.toLong()
        val info = (if (Build.VERSION.SDK_INT >= 33)
            pm.getPackageArchiveInfo(apk.path, PackageManager.PackageInfoFlags.of(flags))
        else @Suppress("DEPRECATION") pm.getPackageArchiveInfo(apk.path, flags.toInt()))
            ?: return Verify.BAD
        if (info.packageName != ctx.packageName) return Verify.BAD
        val own = ownInfo(ctx, flags)
        if (info.longVersionCode <= own.longVersionCode) return Verify.NOT_NEWER
        val theirs = info.signingInfo?.apkContentsSigners?.map { it.toCharsString() }?.toSet()
        val mine = own.signingInfo?.apkContentsSigners?.map { it.toCharsString() }?.toSet()
        if (theirs.isNullOrEmpty() || mine.isNullOrEmpty()) {
            // Arşivden imza okunamadıysa paket yükleyici yine de denetler
            return Verify.OK
        }
        return if (theirs == mine) Verify.OK else Verify.KEY_CHANGED
    }

    private fun install(ctx: Context, apk: File) {
        val installer = ctx.packageManager.packageInstaller
        val params = PackageInstaller.SessionParams(PackageInstaller.SessionParams.MODE_FULL_INSTALL)
        params.setAppPackageName(ctx.packageName)
        if (Build.VERSION.SDK_INT >= 31) {
            params.setRequireUserAction(PackageInstaller.SessionParams.USER_ACTION_NOT_REQUIRED)
        }
        val id = installer.createSession(params)
        installer.openSession(id).use { s ->
            s.openWrite("DiscordErisim.apk", 0, apk.length()).use { o ->
                apk.inputStream().use { it.copyTo(o) }
                s.fsync(o)
            }
            val pi = PendingIntent.getBroadcast(
                ctx, id,
                Intent(ctx, UpdateReceiver::class.java).setAction(ACTION_STATUS),
                PendingIntent.FLAG_UPDATE_CURRENT or
                    (if (Build.VERSION.SDK_INT >= 31) PendingIntent.FLAG_MUTABLE else 0)
            )
            s.commit(pi.intentSender)
        }
    }

    // ---------------------------------------------------------- arka plan işi --

    fun schedule(ctx: Context) {
        val js = ctx.getSystemService(JobScheduler::class.java) ?: return
        if (js.getPendingJob(JOB_ID) != null) return
        // Zamanlanamazsa uygulama yine açılsın; güncelleme ana ekrandan da denetlenir
        try {
            js.schedule(
                JobInfo.Builder(JOB_ID, ComponentName(ctx, UpdateJob::class.java))
                    .setRequiredNetworkType(JobInfo.NETWORK_TYPE_ANY)
                    .setPeriodic(INTERVAL_MS)
                    .setPersisted(true)
                    .build()
            )
        } catch (_: Exception) {
        }
    }

    // ------------------------------------------------------------- bildirimler --

    fun notify(ctx: Context, title: String, text: String, tap: Intent) {
        val nm = ctx.getSystemService(NotificationManager::class.java) ?: return
        if (nm.getNotificationChannel(CHANNEL) == null) {
            nm.createNotificationChannel(
                NotificationChannel(CHANNEL, ctx.getString(R.string.update_channel),
                    NotificationManager.IMPORTANCE_DEFAULT))
        }
        val pi = PendingIntent.getActivity(ctx, NOTIF_ID, tap.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK),
            PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT)
        val n = Notification.Builder(ctx, CHANNEL)
            .setSmallIcon(R.drawable.ic_notif)
            .setContentTitle(title)
            .setContentText(text)
            .setContentIntent(pi)
            .setAutoCancel(true)
            .build()
        try { nm.notify(NOTIF_ID, n) } catch (_: SecurityException) {}
    }
}
