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
import android.net.ConnectivityManager
import android.net.VpnService
import android.os.Build
import android.os.Handler
import android.os.Looper
import android.os.ParcelFileDescriptor
import android.service.quicksettings.TileService
import android.content.ComponentName
import java.io.File
import java.net.Inet6Address

enum class VpnState { STOPPED, RUNNING, ERROR }

/**
 * Normal bir VPN gibi çalışır, ama trafik başka bir sunucuya gitmez:
 *
 *   uygulamalar → VPN arayüzü → hev-socks5-tunnel (yerel, C)
 *               → SocksServer (yerel, 127.0.0.1) → doğrudan internet
 *
 * SocksServer DNS'i şifreli DNS ile cevaplar, TLS bağlantılarının ilk paketini
 * parçalar, UDP'yi (sesli sohbet vb.) olduğu gibi iletir. Kendi soketleri
 * protect() ile VPN'in dışında tutulur.
 */
class BypassVpnService : VpnService() {

    companion object {
        const val ACTION_START = "start"
        const val ACTION_STOP = "stop"
        const val DISCORD = "com.discord"
        const val ROBLOX = "com.roblox.client"
        /** "Yalnızca uygulamalar" kapsamındaki paketler */
        val APPS = listOf(DISCORD, ROBLOX)
        private const val CHANNEL = "durum"
        private const val NOTIF_ID = 1
        private const val MTU = 8500
        private const val TUN_V4 = "10.111.222.1"
        private const val DNS_V4 = "10.111.222.2"
        private const val TUN_V6 = "fd66:6f72:6b::1"

        @Volatile var state = VpnState.STOPPED
            private set
        @Volatile var message = ""
            private set
        @Volatile var startedAt = 0L
            private set

        /** Arayüzün dinlediği durum değişikliği; ana iş parçacığında çağrılır. */
        var listener: (() -> Unit)? = null

        private val main = Handler(Looper.getMainLooper())

        private fun set(ctx: Context, s: VpnState, msg: String) {
            state = s; message = msg
            startedAt = if (s == VpnState.RUNNING) System.currentTimeMillis() else 0L
            main.post { listener?.invoke() }
            try { TileService.requestListeningState(ctx, ComponentName(ctx, VpnTile::class.java)) } catch (_: Exception) {}
        }

        fun start(ctx: Context) {
            ctx.startForegroundService(Intent(ctx, BypassVpnService::class.java).setAction(ACTION_START))
        }

        fun stop(ctx: Context) {
            ctx.startService(Intent(ctx, BypassVpnService::class.java).setAction(ACTION_STOP))
        }

        /** [gönderilen bayt, alınan bayt] ya da null */
        fun traffic(): Pair<Long, Long>? = if (state != VpnState.RUNNING) null else try {
            TProxyService.TProxyGetStats()?.let { it[1] to it[3] }
        } catch (_: Throwable) { null }
    }

