package de.maxthebai.crowclock

import android.content.Context
import android.content.SharedPreferences

/** Einstellungen und der letzte Verbindungsstatus (für die Anzeige in der App). */
object Prefs {
    private fun sp(ctx: Context): SharedPreferences =
        ctx.applicationContext.getSharedPreferences("crowclock", Context.MODE_PRIVATE)

    fun serverUrl(ctx: Context): String = sp(ctx).getString("url", "")!!.trim().trimEnd('/')
    fun token(ctx: Context): String = sp(ctx).getString("token", "")!!.trim()

    fun save(ctx: Context, url: String, token: String) {
        sp(ctx).edit().putString("url", url.trim().trimEnd('/')).putString("token", token.trim()).apply()
    }

    fun setOk(ctx: Context, what: String) {
        sp(ctx).edit().putLong("ok_at", System.currentTimeMillis()).putString("ok_what", what)
            .remove("error").apply()
    }

    fun setError(ctx: Context, error: String) {
        sp(ctx).edit().putString("error", error).putLong("error_at", System.currentTimeMillis()).apply()
    }

    fun lastOkAt(ctx: Context) = sp(ctx).getLong("ok_at", 0)
    fun lastOkWhat(ctx: Context) = sp(ctx).getString("ok_what", "") ?: ""
    fun lastError(ctx: Context) = sp(ctx).getString("error", null)
}
