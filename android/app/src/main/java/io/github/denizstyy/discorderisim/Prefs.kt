package io.github.denizstyy.discorderisim

import android.content.Context

object Prefs {
    private const val FILE = "ayarlar"
    private const val KEY_ONLY_DISCORD = "sadece_discord"
    private const val KEY_STRATEGY = "yontem"
    private const val KEY_AUTOSTART = "acilista_baslat"
    private const val KEY_AUTO_UPDATE = "otomatik_guncelle"
    private const val KEY_RESTART = "guncelleme_sonrasi_ac"
    private const val KEY_PERM_NOTIFIED = "izin_hatirlatildi"
    private const val KEY_ADBLOCK = "reklam_engelle"

    /** Varsayılan: tüm telefon. true: yalnızca seçili uygulamalar (Discord, Roblox). */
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

    /** Telefon açılınca (ve uygulama güncellenince) VPN kendiliğinden başlasın mı? */
    fun autostart(ctx: Context): Boolean =
        ctx.getSharedPreferences(FILE, Context.MODE_PRIVATE).getBoolean(KEY_AUTOSTART, false)

    fun setAutostart(ctx: Context, value: Boolean) {
        ctx.getSharedPreferences(FILE, Context.MODE_PRIVATE).edit().putBoolean(KEY_AUTOSTART, value).apply()
    }

    /** Yeni sürümler kendiliğinden indirilip kurulsun mu? (varsayılan: evet) */
    fun autoUpdate(ctx: Context): Boolean =
        ctx.getSharedPreferences(FILE, Context.MODE_PRIVATE).getBoolean(KEY_AUTO_UPDATE, true)

    fun setAutoUpdate(ctx: Context, value: Boolean) {
        ctx.getSharedPreferences(FILE, Context.MODE_PRIVATE).edit().putBoolean(KEY_AUTO_UPDATE, value).apply()
    }

    /** Güncelleme sırasında VPN açıktı: yeni sürüm kurulunca yeniden aç. */
    fun restartAfterUpdate(ctx: Context): Boolean =
        ctx.getSharedPreferences(FILE, Context.MODE_PRIVATE).getBoolean(KEY_RESTART, false)

    fun setRestartAfterUpdate(ctx: Context, value: Boolean) {
        // commit: süreç güncelleme sırasında hemen sonlanabilir
        ctx.getSharedPreferences(FILE, Context.MODE_PRIVATE).edit().putBoolean(KEY_RESTART, value).commit()
    }

    /** Reklam ve izleme sunucularını engelle (varsayılan: açık). */
    fun adblock(ctx: Context): Boolean =
        ctx.getSharedPreferences(FILE, Context.MODE_PRIVATE).getBoolean(KEY_ADBLOCK, true)

    fun setAdblock(ctx: Context, value: Boolean) {
        ctx.getSharedPreferences(FILE, Context.MODE_PRIVATE).edit().putBoolean(KEY_ADBLOCK, value).apply()
    }

    fun permNotified(ctx: Context): String? =
        ctx.getSharedPreferences(FILE, Context.MODE_PRIVATE).getString(KEY_PERM_NOTIFIED, null)

    fun setPermNotified(ctx: Context, v: String) {
        ctx.getSharedPreferences(FILE, Context.MODE_PRIVATE).edit().putString(KEY_PERM_NOTIFIED, v).apply()
    }
}
