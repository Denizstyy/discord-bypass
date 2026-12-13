package io.github.denizstyy.discorderisim

import android.Manifest
import android.app.Activity
import android.content.ActivityNotFoundException
import android.content.Intent
import android.animation.ValueAnimator
import android.content.pm.PackageManager
import android.net.Uri
import android.net.VpnService
import android.os.Build
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.provider.Settings
import android.view.View
import android.widget.Button
import android.widget.RadioButton
import android.widget.Switch
import android.widget.TextView
import android.widget.Toast

class MainActivity : Activity() {

    companion object {
        const val EXTRA_AUTOSTART = "autostart"
        /** Güncelleme onayı ekranı doğrudan açılabilsin diye: uygulama önde mi? */
        @Volatile var visible = false
        private const val REQ_VPN = 10
    }

    private lateinit var status: TextView
    private lateinit var detail: TextView
    private lateinit var traffic: TextView
    private lateinit var tile: View
    private lateinit var tileHint: TextView
    private lateinit var pills: List<View>
    private lateinit var modeAll: RadioButton
    private lateinit var modeDiscord: RadioButton
    private lateinit var shortcuts: View
    private var lastState: VpnState? = null

    private val ticker = Handler(Looper.getMainLooper())
    private val tick = object : Runnable {
        override fun run() { renderTraffic(); ticker.postDelayed(this, 1000) }
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContentView(R.layout.activity_main)
        status = findViewById(R.id.status)
        detail = findViewById(R.id.detail)
        traffic = findViewById(R.id.traffic)
        tile = findViewById(R.id.tile)
        tileHint = findViewById(R.id.tile_hint)
        pills = listOf(findViewById(R.id.pill1), findViewById(R.id.pill2), findViewById(R.id.pill3))
        modeAll = findViewById(R.id.mode_all)
        modeDiscord = findViewById(R.id.mode_discord)
        shortcuts = findViewById(R.id.shortcuts)

        val only = Prefs.onlyDiscord(this)
        modeAll.isChecked = !only
        modeDiscord.isChecked = only
        val onMode = { onlyDiscord: Boolean ->
            if (onlyDiscord != Prefs.onlyDiscord(this)) {
                Prefs.setOnlyDiscord(this, onlyDiscord)
                if (BypassVpnService.state == VpnState.RUNNING) {
                    // Yeni kapsamla yeniden başlat
                    BypassVpnService.stop(this)
                    ticker.postDelayed({ BypassVpnService.start(this) }, 600)
                }
            }
        }
        modeAll.setOnClickListener { onMode(false) }
        modeDiscord.setOnClickListener { onMode(true) }

        tile.setOnClickListener {
            if (BypassVpnService.state == VpnState.RUNNING) BypassVpnService.stop(this) else requestStart()
        }

        findViewById<Button>(R.id.open_discord).apply {
            setAppIcon(this, BypassVpnService.DISCORD)
            setOnClickListener { openApp(BypassVpnService.DISCORD, "Discord") }
        }
        findViewById<Button>(R.id.open_roblox).apply {
            setAppIcon(this, BypassVpnService.ROBLOX)
            setOnClickListener { openApp(BypassVpnService.ROBLOX, "Roblox") }
        }
        findViewById<Button>(R.id.web_discord).setOnClickListener { openUrl("https://discord.com/app") }
        findViewById<Button>(R.id.web_roblox).setOnClickListener { openUrl("https://www.roblox.com") }

        findViewById<Switch>(R.id.adblock).apply {
            isChecked = Prefs.adblock(this@MainActivity)
            setOnCheckedChangeListener { _, on ->
                Prefs.setAdblock(this@MainActivity, on)
                if (on) AdBlock.prepareAsync(this@MainActivity)  // çalışan VPN'de hemen etkili
            }
        }

        Updater.schedule(this)
        findViewById<Switch>(R.id.auto_update).apply {
            isChecked = Prefs.autoUpdate(this@MainActivity)
            setOnCheckedChangeListener { _, on ->
                Prefs.setAutoUpdate(this@MainActivity, on)
                if (on) checkUpdate()
            }
        }

        val auto = findViewById<Switch>(R.id.autostart)
        auto.isChecked = Prefs.autostart(this)
        auto.setOnCheckedChangeListener { _, on ->
            Prefs.setAutostart(this, on)
            if (on && VpnService.prepare(this) != null) {
                Toast.makeText(this, R.string.autostart_need_permission, Toast.LENGTH_LONG).show()
            }
        }
        findViewById<View>(R.id.always_on).setOnClickListener {
            try { startActivity(Intent(Settings.ACTION_VPN_SETTINGS)) }
            catch (_: ActivityNotFoundException) { startActivity(Intent(Settings.ACTION_SETTINGS)) }
        }

        findViewById<View>(R.id.open_diag).setOnClickListener {
            startActivity(Intent(this, DiagnosticsActivity::class.java))
        }

        if (intent?.getBooleanExtra(EXTRA_AUTOSTART, false) == true) requestStart()
    }

