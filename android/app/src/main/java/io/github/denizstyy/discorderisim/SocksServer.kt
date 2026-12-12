package io.github.denizstyy.discorderisim

import java.io.DataInputStream
import java.io.InputStream
import java.io.OutputStream
import java.net.DatagramPacket
import java.net.DatagramSocket
import java.net.Inet6Address
import java.net.InetAddress
import java.net.InetSocketAddress
import java.net.ServerSocket
import java.net.Socket
import java.net.SocketAddress
import java.net.SocketTimeoutException
import java.util.concurrent.ConcurrentHashMap
import java.util.concurrent.ExecutorService
import java.util.concurrent.Executors
import java.util.concurrent.atomic.AtomicReference

/**
 * Telefonun tüm trafiğinin geçtiği yerel SOCKS5 sunucusu (127.0.0.1).
 *
 * VPN arayüzünü hev-socks5-tunnel okur ve her TCP bağlantısını / UDP akışını
 * buraya SOCKS5 olarak getirir. Burada:
 *  - TCP: hedefe VPN dışından bağlanılır; ilk paket TLS ClientHello ise SNI alan
 *    adının ortasından parçalanarak gönderilir (DPI alan adını göremez).
 *  - UDP 53 (DNS): sorgu olduğu gibi şifreli DNS'e (DoH) iletilir, operatör DNS'i
 *    hiç kullanılmaz.
 *  - UDP 443 (QUIC) atılır: uygulamalar TCP'ye düşer, orada SNI parçalanabilir.
 *  - Diğer UDP (sesli sohbet, oyunlar): hedefe VPN dışından iletilir.
 *
 * [protect]: giden soketleri VPN'in dışında tutar (VpnService.protect).
 * [dial] / [udpTarget] / [dns]: testlerde gerçek ağ yerine sahte uçlar vermek için.
 */
