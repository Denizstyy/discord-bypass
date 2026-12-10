package io.github.denizstyy.discorderisim

import android.Manifest
import android.app.Activity
import android.content.Intent
import android.content.pm.PackageManager
import android.net.VpnService
import android.os.Build
import android.os.Bundle
import android.view.View
import android.widget.Button
import android.widget.CheckBox
import android.widget.TextView
import android.widget.Toast

class MainActivity : Activity() {

    private val reqVpn = 10
    private lateinit var status: TextView
    private lateinit var detail: TextView
    private lateinit var toggle: Button
    private lateinit var chrome: CheckBox
    private lateinit var openDiscord: Button
    private lateinit var dot: View

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContentView(R.layout.activity_main)
        status = findViewById(R.id.status)
        detail = findViewById(R.id.detail)
        toggle = findViewById(R.id.toggle)
        chrome = findViewById(R.id.chrome)
        openDiscord = findViewById(R.id.open_discord)
        dot = findViewById(R.id.dot)

        chrome.isChecked = Prefs.includeChrome(this)
        chrome.setOnCheckedChangeListener { _, on ->
            Prefs.setIncludeChrome(this, on)
            if (BypassVpnService.state == VpnState.RUNNING) {
                Toast.makeText(this, R.string.restart_hint, Toast.LENGTH_LONG).show()
            }
        }

        toggle.setOnClickListener {
            if (BypassVpnService.state == VpnState.RUNNING) {
                BypassVpnService.stop(this)
            } else {
                askNotificationsOnce()
                val consent = VpnService.prepare(this)
                if (consent != null) startActivityForResult(consent, reqVpn)
                else onActivityResult(reqVpn, RESULT_OK, null)
            }
        }

        openDiscord.setOnClickListener {
            val i = packageManager.getLaunchIntentForPackage(BypassVpnService.DISCORD)
            if (i != null) startActivity(i)
            else Toast.makeText(this, R.string.no_discord, Toast.LENGTH_LONG).show()
        }
    }

    override fun onStart() {
        super.onStart()
        BypassVpnService.listener = { render() }
        render()
    }

    override fun onStop() {
        BypassVpnService.listener = null
        super.onStop()
    }

    @Deprecated("Activity API")
    override fun onActivityResult(requestCode: Int, resultCode: Int, data: Intent?) {
        super.onActivityResult(requestCode, resultCode, data)
        if (requestCode == reqVpn) {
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
        toggle.setText(if (running) R.string.stop else R.string.start)
        toggle.isActivated = running
        dot.isActivated = running
        dot.isSelected = s == VpnState.ERROR
        openDiscord.visibility = if (running) View.VISIBLE else View.GONE
    }

    private fun askNotificationsOnce() {
        if (Build.VERSION.SDK_INT >= 33 &&
            checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED
        ) {
            requestPermissions(arrayOf(Manifest.permission.POST_NOTIFICATIONS), 11)
        }
    }
}