    /** Kısayol düğmesine yüklüyse uygulamanın kendi simgesini koyar. */
    private fun setAppIcon(b: Button, pkg: String) {
        val icon = try { packageManager.getApplicationIcon(pkg) } catch (_: PackageManager.NameNotFoundException) { return }
        val px = (24 * resources.displayMetrics.density).toInt()
        icon.setBounds(0, 0, px, px)
        b.setCompoundDrawablesRelative(icon, null, null, null)
    }

    /** Uygulamayı açar; yüklü değilse Play Store sayfasını açar. */
    private fun openApp(pkg: String, name: String) {
        val launch = packageManager.getLaunchIntentForPackage(pkg)
        if (launch != null) { startActivity(launch); return }
        Toast.makeText(this, getString(R.string.not_installed, name), Toast.LENGTH_SHORT).show()
        try {
            startActivity(Intent(Intent.ACTION_VIEW, Uri.parse("market://details?id=$pkg")))
        } catch (_: ActivityNotFoundException) {
            openUrl("https://play.google.com/store/apps/details?id=$pkg")
        }
    }

    private fun openUrl(url: String) {
        try {
            startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(url)).addCategory(Intent.CATEGORY_BROWSABLE))
        } catch (_: ActivityNotFoundException) {
            Toast.makeText(this, R.string.no_browser, Toast.LENGTH_LONG).show()
        }
    }

    private fun requestStart() {
        askNotificationsOnce()
        val consent = VpnService.prepare(this)
        if (consent != null) startActivityForResult(consent, REQ_VPN)
        else BypassVpnService.start(this)
    }

    override fun onStart() {
        super.onStart()
        visible = true
        checkUpdate()
        BypassVpnService.listener = { render() }
        render()
        ticker.post(tick)
    }

    override fun onStop() {
        visible = false
        BypassVpnService.listener = null
        ticker.removeCallbacks(tick)
        super.onStop()
    }

    @Deprecated("Activity API")
    override fun onActivityResult(requestCode: Int, resultCode: Int, data: Intent?) {
        super.onActivityResult(requestCode, resultCode, data)
        if (requestCode == REQ_VPN) {
            if (resultCode == RESULT_OK) BypassVpnService.start(this)
            else Toast.makeText(this, R.string.vpn_denied, Toast.LENGTH_LONG).show()
        }
    }

    private fun render() {
        val s = BypassVpnService.state
        val running = s == VpnState.RUNNING
        status.setText(
            when (s) {
                VpnState.RUNNING -> R.string.state_on
                VpnState.ERROR -> R.string.state_error
                else -> R.string.state_off
            }
        )
        detail.text = BypassVpnService.message.ifEmpty { getString(R.string.state_off_detail) }
        for (v in listOf(tile, status, detail, traffic)) v.isActivated = running
        tileHint.setText(if (running) R.string.tile_hint_on else R.string.tile_hint_off)
        tile.contentDescription = status.text.toString() + ". " +
            getString(if (running) R.string.stop else R.string.start)
        renderPills(s)
        shortcuts.visibility = if (running) View.VISIBLE else View.GONE
        renderTraffic()
    }

    /** Logodaki üç çubuk: açılınca sırayla yanar, hatada kırmızı çerçeve. */
    private fun renderPills(s: VpnState) {
        val running = s == VpnState.RUNNING
        val animate = running && lastState != null && lastState != VpnState.RUNNING &&
            (Build.VERSION.SDK_INT < 26 || ValueAnimator.areAnimatorsEnabled())
        lastState = s
        pills.forEachIndexed { i, p ->
            p.isSelected = s == VpnState.ERROR
            if (animate) {
                p.isActivated = false
                p.postDelayed({ p.isActivated = BypassVpnService.state == VpnState.RUNNING }, 130L * i)
            } else {
                p.isActivated = running
            }
        }
    }

    private fun renderTraffic() {
        val t = BypassVpnService.traffic()
        if (t == null) { traffic.visibility = View.GONE; return }
        traffic.visibility = View.VISIBLE
        val secs = (System.currentTimeMillis() - BypassVpnService.startedAt) / 1000
        val time = if (secs >= 3600) "%d:%02d:%02d".format(secs / 3600, secs / 60 % 60, secs % 60)
        else "%02d:%02d".format(secs / 60, secs % 60)
        val base = getString(R.string.traffic_fmt, time, size(t.first), size(t.second))
        val ads = AdBlock.blockedCount.get()
        traffic.text = if (Prefs.adblock(this) && ads > 0)
            base + "\n" + getString(R.string.adblock_count, ads.toInt()) else base
    }

    private fun size(b: Long): String = when {
        b >= 1L shl 30 -> "%.2f GB".format(b / (1L shl 30).toDouble())
        b >= 1L shl 20 -> "%.1f MB".format(b / (1L shl 20).toDouble())
        b >= 1L shl 10 -> "%.0f KB".format(b / 1024.0)
        else -> "$b B"
    }

    private fun askNotificationsOnce() {
        if (Build.VERSION.SDK_INT >= 33 &&
            checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED
        ) {
            requestPermissions(arrayOf(Manifest.permission.POST_NOTIFICATIONS), 11)
        }
    }

    /** Yeni sürüm: izin varsa kendiliğinden kurar, yoksa ana ekranda ne yapılacağını söyler. */
    private fun checkUpdate(userTap: Boolean = false) {
        val banner = findViewById<View>(R.id.update_banner)
        val title = findViewById<TextView>(R.id.update_title)
        val sub = findViewById<TextView>(R.id.update_sub)
        fun show(t: String, s: Int, tap: () -> Unit) {
            title.text = t
            sub.setText(s)
            banner.visibility = View.VISIBLE
            banner.setOnClickListener { tap() }
        }
        Thread {
            val v = Updater.newerVersion(this) ?: return@Thread
            val auto = Prefs.autoUpdate(this) || userTap
            val can = Updater.canInstall(this)
            runOnUiThread {
                if (isFinishing) return@runOnUiThread
                when {
                    !can -> show(getString(R.string.update_title, v), R.string.update_need_perm) {
                        try { startActivity(Updater.permissionIntent(this)) }
                        catch (_: ActivityNotFoundException) { openUrl(Updater.APK_URL) }
                    }
                    !auto -> show(getString(R.string.update_title, v), R.string.update_tap) {
                        checkUpdate(userTap = true)
                    }
                    else -> show(getString(R.string.update_installing, v), R.string.update_installing_sub) {}
                }
            }
            if (!can || !auto) return@Thread
            val r = Updater.update(applicationContext)
            runOnUiThread {
                if (isFinishing) return@runOnUiThread
                when (r) {
                    Updater.Result.KEY_CHANGED -> show(getString(R.string.update_title, v), R.string.update_key_changed) {
                        openUrl(Updater.APK_URL)
                    }
                    Updater.Result.FAILED -> show(getString(R.string.update_title, v), R.string.update_failed) {
                        checkUpdate(userTap = true)
                    }
                    Updater.Result.NONE -> { banner.visibility = View.GONE }
                    else -> {}
                }
                Unit
            }
        }.start()
    }
}
