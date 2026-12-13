package io.github.denizstyy.discorderisim

import android.content.Context
import java.io.File
import java.net.HttpURLConnection
import java.net.URL
import java.util.concurrent.atomic.AtomicLong

/**
 * Reklam engelleyici (masaüstündeki discord_bypass.AdBlock'un karşılığı).
 *
 * Reklam ve izleme sunucularının listesi (StevenBlack/hosts) günde bir indirilir; bu
 * adlar için DNS sorgusuna "böyle bir alan adı yok" denir, reklam hiç yüklenmez.
 */
object AdBlock {
    private const val LIST_URL = "https://raw.githubusercontent.com/StevenBlack/hosts/master/hosts"
    private const val MAX_AGE_MS = 24 * 3600 * 1000L
    /** Bunlar asla engellenmez: engel aşmanın ve güncellemenin kendisi bozulmasın. */
    private val NEVER = listOf(
        "discord.com", "discord.gg", "discordapp.com", "discordapp.net", "discord.media",
        "discordcdn.com", "roblox.com", "rbxcdn.com", "github.com", "githubusercontent.com",
        "cloudflare-dns.com", "dns.google",
    )

    @Volatile private var names: Set<String> = emptySet()
    @Volatile private var loading = false
    val blockedCount = AtomicLong()

    val size get() = names.size

    private fun file(ctx: Context) = File(ctx.filesDir, "reklam.txt")

    /** Listeyi dosyadan yükler, eskiyse yeniler. Ağ işlemi: ana iş parçacığında çağırmayın. */
    @Synchronized
    fun prepare(ctx: Context, force: Boolean = false) {
        if (loading) return
        loading = true
        try {
            val f = file(ctx)
            if (names.isEmpty() && f.exists()) names = parse(f.readText())
            val old = !f.exists() || System.currentTimeMillis() - f.lastModified() > MAX_AGE_MS
            if (force || old) download(f)?.let { names = it }
        } catch (_: Exception) {
        } finally {
            loading = false
        }
    }

    fun prepareAsync(ctx: Context) {
        val app = ctx.applicationContext
        Thread { prepare(app) }.start()
    }

    private fun download(f: File): Set<String>? = try {
        val c = URL(LIST_URL).openConnection() as HttpURLConnection
        c.connectTimeout = 15_000
        c.readTimeout = 60_000
        try {
            if (c.responseCode != 200) null
            else {
                val parsed = parse(c.inputStream.bufferedReader().readText())
                if (parsed.size < 1000) null  // bozuk ya da yarım indirme
                else {
                    val tmp = File(f.path + ".yeni")
                    tmp.writeText(parsed.joinToString("\n"))
                    tmp.renameTo(f)
                    parsed
                }
            }
        } finally {
            c.disconnect()
        }
    } catch (_: Exception) {
        null
    }

    /** hosts biçimi ("0.0.0.0 alan.adı") ya da satır başına bir alan adı. */
    internal fun parse(text: String): Set<String> {
        val out = HashSet<String>(100_000)
        for (raw in text.lineSequence()) {
            val line = raw.substringBefore('#').trim()
            if (line.isEmpty()) continue
            val parts = line.split(' ', '\t').filter { it.isNotEmpty() }
            val name = (if (parts.size >= 2 && (parts[0] == "0.0.0.0" || parts[0] == "127.0.0.1"))
                parts[1] else parts[0]).lowercase().trimEnd('.')
            if ('.' in name && name != "0.0.0.0" && name != "localhost") out.add(name)
        }
        return out
    }

    fun blocked(host: String): Boolean {
        val set = names
        if (set.isEmpty()) return false
        val name = host.lowercase().trimEnd('.')
        if (NEVER.any { name == it || name.endsWith(".$it") }) return false
        var i = 0
        while (true) {
            if (set.contains(name.substring(i))) return true
            val dot = name.indexOf('.', i)
            if (dot < 0 || name.indexOf('.', dot + 1) < 0) return false  // TLD'ye gelindi
            i = dot + 1
        }
    }

    /**
     * Ham DNS sorgusu engelli bir ad içinse "böyle bir alan adı yok" (NXDOMAIN) yanıtı,
     * değilse null (sorgu şifreli DNS'e gider).
     */
    fun answer(q: ByteArray): ByteArray? {
        if (q.size < 17 || names.isEmpty()) return null
        val sb = StringBuilder()
        var off = 12
        while (off < q.size) {
            val n = q[off].toInt() and 0xff
            if (n == 0) { off++; break }
            if (n and 0xC0 != 0 || off + 1 + n > q.size) return null
            if (sb.isNotEmpty()) sb.append('.')
            sb.append(String(q, off + 1, n, Charsets.US_ASCII))
            off += 1 + n
        }
        val qEnd = off + 4
        if (qEnd > q.size || sb.isEmpty() || !blocked(sb.toString())) return null
        blockedCount.incrementAndGet()
        val r = q.copyOf(qEnd)
        val rd = q[2].toInt() and 0x01
        r[2] = (0x81 or rd).toByte()   // yanıt, özyineleme istendi bilgisi korunur
        r[3] = 0x83.toByte()           // özyineleme var, NXDOMAIN
        r[4] = 0; r[5] = 1             // 1 soru
        for (k in 6 until 12) r[k] = 0 // yanıt, yetki, ek kaydı yok
        return r
    }
}