class SocksServer(
    private val protectTcp: (Socket) -> Unit = {},
    private val protectUdp: (DatagramSocket) -> Unit = {},
    private val resolve: (String) -> InetAddress? = { Doh.resolveAddress(it) },
    private val dns: (ByteArray) -> ByteArray? = { Doh.forward(it) },
    private val dial: (InetSocketAddress) -> InetSocketAddress = { it },
    private val udpTarget: (InetSocketAddress) -> InetSocketAddress = { it },
    private val strategy: () -> Strategy = { Strategy.DEFAULT },
    /** UDP 443'ü (QUIC) düşür: uygulamalar parçalayabildiğimiz TCP'ye geçer. */
    private val blockQuic: Boolean = true,
) {
    private var server: ServerSocket? = null
    private var pool: ExecutorService? = null
    private val clients = ConcurrentHashMap.newKeySet<Socket>()

    @Volatile var port = 0
        private set

    fun start(preferredPort: Int = 1080, attempts: Int = 20): Int {
        var last: Exception? = null
        for (p in preferredPort until preferredPort + attempts) {
            try {
                server = ServerSocket(p, 256, InetAddress.getByName("127.0.0.1")).also { port = it.localPort }; break
            } catch (e: Exception) { last = e }
        }
        val ss = server ?: throw IllegalStateException("Port açılamadı", last)
        val exec = Executors.newCachedThreadPool { r -> Thread(r, "socks").apply { isDaemon = true } }
        pool = exec
        exec.execute {
            while (!ss.isClosed) {
                val c = try { ss.accept() } catch (e: Exception) { break }
                clients += c
                exec.execute { try { handle(c) } finally { clients -= c; closeQuietly(c) } }
            }
        }
        return port
    }

    fun stop() {
        closeQuietly(server)
        for (c in clients) closeQuietly(c)
        clients.clear()
        pool?.shutdownNow()
        server = null; pool = null
    }

    // ------------------------------------------------------------- SOCKS5 --

    private fun handle(c: Socket) {
        c.tcpNoDelay = true
        c.soTimeout = 20_000
        val input = DataInputStream(c.getInputStream())
        val out = c.getOutputStream()

        // Selamlaşma: yalnızca "kimlik doğrulama yok"
        if (input.readUnsignedByte() != 5) return
        val nMethods = input.readUnsignedByte()
        input.readFully(ByteArray(nMethods))
        out.write(byteArrayOf(5, 0)); out.flush()

        // İstek
        if (input.readUnsignedByte() != 5) return
        val cmd = input.readUnsignedByte()
        input.readUnsignedByte() // RSV
        val (host, addr) = readAddress(input) ?: return reply(out, 8)
        val port = input.readUnsignedShort()

        when (cmd) {
            1 -> connect(c, input, out, host, addr, port)
            3 -> udpAssociate(c, input, out)
            else -> reply(out, 7)
        }
    }

    /** ATYP + adres: (alan adı ya da null, IP ya da null) */
    private fun readAddress(input: DataInputStream): Pair<String?, InetAddress?>? =
        when (input.readUnsignedByte()) {
            1 -> null to InetAddress.getByAddress(ByteArray(4).also { input.readFully(it) })
            4 -> null to InetAddress.getByAddress(ByteArray(16).also { input.readFully(it) })
            3 -> String(ByteArray(input.readUnsignedByte()).also { input.readFully(it) }, Charsets.US_ASCII) to null
            else -> null
        }

    private fun reply(out: OutputStream, code: Int, bind: InetSocketAddress? = null) {
        val a = bind?.address
        val b = if (a != null && a.address.size == 4) a.address else byteArrayOf(0, 0, 0, 0)
        val p = bind?.port ?: 0
        out.write(byteArrayOf(5, code.toByte(), 0, 1) + b + byteArrayOf((p shr 8).toByte(), p.toByte()))
        out.flush()
    }

    private fun connect(c: Socket, cIn: InputStream, cOut: OutputStream, host: String?, ip: InetAddress?, port: Int) {
        val target = ip ?: host?.let { resolve(it) } ?: return reply(cOut, 4)
        val up = Socket()
        try {
            protectTcp(up)
            up.tcpNoDelay = true
            try {
                up.connect(dial(InetSocketAddress(target, port)), 10_000)
            } catch (e: Exception) {
                return reply(cOut, 5)
            }
            reply(cOut, 0)
            val uOut = up.getOutputStream()

            // İlk veri: TLS ClientHello ise parçala. Uygulama önce sunucunun
            // konuşmasını bekliyorsa (ör. SMTP) kısa süre sonra beklemeyi bırak.
            val buf = ByteArray(16384)
            var n = if (port in SERVER_FIRST_PORTS) 0 else {
                c.soTimeout = 1_500
                try { cIn.read(buf) } catch (e: SocketTimeoutException) { 0 }
            }
            if (n < 0) return
            // ClientHello birden çok parçada geldiyse kaydın tamamını bekle; yarım kayıt
            // bölünemez ve alan adı DPI'a açık gider (yeni tarayıcılarda ~2 KB)
            if (n >= 5 && buf[0] == 0x16.toByte()) {
                val need = 5 + (((buf[3].toInt() and 0xff) shl 8) or (buf[4].toInt() and 0xff))
                c.soTimeout = 2_000
                while (n < need && need <= buf.size) {
                    val m = try { cIn.read(buf, n, need - n) } catch (e: SocketTimeoutException) { -1 }
                    if (m <= 0) break
                    n += m
                }
            }
            if (n > 0) {
                val pieces = TlsFragment.plan(buf, n, Sni.parse(buf, n) ?: host, strategy())
                for (piece in pieces) {
                    uOut.write(piece); uOut.flush()
                    if (pieces.size > 1) Thread.sleep(3)
                }
            }
            c.soTimeout = 0
            up.soTimeout = 0
            val back = pool?.submit { pipe(up.getInputStream(), cOut, c) }
            pipe(cIn, uOut, up)
            try { back?.get() } catch (_: Exception) {}
        } finally {
            closeQuietly(up)
        }
    }

    private fun pipe(input: InputStream, output: OutputStream, peer: Socket) {
        val buf = ByteArray(32768)
        try {
            while (true) {
                val n = input.read(buf)
                if (n < 0) break
                output.write(buf, 0, n); output.flush()
            }
        } catch (_: Exception) {
        } finally {
            try { peer.shutdownOutput() } catch (_: Exception) {}
        }
    }

    // --------------------------------------------------------- UDP relay --

    private fun udpAssociate(c: Socket, cIn: InputStream, cOut: OutputStream) {
        val relay = DatagramSocket(InetSocketAddress(InetAddress.getByName("127.0.0.1"), 0))
        val upstreams = ConcurrentHashMap<SocketAddress, DatagramSocket>()
        val client = AtomicReference<SocketAddress?>(null)
        try {
            reply(cOut, 0, InetSocketAddress(relay.localAddress, relay.localPort))
            // İstemciden gelen datagramlar
            pool?.execute {
                val buf = ByteArray(65535)
                val dp = DatagramPacket(buf, buf.size)
                while (!relay.isClosed) {
                    try {
                        dp.setLength(buf.size)
                        relay.receive(dp)
                        client.set(dp.socketAddress)
                        val h = UdpHeader.parse(buf, dp.length) ?: continue
                        val payload = buf.copyOfRange(h.headerLen, dp.length)
                        val dst = h.address(resolve) ?: continue
                        if (h.port == 53) {
                            val from = dp.socketAddress
                            val hdr = buf.copyOf(h.headerLen)
                            pool?.execute {
                                val answer = try { dns(payload) } catch (e: Exception) { null } ?: return@execute
                                val outPkt = hdr + answer
                                try { relay.send(DatagramPacket(outPkt, outPkt.size, from)) } catch (_: Exception) {}
                            }
                            continue
                        }
                        if (blockQuic && h.port == 443) continue // QUIC: SNI'yi parçalayamayız, TCP'ye düşsün
                        val key = InetSocketAddress(dst, h.port)
                        val s = upstreams[key] ?: openUpstream(key, relay, upstreams) { client.get() } ?: continue
                        s.send(DatagramPacket(payload, payload.size))
                    } catch (e: Exception) {
                        if (relay.isClosed) break
                    }
                }
            }
            // İlişki, kontrol TCP bağlantısı açık kaldıkça yaşar
            c.soTimeout = 0
            while (cIn.read() >= 0) { /* veri beklenmez */ }
        } catch (_: Exception) {
        } finally {
            closeQuietly(relay)
            for (s in upstreams.values) closeQuietly(s)
        }
    }

    private fun openUpstream(
        key: InetSocketAddress,
        relay: DatagramSocket,
        map: ConcurrentHashMap<SocketAddress, DatagramSocket>,
        client: () -> SocketAddress?,
    ): DatagramSocket? {
        val s = try {
            DatagramSocket().also { protectUdp(it); it.connect(udpTarget(key)) }
        } catch (e: Exception) { return null }
        map[key] = s
        val header = UdpHeader.build(key)
        pool?.execute {
            val buf = ByteArray(65535)
            val dp = DatagramPacket(buf, buf.size)
            while (!s.isClosed && !relay.isClosed) {
                try {
                    dp.setLength(buf.size)
                    s.receive(dp)
                    val to = client() ?: continue
                    val pkt = header + buf.copyOf(dp.length)
                    relay.send(DatagramPacket(pkt, pkt.size, to))
                } catch (e: Exception) { break }
            }
            map.remove(key, s)
            closeQuietly(s)
        }
        return s
    }

    private fun closeQuietly(x: java.io.Closeable?) { try { x?.close() } catch (_: Exception) {} }

    companion object {
        /** Önce sunucunun konuştuğu protokoller (FTP, SSH, SMTP, POP3, IMAP): ilk veriyi bekleme. */
        private val SERVER_FIRST_PORTS = setOf(21, 22, 25, 110, 143, 587)
    }
}

