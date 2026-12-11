package io.github.denizstyy.discorderisim

import java.io.EOFException
import java.net.ConnectException
import java.net.InetAddress
import java.net.InetSocketAddress
import java.net.Proxy
import java.net.Socket
import java.net.SocketException
import java.net.SocketTimeoutException
import java.security.cert.CertificateException
import javax.net.ssl.SSLException
import javax.net.ssl.SSLHandshakeException
import javax.net.ssl.SSLSocket
import javax.net.ssl.SSLSocketFactory

/**
 * Bir sitenin neden açılmadığını adım adım ölçer:
 *   1. Operatör DNS'i ne diyor, şifreli DNS ne diyor?
 *   2. IP adresine TCP bağlantısı kurulabiliyor mu? (kurulamıyorsa IP engeli)
 *   3. Her parçalama yöntemiyle TLS el sıkışması ve HTTP yanıtı alınabiliyor mu?
 */
object Diagnostics {

    class Result(val ok: Boolean, val text: String, val millis: Long = 0)

    class Report(
        val host: String,
        val systemDns: List<String>?,
        val systemDnsError: String?,
        val doh: String?,
        val tcp: Result?,
        val tls: List<Pair<Strategy, Result>>,
    ) {
        val working: List<Strategy> get() = tls.filter { it.second.ok }.map { it.first }

        /** En az müdahale eden çalışan yöntem: önce NONE, sonra TCP_SEGMENT, TLS_RECORD, MIXED */
        val recommended: Strategy?
            get() = listOf(Strategy.NONE, Strategy.TCP_SEGMENT, Strategy.TLS_RECORD, Strategy.MIXED)
                .firstOrNull { it in working }

        /** Operatör DNS'i şifreli DNS'ten farklı adres verdi mi (DNS engelinin işareti; CDN'lerde normal de olabilir). */
        val dnsDiffers: Boolean
            get() = doh != null && systemDns != null && doh !in systemDns
    }

    fun run(
        host: String,
        progress: (String) -> Unit = {},
        systemResolve: (String) -> List<String> = { h -> InetAddress.getAllByName(h).mapNotNull { it.hostAddress } },
        resolve: (String) -> InetAddress? = { Doh.resolveAddress(it) },
        dial: (InetSocketAddress) -> InetSocketAddress = { it },
        sslFactory: SSLSocketFactory = SSLSocketFactory.getDefault() as SSLSocketFactory,
        timeoutMs: Int = 8000,
        strategies: List<Strategy> = Strategy.entries,
    ): Report {
        progress("Operatör DNS'i soruluyor…")
        var sysErr: String? = null
        val sys = try { systemResolve(host) } catch (e: Exception) { sysErr = describe(e); null }

        progress("Şifreli DNS soruluyor…")
        val ip = try { resolve(host) } catch (e: Exception) { null }
        if (ip == null) return Report(host, sys, sysErr, null, null, emptyList())

        progress("${ip.hostAddress}:443 adresine bağlanılıyor…")
        val tcp = timed {
            Socket().use { s ->
                s.connect(dial(InetSocketAddress(ip, 443)), timeoutMs)
                "bağlandı"
            }
        }

        val tls = ArrayList<Pair<Strategy, Result>>()
        if (tcp.ok) {
            for (st in strategies) {
                progress("TLS deneniyor: ${label(st)}…")
                tls += st to tlsThroughSocks(host, st, resolve, dial, sslFactory, timeoutMs)
            }
        }
        return Report(host, sys, sysErr, ip.hostAddress, tcp, tls)
    }

