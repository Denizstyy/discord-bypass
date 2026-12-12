package io.github.denizstyy.discorderisim

import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.net.VpnService

/**
 * "Telefon açılınca başlat" açıksa VPN'i telefon açıldığında ve uygulama
 * güncellendiğinde kendiliğinden başlatır. VPN izni daha önce verilmiş olmalı
 * (VpnService.prepare null döner); verilmemişse hiçbir şey yapmaz.
 */
class BootReceiver : BroadcastReceiver() {
    override fun onReceive(ctx: Context, intent: Intent) {
        when (intent.action) {
            Intent.ACTION_BOOT_COMPLETED, Intent.ACTION_MY_PACKAGE_REPLACED -> Unit
            else -> return
        }
        Updater.schedule(ctx)
        val afterUpdate = intent.action == Intent.ACTION_MY_PACKAGE_REPLACED && Prefs.restartAfterUpdate(ctx)
        if (afterUpdate) Prefs.setRestartAfterUpdate(ctx, false)
        // Güncellemeden önce VPN açıktıysa, "açılışta başlat" kapalı olsa da yeniden aç
        if (!Prefs.autostart(ctx) && !afterUpdate) return
        if (BypassVpnService.state == VpnState.RUNNING) return
        if (VpnService.prepare(ctx) != null) return  // izin yok: kullanıcı uygulamadan başlatmalı
        try {
            BypassVpnService.start(ctx)
        } catch (_: Exception) {
            // Bazı üreticiler arka plandan başlatmayı engeller; "Her zaman açık VPN" önerilir
        }
    }
}
