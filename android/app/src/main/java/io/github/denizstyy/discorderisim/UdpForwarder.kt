package io.github.denizstyy.discorderisim

import java.io.InputStream
import java.io.OutputStream
import java.net.DatagramPacket
import java.net.DatagramSocket
import java.net.InetAddress
import java.net.SocketTimeoutException
import java.util.concurrent.ConcurrentHashMap
import java.util.concurrent.ExecutorService
import java.util.concurrent.Executors
import java.util.concurrent.atomic.AtomicInteger

/**
 * VPN arayüzüne düşen IPv4/UDP paketlerini (sesli sohbet, DNS) gerçek ağa iletir.
 *
 * Her (kaynak, hedef) çifti için VPN dışında tutulan bir DatagramSocket açılır.
 * Giden paketin yükü bu soketle gönderilir; gelen yanıtlar yeniden IPv4/UDP
 * paketine sarılıp VPN arayüzüne yazılır, böylece uygulama yanıtı doğrudan
 * hedeften gelmiş gibi alır.
 *
 * TCP ve diğer protokoller atılır: TCP zaten HTTP proxy üzerinden gider.
 */
class UdpForwarder(
    private val tunIn: InputStream,
    private val tunOut: OutputStream,
    private val protect: (DatagramSocket) -> Unit = {},
) {
    private class Session(val socket: DatagramSocket, val oneShot: Boolean) {
        @Volatile var lastActive = System.currentTimeMillis()
    }

    private val sessions = ConcurrentHashMap<String, Session>()
    private val pool: ExecutorService =
        Executors.newCachedThreadPool { r -> Thread(r, "udp").apply { isDaemon = true } }
    private val ipId = AtomicInteger(1)
    @Volatile private var running = true

    /** Paket döngüsü; VPN arayüzü kapanana kadar çalışır (bloklar). */
    fun run() {
        val buf = ByteArray(32767)
        while (running) {
            val n = try { tunIn.read(buf) } catch (e: Exception) { break }
            if (n < 0) break
            if (n == 0) continue
            try { handle(buf, n) } catch (_: Exception) {}
        }
        stop()
    }

    fun stop() {
        running = false
        for (s in sessions.values) try { s.socket.close() } catch (_: Exception) {}
        sessions.clear()
        pool.shutdownNow()
    }

    val sessionCount: Int get() = sessions.size

    private fun handle(p: ByteArray, n: Int) {
        val pkt = Packets.parseUdp(p, n) ?: return
        val key = "${pkt.srcPort}>${pkt.dst.joinToString(".") { (it.toInt() and 0xff).toString() }}:${pkt.dstPort}"
        var s = sessions[key]
        if (s == null || s.socket.isClosed) {
            if (sessions.size >= MAX_SESSIONS) return
            s = open(key, pkt) ?: return
        }
        s.lastActive = System.currentTimeMillis()
        try { s.socket.send(DatagramPacket(pkt.payload, pkt.payload.size)) } catch (_: Exception) { close(key, s) }
    }

    private fun open(key: String, pkt: Packets.Udp): Session? {
        val sock = try {
            DatagramSocket().also {
                protect(it)
                it.connect(InetAddress.getByAddress(pkt.dst), pkt.dstPort)
                it.soTimeout = 15_000
            }
        } catch (e: Exception) { return null }
        val s = Session(sock, oneShot = pkt.dstPort == 53)
        sessions[key] = s
        val src = pkt.src
        val srcPort = pkt.srcPort
        val dst = pkt.dst
        val dstPort = pkt.dstPort
        pool.execute {
            val buf = ByteArray(65535)
            val dp = DatagramPacket(buf, buf.size)
            while (running && !sock.isClosed) {
                try {
                    dp.setLength(buf.size)
                    sock.receive(dp)
                    s.lastActive = System.currentTimeMillis()
                    val out = Packets.buildUdp(dst, dstPort, src, srcPort, buf, dp.length, ipId.getAndIncrement())
                    synchronized(tunOut) { tunOut.write(out) }
                    if (s.oneShot) break // DNS: tek yanıt yeter
                } catch (e: SocketTimeoutException) {
                    if (System.currentTimeMillis() - s.lastActive > IDLE_MS) break
                } catch (e: Exception) {
                    break
                }
            }
            close(key, s)
        }
        return s
    }

    private fun close(key: String, s: Session) {
        sessions.remove(key, s)
        try { s.socket.close() } catch (_: Exception) {}
    }

    companion object {
        private const val MAX_SESSIONS = 512
        private const val IDLE_MS = 120_000L
    }
}

/** IPv4/UDP paket ayrıştırma ve oluşturma. */
object Packets {

    class Udp(val src: ByteArray, val srcPort: Int, val dst: ByteArray, val dstPort: Int, val payload: ByteArray)

    private fun u16(b: ByteArray, i: Int) = ((b[i].toInt() and 0xff) shl 8) or (b[i + 1].toInt() and 0xff)

    /** IPv4/UDP değilse, parçalıysa ya da bozuksa null. */
    fun parseUdp(p: ByteArray, n: Int): Udp? {
        if (n < 28 || (p[0].toInt() and 0xf0) != 0x40) return null
        val ihl = (p[0].toInt() and 0x0f) * 4
        if (ihl < 20 || p[9].toInt() != 17) return null
        val total = u16(p, 2)
        if (total > n || total < ihl + 8) return null
        if (u16(p, 6) and 0x3fff != 0) return null // IP parçası (MF ya da offset): atla
        val uLen = u16(p, ihl + 4)
        if (uLen < 8 || ihl + uLen > total) return null
        return Udp(
            src = p.copyOfRange(12, 16), srcPort = u16(p, ihl),
            dst = p.copyOfRange(16, 20), dstPort = u16(p, ihl + 2),
            payload = p.copyOfRange(ihl + 8, ihl + uLen),
        )
    }

    fun buildUdp(
        src: ByteArray, srcPort: Int, dst: ByteArray, dstPort: Int,
        data: ByteArray, len: Int, id: Int,
    ): ByteArray {
        val uLen = 8 + len
        val total = 20 + uLen
        val p = ByteArray(total)
        p[0] = 0x45
        put16(p, 2, total)
        put16(p, 4, id and 0xffff)
        p[6] = 0x40 // DF
        p[8] = 64 // TTL
        p[9] = 17 // UDP
        System.arraycopy(src, 0, p, 12, 4)
        System.arraycopy(dst, 0, p, 16, 4)
        put16(p, 10, checksum(p, 0, 20, 0))

        put16(p, 20, srcPort)
        put16(p, 22, dstPort)
        put16(p, 24, uLen)
        System.arraycopy(data, 0, p, 28, len)
        // Sözde başlık: kaynak + hedef + protokol + UDP uzunluğu
        var pseudo = 0L
        for (i in 12 until 20 step 2) pseudo += u16(p, i)
        pseudo += 17 + uLen
        var c = checksum(p, 20, uLen, pseudo)
        if (c == 0) c = 0xffff
        put16(p, 26, c)
        return p
    }

    internal fun checksum(b: ByteArray, off: Int, len: Int, initial: Long): Int {
        var sum = initial
        var i = off
        while (i + 1 < off + len) { sum += u16(b, i); i += 2 }
        if (i < off + len) sum += (b[i].toInt() and 0xff) shl 8
        while (sum shr 16 != 0L) sum = (sum and 0xffff) + (sum shr 16)
        return (sum.inv() and 0xffff).toInt()
    }

    private fun put16(b: ByteArray, i: Int, v: Int) {
        b[i] = (v shr 8).toByte()
        b[i + 1] = v.toByte()
    }
}
