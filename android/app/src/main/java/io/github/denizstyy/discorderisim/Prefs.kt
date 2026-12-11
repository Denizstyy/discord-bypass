package io.github.denizstyy.discorderisim

import android.content.Context

object Prefs {
    private const val FILE = "ayarlar"
    private const val KEY_ONLY_DISCORD = "sadece_discord"
    private const val KEY_STRATEGY = "yontem"

    /** Varsayılan: tüm telefon. */
    fun onlyDiscord(ctx: Context): Boolean =
        ctx.getSharedPreferences(FILE, Context.MODE_PRIVATE).getBoolean(KEY_ONLY_DISCORD, false)

    fun setOnlyDiscord(ctx: Context, value: Boolean) {
        ctx.getSharedPreferences(FILE, Context.MODE_PRIVATE).edit().putBoolean(KEY_ONLY_DISCORD, value).apply()
    }

    /** İlk paketi parçalama yöntemi; çalışan VPN her yeni bağlantıda bunu okur. */
    fun strategy(ctx: Context): Strategy =
        Strategy.of(ctx.getSharedPreferences(FILE, Context.MODE_PRIVATE).getString(KEY_STRATEGY, null))

    fun setStrategy(ctx: Context, s: Strategy) {
        ctx.getSharedPreferences(FILE, Context.MODE_PRIVATE).edit().putString(KEY_STRATEGY, s.key).apply()
    }
}
