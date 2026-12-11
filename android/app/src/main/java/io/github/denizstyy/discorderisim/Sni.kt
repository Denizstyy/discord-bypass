package io.github.denizstyy.discorderisim

/**
 * TLS ClientHello'dan SNI (server_name) alan adını okur.
 *
 * Tüm telefon modunda bağlantılar hedefe IP ile gelir; parçalamanın alan adının
 * tam ortasından yapılabilmesi için adı paketin kendisinden çıkarırız.
 */
object Sni {

    fun parse(b: ByteArray, n: Int = b.size): String? {
        try {
            fun u8(i: Int) = b[i].toInt() and 0xff
            fun u16(i: Int) = (u8(i) shl 8) or u8(i + 1)

            if (n < 43 || u8(0) != 0x16 || u8(5) != 0x01) return null // handshake / ClientHello
            val end = minOf(n, 5 + u16(3))
            var p = 5 + 4 + 2 + 32 // kayıt + handshake başlığı + sürüm + random
            if (p >= end) return null
            p += 1 + u8(p) // session id
            if (p + 2 > end) return null
            p += 2 + u16(p) // cipher suites
            if (p + 1 > end) return null
            p += 1 + u8(p) // compression
            if (p + 2 > end) return null
            val extEnd = minOf(end, p + 2 + u16(p))
            p += 2
            while (p + 4 <= extEnd) {
                val type = u16(p)
                val len = u16(p + 2)
                p += 4
                if (type == 0 && p + 5 <= extEnd) { // server_name
                    // liste uzunluğu (2) + tür (1) + ad uzunluğu (2) + ad
                    if (u8(p + 2) != 0) return null
                    val nameLen = u16(p + 3)
                    if (p + 5 + nameLen > extEnd) return null
                    return String(b, p + 5, nameLen, Charsets.US_ASCII)
                }
                p += len
            }
        } catch (_: IndexOutOfBoundsException) {
        }
        return null
    }
}
