package io.github.denizstyy.discorderisim

import android.app.PendingIntent
import android.content.Intent
import android.net.VpnService
import android.os.Build
import android.service.quicksettings.Tile
import android.service.quicksettings.TileService

/** Hızlı ayarlar kutucuğu: bildirim panelinden tek dokunuşla aç/kapat. */
class VpnTile : TileService() {

    override fun onStartListening() {
        super.onStartListening()
        render()
    }

    override fun onClick() {
        super.onClick()
        if (BypassVpnService.state == VpnState.RUNNING) {
            BypassVpnService.stop(this)
        } else if (VpnService.prepare(this) == null) {
            BypassVpnService.start(this)
        } else {
            // İlk kez: VPN izni için uygulamayı aç
            val i = Intent(this, MainActivity::class.java)
                .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
                .putExtra(MainActivity.EXTRA_AUTOSTART, true)
            if (Build.VERSION.SDK_INT >= 34) {
                startActivityAndCollapse(PendingIntent.getActivity(this, 2, i, PendingIntent.FLAG_IMMUTABLE))
            } else {
                @Suppress("DEPRECATION", "StartActivityAndCollapseDeprecated")
                startActivityAndCollapse(i)
            }
        }
        render()
    }

    private fun render() {
        val t = qsTile ?: return
        val on = BypassVpnService.state == VpnState.RUNNING
        t.state = if (on) Tile.STATE_ACTIVE else Tile.STATE_INACTIVE
        t.label = getString(R.string.tile_label)
        if (Build.VERSION.SDK_INT >= 29) t.subtitle = getString(if (on) R.string.state_on else R.string.state_off)
        t.updateTile()
    }
}
