package io.github.denizstyy.discorderisim

import kotlin.random.Random

/**
 * TLS ClientHello'yu birden çok TLS kaydına böler (masaüstü sürümdeki
 * fragment_client_hello ile aynı mantık).
 *
 * Sunucular parçalı kayıtları sorunsuz birleştirir; basit DPI kutuları ise
 * yalnızca ilk kaydı inceler ve SNI'yi (ör. "discord.com") bulamaz.
 */
object TlsFragment {

    fun split(data: ByteArray, length: Int = data.size, host: String?): List<ByteArray> {
        val whole = data.copyOf(length)
        if (length < 6 || data[0] != 0x16.toByte()) return listOf(whole) // TLS handshake değil
        val recLen = ((data[3].toInt() and 0xff) shl 8) or (data[4].toInt() and 0xff)
        if (length < 5 + recLen) return listOf(whole)

        val v1 = data[1]
        val v2 = data[2]
        val payload = data.copyOfRange(5, 5 + recLen)
        val rest = data.copyOfRange(5 + recLen, length)

        // Bölme noktaları: başlangıçtan hemen sonra + SNI alan adının ortası
        val cuts = sortedSetOf(1)
        val idx = if (host.isNullOrEmpty()) -1 else indexOf(payload, host.toByteArray(Charsets.US_ASCII))
        if (idx > 0) {
            cuts.add(idx + 1)
            cuts.add(idx + maxOf(1, host!!.length / 2))
        } else {
            val hi = maxOf(2, payload.size / 2)
            cuts.add(Random.nextInt(2, hi + 1))
        }
        val valid = cuts.filter { it > 0 && it < payload.size }

        val pieces = ArrayList<ByteArray>()
        var prev = 0
        for (c in valid + payload.size) {
            val chunkLen = c - prev
            if (chunkLen > 0) {
                val rec = ByteArray(5 + chunkLen)
                rec[0] = 0x16
                rec[1] = v1
                rec[2] = v2
                rec[3] = (chunkLen shr 8).toByte()
                rec[4] = chunkLen.toByte()
                System.arraycopy(payload, prev, rec, 5, chunkLen)
                pieces.add(rec)
            }
            prev = c
        }
        if (rest.isNotEmpty()) pieces.add(rest)
        return pieces
    }

    internal fun indexOf(haystack: ByteArray, needle: ByteArray): Int {
        if (needle.isEmpty() || needle.size > haystack.size) return -1
        outer@ for (i in 0..haystack.size - needle.size) {
            for (j in needle.indices) if (haystack[i + j] != needle[j]) continue@outer
            return i
        }
        return -1
    }
}
