package de.maxthebai.crowclock

import org.json.JSONArray
import org.json.JSONObject
import java.io.IOException
import java.net.HttpURLConnection
import java.net.URL
import java.net.URLEncoder

/** Minimaler HTTP-Client für den CrowClock-Server (ohne Zusatzbibliotheken). */
class ServerClient(private val base: String, private val token: String) {

    private fun url(path: String, query: String = ""): URL {
        val q = buildList {
            if (token.isNotEmpty()) add("token=" + URLEncoder.encode(token, "UTF-8"))
            if (query.isNotEmpty()) add(query)
        }.joinToString("&")
        return URL(base + path + if (q.isNotEmpty()) "?$q" else "")
    }

    private fun request(u: URL, method: String, body: String?, readTimeoutMs: Int): String {
        val c = u.openConnection() as HttpURLConnection
        try {
            c.requestMethod = method
            c.connectTimeout = 8000
            c.readTimeout = readTimeoutMs
            c.setRequestProperty("User-Agent", "CrowClock-Android")
            if (body != null) {
                c.doOutput = true
                c.setRequestProperty("Content-Type", "application/json; charset=utf-8")
                c.outputStream.use { it.write(body.toByteArray(Charsets.UTF_8)) }
            }
            val code = c.responseCode
            val text = (if (code < 400) c.inputStream else c.errorStream)?.bufferedReader()?.use { it.readText() } ?: ""
            if (code == 403) throw IOException("Token falsch (HTTP 403)")
            if (code >= 400) throw IOException("HTTP $code: ${text.take(80)}")
            return text
        } finally {
            c.disconnect()
        }
    }

    fun postState(state: JSONObject): JSONObject =
        JSONObject(request(url("/api/phone/state"), "POST", state.toString(), 15000))

    /** Long-Poll: wartet bis zu [waitSec] Sekunden auf Befehle vom Display. */
    fun pollCommands(waitSec: Int): JSONArray =
        JSONObject(request(url("/api/phone/commands", "wait=$waitSec"), "GET", null, (waitSec + 15) * 1000))
            .optJSONArray("commands") ?: JSONArray()

    fun status(): JSONObject = JSONObject(request(url("/api/status"), "GET", null, 10000))
}
