package de.maxthebai.crowclock

import android.app.Activity
import android.content.ComponentName
import android.content.Intent
import android.graphics.Typeface
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.provider.Settings
import android.service.notification.NotificationListenerService
import android.text.InputType
import android.widget.Button
import android.widget.EditText
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.TextView
import android.widget.Toast
import java.text.DateFormat
import java.util.Date

/** Einstellungen: Server-Adresse, Token, Benachrichtigungszugriff, Status. */
class MainActivity : Activity() {

    private lateinit var urlField: EditText
    private lateinit var tokenField: EditText
    private lateinit var status: TextView
    private val ui = Handler(Looper.getMainLooper())
    private val ticker = object : Runnable {
        override fun run() {
            updateStatus()
            ui.postDelayed(this, 2000)
        }
    }

    private fun dp(v: Int) = (v * resources.displayMetrics.density).toInt()

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        val col = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(dp(20), dp(40), dp(20), dp(24))
        }
        fun text(s: String, size: Float = 15f, bold: Boolean = false) = TextView(this).apply {
            text = s
            textSize = size
            if (bold) setTypeface(typeface, Typeface.BOLD)
            setPadding(0, dp(6), 0, dp(6))
            col.addView(this)
        }
        fun button(s: String, onClick: () -> Unit) = Button(this).apply {
            text = s
            isAllCaps = false
            setOnClickListener { onClick() }
            col.addView(this)
        }

        text("CrowClock", 26f, bold = true)
        text("Zeigt die Musik von diesem Handy auf deinem E-Paper-Display und lässt dich sie dort steuern.")

        text("Server-Adresse", 13f, bold = true)
        urlField = EditText(this).apply {
            hint = "http://192.168.178.50:8080"
            inputType = InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_VARIATION_URI
            setText(Prefs.serverUrl(this@MainActivity))
            col.addView(this)
        }
        text("Token (wie [server] token in config.toml)", 13f, bold = true)
        tokenField = EditText(this).apply {
            inputType = InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_VARIATION_PASSWORD
            setText(Prefs.token(this@MainActivity))
            col.addView(this)
        }
        button("Speichern") {
            Prefs.save(this, urlField.text.toString(), tokenField.text.toString())
            MediaBridgeService.instance?.schedulePush(100)
            Toast.makeText(this, "Gespeichert", Toast.LENGTH_SHORT).show()
        }
        button("Verbindung testen") { testConnection() }
        button("Benachrichtigungszugriff erlauben") {
            startActivity(Intent(Settings.ACTION_NOTIFICATION_LISTENER_SETTINGS))
        }
        button("Akku-Optimierung ausschalten (empfohlen)") {
            startActivity(Intent(Settings.ACTION_IGNORE_BATTERY_OPTIMIZATION_SETTINGS))
        }
        text(
            "Ist der Benachrichtigungszugriff ausgegraut: App-Info von CrowClock öffnen → ⋮ oben rechts → " +
                "„Eingeschränkte Einstellungen zulassen“, dann nochmal versuchen.", 13f
        )
        status = text("", 14f)
        status.setPadding(0, dp(16), 0, 0)

        setContentView(ScrollView(this).apply {
            addView(col)
            fitsSystemWindows = true
        })
    }

    override fun onResume() {
        super.onResume()
        if (listenerEnabled()) {
            // Nach einem Update bindet Android den Dienst manchmal nicht neu
            NotificationListenerService.requestRebind(ComponentName(this, MediaBridgeService::class.java))
        }
        ui.post(ticker)
    }

    override fun onPause() {
        ui.removeCallbacks(ticker)
        super.onPause()
    }

    private fun listenerEnabled(): Boolean {
        val flat = Settings.Secure.getString(contentResolver, "enabled_notification_listeners") ?: return false
        return flat.split(":").any { ComponentName.unflattenFromString(it)?.packageName == packageName }
    }

    private fun updateStatus() {
        val fmt = DateFormat.getTimeInstance(DateFormat.MEDIUM)
        val lines = mutableListOf<String>()
        lines += "Benachrichtigungszugriff: " + if (listenerEnabled()) "erlaubt" else "FEHLT"
        lines += "Dienst: " + if (MediaBridgeService.instance != null) "läuft" else "nicht aktiv"
        if (Prefs.serverUrl(this).isEmpty()) lines += "Server: noch nicht eingetragen"
        val ok = Prefs.lastOkAt(this)
        if (ok > 0) lines += "Zuletzt OK: ${fmt.format(Date(ok))} (${Prefs.lastOkWhat(this)})"
        Prefs.lastError(this)?.let { lines += "Letzter Fehler: $it" }
        if (MediaBridgeService.lastTitle.isNotEmpty()) lines += "Läuft: ${MediaBridgeService.lastTitle}"
        status.text = lines.joinToString("\n")
    }

    private fun testConnection() {
        val url = urlField.text.toString().trim().trimEnd('/')
        val token = tokenField.text.toString().trim()
        if (url.isEmpty()) {
            Toast.makeText(this, "Erst die Server-Adresse eintragen", Toast.LENGTH_SHORT).show()
            return
        }
        Thread {
            val msg = try {
                ServerClient(url, token).status()
                "Server erreichbar, Token passt"
            } catch (e: Exception) {
                "Fehler: ${e.message ?: e.javaClass.simpleName}"
            }
            ui.post { Toast.makeText(this, msg, Toast.LENGTH_LONG).show() }
        }.start()
    }
}
