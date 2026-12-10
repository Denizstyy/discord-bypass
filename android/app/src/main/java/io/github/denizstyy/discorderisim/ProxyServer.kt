package io.github.denizstyy.discorderisim

import java.io.BufferedInputStream
import java.io.ByteArrayOutputStream
import java.io.InputStream
import java.io.OutputStream
import java.net.InetAddress
import java.net.InetSocketAddress
import java.net.ServerSocket
import java.net.Socket
import java.net.URI
import java.util.concurrent.ExecutorService
import java.util.concurrent.Executors

/**
 * 127.0.0.1 üzerinde dinleyen HTTP proxy. Masaüstü discord_bypass.py ile aynı işi yapar:
 *  - HTTPS (CONNECT): hedefi DoH ile çözer, ilk TLS paketini parçalayarak gönderir.
 *  - Düz HTTP: isteği hedefe iletir.
 *
 * [protect]: giden soketi VPN'in dışında tutmak için (VpnService.protect).
 */
class ProxyServer(
    private val protect: (Socket) -> Unit = {},
    private val resolve: (String) -> String? = Doh::resolve,
) {
    private var server: ServerSocket? = null
    private var pool: ExecutorService? = null

    @Volatile var port: Int = 0
        private set

    /** İlk boş portta dinlemeye başlar ve portu döndürür. */
    fun start(preferredPort: Int = 8881, attempts: Int = 10): Int {
        var lastError: Exception? = null
        for (p in preferredPort until preferredPort + attempts) {
            try {
                val ss = ServerSocket(p, 128, InetAddress.getByName("127.0.0.1"))
                server = ss
                port = p
                break
            } catch (e: Exception) {
                lastError = e
            }
        }
        val ss = server ?: throw IllegalStateException("Port açılamadı", lastError)
        val exec = Executors.newCachedThreadPool { r -> Thread(r, "proxy").apply { isDaemon = true } }
        pool = exec
        exec.execute {
            while (!ss.isClosed) {
                val client = try { ss.accept() } catch (e: Exception) { break }
                exec.execute { handle(client) }
            }
        }
        return port
    }

    fun stop() {
        try { server?.close() } catch (_: Exception) {}
        pool?.shutdownNow()
        server = null
        pool = null
    }

    private fun handle(client: Socket) {
        var upstream: Socket? = null
        try {
            client.soTimeout = 15_000
            client.tcpNoDelay = true
            val cIn = BufferedInputStream(client.getInputStream())
            val cOut = client.getOutputStream()

            val header = readHeader(cIn) ?: return
            val text = String(header, Charsets.ISO_8859_1)
            val firstLine = text.substringBefore("\r\n")
            val parts = firstLine.split(' ')
            if (parts.size < 3) return
            val method = parts[0].uppercase()
            val target = parts[1]

            val host: String
            val port: Int
            var outHeader = header
            if (method == "CONNECT") {
                val colon = target.lastIndexOf(':')
                host = (if (colon > 0) target.substring(0, colon) else target).trim('[', ']')
                port = if (colon > 0) target.substring(colon + 1).toIntOrNull() ?: 443 else 443
            } else {
                // Düz HTTP isteği: "GET http://host/yol HTTP/1.1" -> "GET /yol HTTP/1.1"
                val uri = try { URI(target) } catch (e: Exception) { return }
                host = uri.host ?: return
                port = if (uri.port > 0) uri.port else 80
                val path = (uri.rawPath?.ifEmpty { "/" } ?: "/") + (uri.rawQuery?.let { "?$it" } ?: "")
                val newFirst = "${parts[0]} $path ${parts[2]}"
                outHeader = (newFirst + text.substring(firstLine.length)).toByteArray(Charsets.ISO_8859_1)
            }

            val ip = resolve(host)
            if (ip == null) {
                cOut.write("HTTP/1.1 502 Bad Gateway\r\n\r\n".toByteArray()); cOut.flush(); return
            }

            val up = Socket()
            upstream = up
            protect(up)
            up.tcpNoDelay = true
            try {
                up.connect(InetSocketAddress(ip, port), 10_000)
            } catch (e: Exception) {
                cOut.write("HTTP/1.1 504 Gateway Timeout\r\n\r\n".toByteArray()); cOut.flush(); return
            }
            val uOut = up.getOutputStream()

            if (method == "CONNECT") {
                cOut.write("HTTP/1.1 200 Connection Established\r\n\r\n".toByteArray())
                cOut.flush()
                val buf = ByteArray(65536)
                val n = try { cIn.read(buf) } catch (e: Exception) { -1 }
                if (n > 0) {
                    // Her parçayı ayrı TCP segmenti olarak gönder
                    for (piece in TlsFragment.split(buf, n, host)) {
                        uOut.write(piece)
                        uOut.flush()
                        Thread.sleep(5)
                    }
                }
            } else {
                uOut.write(outHeader)
                uOut.flush()
            }

            client.soTimeout = 0
            up.soTimeout = 0
            val back = pool?.submit { pipe(up.getInputStream(), cOut, client) }
            pipe(cIn, uOut, up)
            back?.get()
        } catch (_: Exception) {
        } finally {
            try { client.close() } catch (_: Exception) {}
            try { upstream?.close() } catch (_: Exception) {}
        }
    }

    /** Başlığı "\r\n\r\n" görülene kadar okur (en fazla 64 KB). */
    private fun readHeader(input: InputStream): ByteArray? {
        val out = ByteArrayOutputStream()
        var state = 0
        while (out.size() < 65536) {
            val b = input.read()
            if (b < 0) return null
            out.write(b)
            state = when {
                b == '\r'.code && (state == 0 || state == 2) -> state + 1
                b == '\n'.code && (state == 1 || state == 3) -> state + 1
                b == '\r'.code -> 1
                else -> 0
            }
            if (state == 4) return out.toByteArray()
        }
        return null
    }

    /** Bir yöndeki veriyi akıtır; bitince karşı soketin yazma yönünü kapatır. */
    private fun pipe(input: InputStream, output: OutputStream, peer: Socket) {
        val buf = ByteArray(65536)
        try {
            while (true) {
                val n = input.read(buf)
                if (n < 0) break
                output.write(buf, 0, n)
                output.flush()
            }
        } catch (_: Exception) {
        } finally {
            try { peer.shutdownOutput() } catch (_: Exception) {}
        }
    }
}