/** SOCKS5 UDP datagram başlığı: RSV(2) FRAG(1) ATYP adres port */
internal class UdpHeader(val headerLen: Int, val host: String?, val ip: InetAddress?, val port: Int) {

    fun address(resolve: (String) -> InetAddress?): InetAddress? = ip ?: host?.let(resolve)

    companion object {
        fun parse(b: ByteArray, n: Int): UdpHeader? {
            if (n < 10 || b[2].toInt() != 0) return null // parçalı (FRAG) datagram desteklenmez
            var p = 4
            var host: String? = null
            var ip: InetAddress? = null
            when (b[3].toInt()) {
                1 -> { ip = InetAddress.getByAddress(b.copyOfRange(p, p + 4)); p += 4 }
                4 -> { if (n < 22) return null; ip = InetAddress.getByAddress(b.copyOfRange(p, p + 16)); p += 16 }
                3 -> { val l = b[p].toInt() and 0xff; if (n < 7 + l) return null; host = String(b, p + 1, l, Charsets.US_ASCII); p += 1 + l }
                else -> return null
            }
            if (p + 2 > n) return null
            val port = ((b[p].toInt() and 0xff) shl 8) or (b[p + 1].toInt() and 0xff)
            return UdpHeader(p + 2, host, ip, port)
        }

        fun build(a: InetSocketAddress): ByteArray {
            val ip = a.address
            val atyp: Byte = if (ip is Inet6Address) 4 else 1
            return byteArrayOf(0, 0, 0, atyp) + ip.address + byteArrayOf((a.port shr 8).toByte(), a.port.toByte())
        }
    }
}