    private var tun: ParcelFileDescriptor? = null
    private var socks: SocksServer? = null
    private var tunnelStarted = false

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        if (intent?.action == ACTION_STOP) {
            shutdown(getString(R.string.stopped))
            stopForeground(STOP_FOREGROUND_REMOVE)
            stopSelf()
            return START_NOT_STICKY
        }
        // ACTION_START, "her zaman açık VPN" (android.net.VpnService) ya da sistemin yeniden başlatması
        goForeground(getString(R.string.starting))
        if (tun == null) startTunnel()
        return START_STICKY
    }

    private fun startTunnel() {
        try {
            val app = applicationContext
            if (Prefs.adblock(app)) AdBlock.prepareAsync(app)
            val s = SocksServer(
                protectTcp = { protect(it) }, protectUdp = { protect(it) },
                strategy = { Prefs.strategy(app) },
                // Reklam engelleyici açıksa reklam sunucuları hiç çözülmez
                dns = { q -> (if (Prefs.adblock(app)) AdBlock.answer(q) else null) ?: Doh.forward(q) },
            )
            val port = s.start(1080)
            socks = s

            val config = File(filesDir, "tunnel.yml")
            config.writeText(
                """
                tunnel:
                  mtu: $MTU
                  ipv4: $TUN_V4
                  ipv6: '$TUN_V6'
                socks5:
                  port: $port
                  address: 127.0.0.1
                  udp: 'udp'
                misc:
                  task-stack-size: 81920
                  connect-timeout: 10000
                  tcp-read-write-timeout: 300000
                  udp-read-write-timeout: 60000
                  log-file: 'null'
                  log-level: warn
                """.trimIndent() + "\n"
            )

            val onlyDiscord = Prefs.onlyDiscord(this)
            val b = Builder()
                .setSession(getString(R.string.app_name))
                .setMtu(MTU)
                .addAddress(TUN_V4, 32)
                .addRoute("0.0.0.0", 0)
                .addDnsServer(DNS_V4)
                .setConfigureIntent(openAppIntent())
            b.setMetered(false)
            // IPv6'yı yalnızca bağlı olunan ağda gerçekten varsa yakala; yoksa
            // uygulamalar IPv6 denerken takılır.
            if (hasIpv6()) {
                b.addAddress(TUN_V6, 128)
                b.addRoute("::", 0)
            }
            if (onlyDiscord) {
                var added = 0
                for (pkg in APPS) {
                    try {
                        b.addAllowedApplication(pkg); added++
                    } catch (_: PackageManager.NameNotFoundException) {
                        // yüklü değil: atla
                    }
                }
                if (added == 0) {
                    s.stop(); socks = null
                    fail(getString(R.string.no_discord_install))
                    return
                }
            } else {
                b.addDisallowedApplication(packageName) // kendi trafiğimiz (DoH) VPN'e girmesin
            }

            val fd = b.establish()
            if (fd == null) {
                s.stop(); socks = null
                fail(getString(R.string.vpn_denied))
                return
            }
            tun = fd

            if (!TProxyService.TProxyStartService(config.absolutePath, fd.fd)) {
                shutdown(null)
                fail(getString(R.string.tunnel_failed))
                return
            }
            tunnelStarted = true

            val scope = getString(if (onlyDiscord) R.string.scope_discord else R.string.scope_all)
            set(this, VpnState.RUNNING, scope)
            goForeground(getString(R.string.notif_on, scope))

            // Yapılandırma hatasında tünel hemen kapanır: bir saniye sonra kontrol et
            Handler(Looper.getMainLooper()).postDelayed({
                if (tun != null && !TProxyService.TProxyIsRunning()) {
                    shutdown(null)
                    fail(getString(R.string.tunnel_failed))
                }
            }, 1000)
        } catch (e: Throwable) {
            shutdown(null)
            fail(getString(R.string.start_failed, e.message ?: e.javaClass.simpleName))
        }
    }

    private fun hasIpv6(): Boolean = try {
        val cm = getSystemService(ConnectivityManager::class.java)
        val lp = cm.getLinkProperties(cm.activeNetwork)
        lp != null && lp.linkAddresses.any { la ->
            val a = la.address
            a is Inet6Address && !a.isLinkLocalAddress && !a.isSiteLocalAddress && !a.isLoopbackAddress
        } && lp.routes.any { it.isDefaultRoute && it.destination.address is Inet6Address }
    } catch (_: Exception) { false }

    private fun fail(msg: String) {
        set(this, VpnState.ERROR, msg)
        stopForeground(STOP_FOREGROUND_REMOVE)
        stopSelf()
    }

    private fun shutdown(msg: String?) {
        if (tunnelStarted) {
            try { TProxyService.TProxyStopService() } catch (_: Throwable) {}
            tunnelStarted = false
        }
        try { tun?.close() } catch (_: Exception) {}
        tun = null
        socks?.stop(); socks = null
        if (msg != null) set(this, VpnState.STOPPED, msg)
    }

    override fun onRevoke() {
        // Kullanıcı başka bir VPN açtı ya da ayarlardan kapattı
        shutdown(getString(R.string.revoked))
        stopForeground(STOP_FOREGROUND_REMOVE)
        stopSelf()
    }

    override fun onDestroy() {
        if (tun != null || socks != null) shutdown(getString(R.string.stopped))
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

    private fun openAppIntent(): PendingIntent = PendingIntent.getActivity(
        this, 0, Intent(this, MainActivity::class.java), PendingIntent.FLAG_IMMUTABLE
    )
}
