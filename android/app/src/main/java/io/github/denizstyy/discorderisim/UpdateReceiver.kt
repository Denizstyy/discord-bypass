package io.github.denizstyy.discorderisim

import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.pm.PackageInstaller
import android.os.Build

/** Paket yükleyicinin sonucu: onay gerekiyorsa onay ekranını açar ya da bildirim gösterir. */
class UpdateReceiver : BroadcastReceiver() {
    override fun onReceive(ctx: Context, intent: Intent) {
        when (intent.getIntExtra(PackageInstaller.EXTRA_STATUS, PackageInstaller.STATUS_FAILURE)) {
            PackageInstaller.STATUS_PENDING_USER_ACTION -> {
                val confirm = (if (Build.VERSION.SDK_INT >= 33)
                    intent.getParcelableExtra(Intent.EXTRA_INTENT, Intent::class.java)
                else @Suppress("DEPRECATION") intent.getParcelableExtra(Intent.EXTRA_INTENT))
                    ?: return
                if (MainActivity.visible) {
                    // Uygulama açıksa Android'in "Güncelle" onayı hemen çıksın
                    ctx.startActivity(confirm.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK))
                } else {
                    Updater.notify(ctx, ctx.getString(R.string.update_ready_title),
                        ctx.getString(R.string.update_ready_text), confirm)
                }
            }
            PackageInstaller.STATUS_SUCCESS -> Unit  // uygulama yeniden başlar (BootReceiver)
            else -> Prefs.setRestartAfterUpdate(ctx, false)
        }
    }
}
