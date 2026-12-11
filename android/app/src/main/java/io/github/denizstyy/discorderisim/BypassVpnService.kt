package io.github.denizstyy.discorderisim

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.content.pm.ServiceInfo
import android.graphics.drawable.Icon
import android.net.ProxyInfo
import android.net.VpnService
import android.os.Build
import android.os.Handler
import android.os.Looper
import android.os.ParcelFileDescriptor
import java.io.FileInputStream
import java.io.FileOutputStream

/**
 * "VPN" yalnızca bir taşıyıcıdır: trafiği başka bir sunucuya göndermez.
 *
 * Seçilen uygulamalara (Discord, isteğe bağlı Chrome) sistem HTTP proxy'si olarak
 * telefondaki yerel ProxyServer'ı (127.0.0.1) verir. Bu uygulamalar bağlantılarını
 * proxy'ye açar; proxy DoH ile çözer ve ilk TLS paketini parçalayarak hedefe gider.
 * Proxy'nin kendi soketleri protect() ile VPN'in dışında tutulur.
 *
 * Proxy kullanmayan trafikten UDP (sesli sohbet, DNS) UdpForwarder ile gerçek ağa iletilir;
 * proxy'yi kullanmayan TCP atılır.
 */
enum class VpnState { STOPPED, RUNNING, ERROR }

class BypassVpnService : VpnService() {

    companion object {
        const val ACTION_START = "start"
        const val ACTION_STOP = "stop"
        const val DISCORD = "com.discord"
        const val CHROME = "com.android.chrome"
        private const val CHANNEL = "durum"
        private const val NOTIF_ID = 1

        @Volatile var state = VpnState.STOPPED
            private set
        @Volatile var message = ""
            private set
        @Volatile var port = 0
            private set

        /** Arayüzün dinlediği durum değişikliği; ana iş parçacığında çağrılır. */
        var listener: (() -> Unit)? = null

        private val main = Handler(Looper.getMainLooper())

        private fun set(s: VpnState, msg: String, p: Int = 0) {
            state = s; message = msg; port = p
            main.post { listener?.invoke() }
        }

        fun start(ctx: Context) {
            val i = Intent(ctx, BypassVpnService::class.java).setAction(ACTION_START)
            ctx.startForegroundService(i)
        }

        fun stop(ctx: Context) {
            ctx.startService(Intent(ctx, BypassVpnService::class.java).setAction(ACTION_STOP))
        }
    }

    private var tun: ParcelFileDescriptor? = null
    private var proxy: ProxyServer? = null
    private var drain: Thread? = null
    private var udp: UdpForwarder? = null

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        if (intent?.action == ACTION_STOP) {
            shutdown("Durduruldu")
            stopForegroundCompat()
            stopSelf()
            return START_NOT_STICKY
        }
        goForeground("Başlatılıyor…")
        if (tun == null) startTunnel()
        return START_STICKY
    }

    private fun startTunnel() {
        try {
            val p = ProxyServer(protect = { protect(it) })
            val boundPort = p.start(8881)
            proxy = p

            val includeChrome = Prefs.includeChrome(this)
            val b = Builder()
                .setSession(getString(R.string.app_name))
                .addAddress("10.111.222.1", 32)
                .addRoute("0.0.0.0", 0)
                .setMtu(1500)
                .setBlocking(true)
                .setHttpProxy(ProxyInfo.buildDirectProxy("127.0.0.1", boundPort))
                .setConfigureIntent(openAppIntent())

            val apps = mutableListOf<String>()
            for (pkg in listOfNotNull(DISCORD, if (includeChrome) CHROME else null)) {
                try {
                    b.addAllowedApplication(pkg); apps += pkg
                } catch (_: PackageManager.NameNotFoundException) {
                }
            }
            if (apps.isEmpty()) {
                p.stop(); proxy = null
                fail("Discord yüklü değil. Önce Play Store'dan Discord'u kurun.")
                return
            }

            val fd = b.establish()
            if (fd == null) {
                p.stop(); proxy = null
                fail("VPN izni verilmedi.")
                return
            }
            tun = fd

            // VPN arayüzüne düşen (proxy kullanmayan) paketler: UDP (sesli sohbet, DNS)
            // gerçek ağa iletilir, geri kalanı atılır.
            val fwd = UdpForwarder(FileInputStream(fd.fileDescriptor), FileOutputStream(fd.fileDescriptor), { protect(it) })
            udp = fwd
            drain = Thread({ fwd.run() }, "tun").apply { isDaemon = true; start() }

            val who = if (apps.size == 2) "Discord ve Chrome" else if (apps[0] == DISCORD) "Discord" else "Chrome"
            set(VpnState.RUNNING, "$who için açık · 127.0.0.1:$boundPort", boundPort)
            goForeground("$who için açık")
        } catch (e: Exception) {
            shutdown(null)
            fail("Başlatılamadı: ${e.message ?: e.javaClass.simpleName}")
        }
    }

    private fun fail(msg: String) {
        set(VpnState.ERROR, msg)
        stopForegroundCompat()
        stopSelf()
    }

    private fun shutdown(msg: String?) {
        udp?.stop(); udp = null
        drain?.interrupt(); drain = null
        try { tun?.close() } catch (_: Exception) {}
        tun = null
        proxy?.stop(); proxy = null
        if (msg != null) set(VpnState.STOPPED, msg)
    }

    override fun onRevoke() {
        // Kullanıcı başka bir VPN açtı ya da ayarlardan kapattı
        shutdown("Başka bir VPN devreye girdiği için durdu")
        stopForegroundCompat()
        stopSelf()
    }

    override fun onDestroy() {
        if (tun != null || proxy != null) shutdown("Durduruldu")
        super.onDestroy()
    }

    // ---------------------------------------------------------------- bildirim --

    private fun goForeground(text: String) {
        val nm = getSystemService(NotificationManager::class.java)
        if (nm.getNotificationChannel(CHANNEL) == null) {
            nm.createNotificationChannel(
                NotificationChannel(CHANNEL, getString(R.string.channel_name), NotificationManager.IMPORTANCE_LOW)
            )
        }
        val stopPi = PendingIntent.getService(
            this, 1, Intent(this, BypassVpnService::class.java).setAction(ACTION_STOP),
            PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT
        )
        val n = Notification.Builder(this, CHANNEL)
            .setSmallIcon(R.drawable.ic_notif)
            .setContentTitle(getString(R.string.app_name))
            .setContentText(text)
            .setOngoing(true)
            .setContentIntent(openAppIntent())
            .addAction(Notification.Action.Builder(Icon.createWithResource(this, R.drawable.ic_notif), getString(R.string.stop), stopPi).build())
            .build()
        if (Build.VERSION.SDK_INT >= 34) {
            startForeground(NOTIF_ID, n, ServiceInfo.FOREGROUND_SERVICE_TYPE_SPECIAL_USE)
        } else {
            startForeground(NOTIF_ID, n)
        }
    }

    private fun stopForegroundCompat() {
        stopForeground(STOP_FOREGROUND_REMOVE)
    }

    private fun openAppIntent(): PendingIntent = PendingIntent.getActivity(
        this, 0, Intent(this, MainActivity::class.java), PendingIntent.FLAG_IMMUTABLE
    )
}