    private fun tlsThroughSocks(
        host: String, st: Strategy,
        resolve: (String) -> InetAddress?, dial: (InetSocketAddress) -> InetSocketAddress,
        factory: SSLSocketFactory, timeoutMs: Int,
    ): Result {
        val socks = SocksServer(resolve = resolve, dial = dial, strategy = { st })
        val port = socks.start(0, 1)
        val t0 = System.nanoTime()
        var ssl: SSLSocket? = null
        try {
            val raw = Socket(Proxy(Proxy.Type.SOCKS, InetSocketAddress("127.0.0.1", port)))
            raw.soTimeout = timeoutMs
            raw.connect(InetSocketAddress.createUnresolved(host, 443), timeoutMs)
            val s = factory.createSocket(raw, host, 443, true) as SSLSocket
            ssl = s
            s.soTimeout = timeoutMs
            s.startHandshake()
            s.outputStream.write(
                "HEAD / HTTP/1.1\r\nHost: $host\r\nUser-Agent: Mozilla/5.0\r\nConnection: close\r\n\r\n".toByteArray()
            )
            s.outputStream.flush()
            val line = s.inputStream.bufferedReader(Charsets.ISO_8859_1).readLine() ?: throw EOFException("yanıt yok")
            // Süre yanıt gelince ölçülür; bağlantının kapanması dahil değil
            val ms = (System.nanoTime() - t0) / 1_000_000
            return Result(true, "HTTP " + (line.split(' ').getOrNull(1) ?: line.take(20)), ms)
        } catch (e: Exception) {
            return Result(false, describe(e), (System.nanoTime() - t0) / 1_000_000)
        } finally {
            try { ssl?.soTimeout = 300; ssl?.close() } catch (_: Exception) {}
            socks.stop()
        }
    }

    private inline fun timed(block: () -> String): Result {
        val t0 = System.nanoTime()
        return try {
            val text = block()
            Result(true, text, (System.nanoTime() - t0) / 1_000_000)
        } catch (e: Exception) {
            Result(false, describe(e), (System.nanoTime() - t0) / 1_000_000)
        }
    }

    fun describe(e: Throwable): String {
        val m = (e.message ?: "").lowercase()
        return when {
            e is SocketTimeoutException -> "zaman aşımı (paketler düşürülüyor)"
            e is SSLHandshakeException && (e.cause is CertificateException || "cert" in m || "trust" in m) ->
                "sertifika uymuyor (araya giriliyor olabilir)"
            "reset" in m -> "bağlantı sıfırlandı (DPI)"
            e is ConnectException || "refused" in m -> "bağlantı reddedildi"
            "unreachable" in m -> "ağ erişilemiyor"
            e is EOFException || "closed" in m || "eof" in m -> "bağlantı kesildi"
            e is java.net.UnknownHostException -> "alan adı bulunamadı"
            e is SSLException -> "TLS hatası: ${e.message?.take(60)}"
            e is SocketException -> "soket hatası: ${e.message?.take(60)}"
            else -> "${e.javaClass.simpleName}: ${e.message?.take(60)}"
        }
    }

    fun label(s: Strategy) = when (s) {
        Strategy.NONE -> "Parçalamadan"
        Strategy.TLS_RECORD -> "TLS kaydı bölme"
        Strategy.TCP_SEGMENT -> "TCP segmenti bölme"
        Strategy.MIXED -> "Karma (en agresif)"
    }

    /** Raporu okunur, paylaşılabilir metne çevirir. */
    fun format(r: Report): String = buildString {
        appendLine("Site: ${r.host}")
        appendLine("Operatör DNS'i: " + (r.systemDns?.joinToString(", ") ?: "hata (${r.systemDnsError})"))
        appendLine("Şifreli DNS:    " + (r.doh ?: "yanıt yok"))
        if (r.tcp != null) appendLine("TCP 443:        " + (if (r.tcp.ok) "✓ ${r.tcp.millis} ms" else "✗ ${r.tcp.text}"))
        for ((s, res) in r.tls) {
            appendLine("${label(s).padEnd(20)} " + (if (res.ok) "✓ ${res.text} · ${res.millis} ms" else "✗ ${res.text}"))
        }
        appendLine()
        append("Sonuç: ")
        append(
            when {
                r.doh == null -> "Şifreli DNS'e ulaşılamadı. İnternet bağlantınızı kontrol edin."
                r.tcp?.ok == false -> "Sitenin IP adresine hiç bağlanılamıyor. Bu bir IP engeli; telefon içinden aşılamaz, uzak bir sunucu (VPN) gerekir."
                Strategy.NONE in r.working -> "Bu sitede DPI engeli yok" + (if (r.dnsDiffers) "; operatör DNS'i farklı adres veriyor, şifreli DNS yetiyor." else ".")
                r.recommended != null -> "Çalışan yöntem: ${label(r.recommended!!)}. Aşağıdan seçin."
                else -> "IP'ye bağlanılıyor ama hiçbir parçalama yöntemi DPI'ı geçemedi. Bu sonucu paylaşın."
            }
        )
    }
}
