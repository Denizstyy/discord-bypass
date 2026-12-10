package io.github.denizstyy.discorderisim

import android.content.Context

object Prefs {
    private const val FILE = "ayarlar"
    private const val KEY_CHROME = "chrome"

    fun includeChrome(ctx: Context): Boolean =
        ctx.getSharedPreferences(FILE, Context.MODE_PRIVATE).getBoolean(KEY_CHROME, false)

    fun setIncludeChrome(ctx: Context, value: Boolean) {
        ctx.getSharedPreferences(FILE, Context.MODE_PRIVATE).edit().putBoolean(KEY_CHROME, value).apply()
    }
}
