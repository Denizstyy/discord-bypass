package io.github.denizstyy.discorderisim

import kotlin.random.Random

/** İlk paketin (TLS ClientHello) nasıl gönderileceği. */
enum class Strategy(val key: String) {
    /** Olduğu gibi: karşılaştırma için. */
    NONE("none"),
    /** Birden çok TLS kaydına böl, her kaydı ayrı TCP segmenti olarak gönder (masaüstü sürümdeki yöntem). */
    TLS_RECORD("tls"),
    /** TLS kaydını bozmadan yalnızca TCP segmentlerine böl (GoodbyeDPI / ByeDPI "split"). */
    TCP_SEGMENT("tcp"),
    /** TLS kaydı + alan adını küçük TCP segmentlerine böl: en agresif. */
    MIXED("mixed");

    companion object {
        val DEFAULT = TLS_RECORD
        fun of(key: String?) = entries.firstOrNull { it.key == key } ?: DEFAULT
    }
}

/**
 * TLS ClientHello'yu DPI'ın alan adını (SNI) tek parça halinde göremeyeceği şekilde böler.
 * Dönen her parça ayrı bir write + flush ile (TCP_NODELAY açıkken) ayrı segment olarak gider.
 */
object TlsFragment {

    /** Masaüstü sürümle uyumlu varsayılan: TLS kaydı bölme. */
    fun split(data: ByteArray, length: Int = data.size, host: String?): List<ByteArray> =
        plan(data, length, host, Strategy.TLS_RECORD)

    fun plan(data: ByteArray, length: Int, host: String?, strategy: Strategy): List<ByteArray> {
        val whole = data.copyOf(length)
        if (strategy == Strategy.NONE) return listOf(whole)
        httpSplit(whole)?.let { return it }
        if (length < 6 || data[0] != 0x16.toByte()) return listOf(whole)
        val recLen = ((data[3].toInt() and 0xff) shl 8) or (data[4].toInt() and 0xff)
        if (length < 5 + recLen) return listOf(whole)
        val payload = data.copyOfRange(5, 5 + recLen)
        val rest = data.copyOfRange(5 + recLen, length)
        val idx = if (host.isNullOrEmpty()) -1 else indexOf(payload, host.toByteArray(Charsets.US_ASCII))
        val hostLen = host?.length ?: 0

        val out = when (strategy) {
            Strategy.TLS_RECORD -> records(data, payload, cutsAroundHost(payload, idx, hostLen))
            Strategy.TCP_SEGMENT -> {
                // Kayıt bütün; bayt akışı kayıt başlığından sonra ve alan adının ortasından kesilir
                val abs = cutsAroundHost(payload, idx, hostLen).map { it + 5 }.toMutableSet()
                abs.add(1)
                segments(whole.copyOf(5 + recLen), abs.sorted())
            }
            Strategy.MIXED -> {
                // TLS kaydı bölme + alan adını taşıyan kayıtları 2'şer baytlık TCP segmentlerine ayır
                val recs = records(data, payload, cutsAroundHost(payload, idx, hostLen))
                if (idx <= 0) recs else recs.flatMapIndexed { i, r ->
                    if (i == 0) listOf(r) else segments(r, (1 until minOf(r.size, 5 + hostLen) step 2).toList())
                }
            }
            Strategy.NONE -> listOf(whole)
        }
        return if (rest.isNotEmpty()) out + listOf(rest) else out
    }

    private val HTTP_METHODS = listOf("GET ", "POST ", "HEAD ", "PUT ", "DELETE ", "OPTIONS ", "PATCH ")

    /** Düz HTTP isteği: "Host:" başlığındaki alan adının ortasından iki TCP parçasına böl. */
    internal fun httpSplit(b: ByteArray): List<ByteArray>? {
        val head = String(b, 0, minOf(b.size, 4096), Charsets.ISO_8859_1)
        if (HTTP_METHODS.none { head.startsWith(it) }) return null
        val i = head.indexOf("\r\nhost:", ignoreCase = true)
        if (i < 0) return segments(b, listOf(1))
        var start = i + 7
        while (start < head.length && head[start] == ' ') start++
        val end = head.indexOf("\r\n", start).let { if (it < 0) head.length else it }
        return segments(b, listOf(start + maxOf(1, (end - start) / 2)))
    }

    /** Bölme noktaları: başlangıçtan hemen sonra + SNI alan adının içinde. */
    private fun cutsAroundHost(payload: ByteArray, idx: Int, hostLen: Int): List<Int> {
        val cuts = sortedSetOf(1)
        if (idx > 0) {
            cuts.add(idx + 1)
            cuts.add(idx + maxOf(1, hostLen / 2))
        } else {
            cuts.add(Random.nextInt(2, maxOf(2, payload.size / 2) + 1))
        }
        return cuts.filter { it > 0 && it < payload.size }
    }

    /** payload'ı verilen noktalardan ayrı TLS kayıtlarına böler. */
    private fun records(orig: ByteArray, payload: ByteArray, cuts: List<Int>): List<ByteArray> {
        val pieces = ArrayList<ByteArray>()
        var prev = 0
        for (c in cuts.filter { it in 1 until payload.size } + payload.size) {
            val n = c - prev
            if (n > 0) {
                val rec = ByteArray(5 + n)
                rec[0] = 0x16; rec[1] = orig[1]; rec[2] = orig[2]
                rec[3] = (n shr 8).toByte(); rec[4] = n.toByte()
                System.arraycopy(payload, prev, rec, 5, n)
                pieces.add(rec)
            }
            prev = c
        }
        return pieces
    }

    /** Baytları değiştirmeden verilen noktalardan keser. */
    private fun segments(b: ByteArray, cuts: List<Int>): List<ByteArray> {
        val out = ArrayList<ByteArray>()
        var prev = 0
        for (c in cuts.filter { it in 1 until b.size }.distinct().sorted() + b.size) {
            if (c > prev) out.add(b.copyOfRange(prev, c))
            prev = c
        }
        return out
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
