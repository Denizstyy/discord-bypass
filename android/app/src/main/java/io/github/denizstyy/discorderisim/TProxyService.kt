package io.github.denizstyy.discorderisim

/**
 * hev-socks5-tunnel'in JNI arayüzü. Yerel kütüphane bu sınıfı adıyla bulur
 * (derlemede PKGNAME/CLSNAME olarak verilir); adı ve paketi değiştirilmemeli.
 */
class TProxyService {
    companion object {
        init {
            System.loadLibrary("hev-socks5-tunnel")
        }

        /** Tüneli ayrı bir iş parçacığında başlatır; [fd] VPN arayüzüdür. */
        @JvmStatic external fun TProxyStartService(configPath: String, fd: Int): Boolean

        /** Tüneli durdurur ve iş parçacığının bitmesini bekler. */
        @JvmStatic external fun TProxyStopService(): Boolean

        @JvmStatic external fun TProxyIsRunning(): Boolean

        /** [tx paket, tx bayt, rx paket, rx bayt] */
        @JvmStatic external fun TProxyGetStats(): LongArray?
    }
}
