package io.github.denizstyy.discorderisim

import android.app.Activity
import android.content.ClipData
import android.content.ClipboardManager
import android.os.Bundle
import android.view.View
import android.widget.Button
import android.widget.EditText
import android.widget.RadioButton
import android.widget.RadioGroup
import android.widget.TextView
import android.widget.Toast

/** Bağlantı testi ve parçalama yöntemi seçimi. */
class DiagnosticsActivity : Activity() {

    private lateinit var host: EditText
    private lateinit var run: Button
    private lateinit var copy: Button
    private lateinit var output: TextView
    private lateinit var group: RadioGroup
    private val radios = LinkedHashMap<Strategy, RadioButton>()
    @Volatile private var busy = false

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContentView(R.layout.activity_diag)
        host = findViewById(R.id.diag_host)
        run = findViewById(R.id.diag_run)
        copy = findViewById(R.id.diag_copy)
        output = findViewById(R.id.diag_output)
        group = findViewById(R.id.diag_strategy)
        radios[Strategy.TLS_RECORD] = findViewById(R.id.st_tls)
        radios[Strategy.TCP_SEGMENT] = findViewById(R.id.st_tcp)
        radios[Strategy.MIXED] = findViewById(R.id.st_mixed)
        radios[Strategy.NONE] = findViewById(R.id.st_none)

        radios[Prefs.strategy(this)]?.isChecked = true
        for ((s, rb) in radios) rb.setOnClickListener {
            Prefs.setStrategy(this, s)
            Toast.makeText(this, getString(R.string.diag_saved, Diagnostics.label(s)), Toast.LENGTH_SHORT).show()
        }

        findViewById<Button>(R.id.diag_roblox).setOnClickListener { host.setText("roblox.com"); start() }
        findViewById<Button>(R.id.diag_discord).setOnClickListener { host.setText("discord.com"); start() }
        run.setOnClickListener { start() }
        copy.setOnClickListener {
            val cm = getSystemService(ClipboardManager::class.java)
            cm.setPrimaryClip(ClipData.newPlainText("test", output.text))
            Toast.makeText(this, R.string.diag_copied, Toast.LENGTH_SHORT).show()
        }
    }

    private fun start() {
        if (busy) return
        val h = host.text.toString().trim().lowercase()
            .removePrefix("https://").removePrefix("http://").substringBefore('/')
        if (h.isEmpty() || !h.contains('.')) {
            host.error = getString(R.string.diag_bad_host); return
        }
        busy = true
        run.isEnabled = false
        copy.visibility = View.GONE
        output.text = getString(R.string.diag_running)
        Thread {
            val report = Diagnostics.run(h, progress = { msg -> runOnUiThread { output.text = msg } })
            val text = Diagnostics.format(report)
            runOnUiThread {
                busy = false
                run.isEnabled = true
                output.text = text
                copy.visibility = View.VISIBLE
                report.recommended?.let { rec ->
                    if (rec != Strategy.NONE && rec != Prefs.strategy(this)) {
                        radios[rec]?.isChecked = true
                        Prefs.setStrategy(this, rec)
                        Toast.makeText(this, getString(R.string.diag_saved, Diagnostics.label(rec)), Toast.LENGTH_LONG).show()
                    }
                }
            }
        }.start()
    }
}
