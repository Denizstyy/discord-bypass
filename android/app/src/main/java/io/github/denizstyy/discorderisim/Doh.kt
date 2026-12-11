package io.github.denizstyy.discorderisim

import java.io.ByteArrayOutputStream
import java.net.HttpURLConnection
import java.net.InetAddress
import java.net.Proxy
import java.net.URI
import java.util.concurrent.ConcurrentHashMap

/**
 * Şifreli DNS (DNS-over-HTTPS, RFC 8484). Operatörün DNS'i yerine alan
 * adlarını Cloudflare / Google / Quad9 üzerinden çözer.
 *
 * Sunuculara IP adresiyle gidilir, böylece DoH sunucusunun kendisini çözmek
 * için operatör DNS'ine ihtiyaç kalmaz.
 */
object Doh {

    private val SERVERS = listOf(
        "https://1.1.1.1/dns-query",
        "https://8.8.8.8/dns-query",
        "https://9.9.9.9/dns-query",
    )

    private class Entry(val ip: String, val expires: Long)

    private val cache = ConcurrentHashMap<String, Entry>()
    private val IPV4 = Regex("""^\d{1,3}(\.\d{1,3}){3}$""")

    /** Alan adını IPv4 adresine çevirir; başarısızsa null. */
    fun resolve(host: String): String? {
        if (IPV4.matches(host) || host.contains(':')) return host // zaten IP
        val now = System.currentTimeMillis()
        cache[host]?.let { if (it.expires > now) return it.ip }

        var result: Pair<String, Int>? = null
        for (server in SERVERS) {
            result = try { query(server, host) } catch (e: Exception) { null }
            if (result != null) break
        }
        if (result == null) {
            // DoH erişilemiyorsa sistem DNS'ine düş
            result = try {
                InetAddress.getAllByName(host).firstOrNull { it.address.size == 4 }?.hostAddress?.let { it to 60 }
            } catch (e: Exception) { null }
        }
        val (ip, ttl) = result ?: return null
        cache[host] = Entry(ip, now + maxOf(ttl, 60) * 1000L)
        return ip
    }

    private fun query(server: String, host: String): Pair<String, Int>? =
        post(server, buildQuery(host))?.let { parseAnswer(it) }

    /**
     * Ham DNS sorgusunu (UDP 53'ten gelen paketin yükü) şifreli DNS'e iletir ve
     * ham yanıtı döndürür. Sorgu kimliği korunur, her kayıt türü desteklenir.
     * Son başarılı sunucu önce denenir.
     */
    fun forward(query: ByteArray): ByteArray? {
        val first = preferred
        val order = listOf(first) + SERVERS.filter { it != first }
        for (server in order) {
            val r = try { post(server, query) } catch (e: Exception) { null }
            if (r != null && r.size >= 12) { preferred = server; return r }
        }
        return null
    }

    @Volatile private var preferred = SERVERS[0]

    fun resolveAddress(host: String): InetAddress? =
        resolve(host)?.let { try { InetAddress.getByName(it) } catch (e: Exception) { null } }

    private fun post(server: String, body: ByteArray): ByteArray? {
        val conn = URI(server).toURL().openConnection(Proxy.NO_PROXY) as HttpURLConnection
        try {
            conn.connectTimeout = 4000
            conn.readTimeout = 4000
            conn.requestMethod = "POST"
            conn.doOutput = true
            conn.setRequestProperty("content-type", "application/dns-message")
            conn.setRequestProperty("accept", "application/dns-message")
            conn.setFixedLengthStreamingMode(body.size)
            conn.outputStream.use { it.write(body) }
            if (conn.responseCode != 200) return null
            return conn.inputStream.use { it.readBytes() }
        } finally {
            conn.disconnect()
        }
    }

    /** A kaydı için DNS sorgu paketi (ID 0, RD=1). */
    internal fun buildQuery(host: String): ByteArray {
        val out = ByteArrayOutputStream()
        out.write(byteArrayOf(0, 0, 1, 0, 0, 1, 0, 0, 0, 0, 0, 0))
        for (label in host.trimEnd('.').split('.')) {
            val b = label.toByteArray(Charsets.US_ASCII)
            out.write(b.size)
            out.write(b)
        }
        out.write(byteArrayOf(0, 0, 1, 0, 1)) // kök, QTYPE=A, QCLASS=IN
        return out.toByteArray()
    }

    /** Yanıttaki ilk A kaydını (IP, TTL) döndürür. CNAME zincirleri atlanır. */
    internal fun parseAnswer(msg: ByteArray): Pair<String, Int>? {
        if (msg.size < 12) return null
        fun u16(i: Int) = ((msg[i].toInt() and 0xff) shl 8) or (msg[i + 1].toInt() and 0xff)
        if (msg[3].toInt() and 0x0f != 0) return null // RCODE hata
        val qd = u16(4)
        val an = u16(6)
        var p = 12
        fun skipName() {
            while (p < msg.size) {
                val len = msg[p].toInt() and 0xff
                if (len == 0) { p += 1; return }
                if (len and 0xc0 == 0xc0) { p += 2; return } // sıkıştırma işaretçisi
                p += 1 + len
            }
        }
        repeat(qd) { skipName(); p += 4 }
        repeat(an) {
            skipName()
            if (p + 10 > msg.size) return null
            val type = u16(p)
            val ttl = ((u16(p + 4).toLong() shl 16) or u16(p + 6).toLong()).toInt()
            val rdLen = u16(p + 8)
            p += 10
            if (type == 1 && rdLen == 4 && p + 4 <= msg.size) {
                val ip = (0 until 4).joinToString(".") { (msg[p + it].toInt() and 0xff).toString() }
                return ip to ttl
            }
            p += rdLen
        }
        return null
    }
}
