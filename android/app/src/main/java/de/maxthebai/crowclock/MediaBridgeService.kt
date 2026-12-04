package de.maxthebai.crowclock

import android.content.ComponentName
import android.graphics.Bitmap
import android.media.AudioManager
import android.media.MediaMetadata
import android.media.session.MediaController
import android.media.session.MediaSessionManager
import android.media.session.PlaybackState
import android.os.Handler
import android.os.Looper
import android.os.SystemClock
import android.service.notification.NotificationListenerService
import android.util.Base64
import android.util.Log
import android.view.KeyEvent
import org.json.JSONObject
import java.io.ByteArrayOutputStream
import java.util.concurrent.Executors
import kotlin.math.abs
import kotlin.math.max

/**
 * Läuft, sobald der Benachrichtigungszugriff erlaubt ist. Liest die aktive Medienwiedergabe,
 * schickt sie an den CrowClock-Server und führt Befehle vom Display aus.
 */
class MediaBridgeService : NotificationListenerService() {

    companion object {
        private const val TAG = "CrowClock"
        @Volatile var instance: MediaBridgeService? = null
        @Volatile var lastTitle: String = ""
    }

    private val main = Handler(Looper.getMainLooper())
    private val io = Executors.newSingleThreadExecutor()
    private var sessions: MediaSessionManager? = null
    private var controller: MediaController? = null
    @Volatile private var running = false
    private var pollThread: Thread? = null
    private var sentArtId = ""

    private val component by lazy { ComponentName(this, MediaBridgeService::class.java) }

    private val sessionsListener = MediaSessionManager.OnActiveSessionsChangedListener { list ->
        pick(list ?: emptyList())
    }

    private val callback = object : MediaController.Callback() {
        override fun onPlaybackStateChanged(state: PlaybackState?) {
            // Wechselt ein anderer Player auf "läuft", den nehmen
            refreshSessions()
            schedulePush()
        }
        override fun onMetadataChanged(metadata: MediaMetadata?) = schedulePush()
        override fun onAudioInfoChanged(info: MediaController.PlaybackInfo) = schedulePush()
        override fun onSessionDestroyed() = refreshSessions()
    }

    private val pushRunnable = Runnable { pushNow() }
    private val heartbeat = object : Runnable {
        override fun run() {
            if (isPlaying()) pushNow()
            main.postDelayed(this, 60_000)
        }
    }

    // ------------------------------------------------------------ Lebenszyklus

    override fun onListenerConnected() {
        super.onListenerConnected()
        instance = this
        running = true
        sessions = getSystemService(MediaSessionManager::class.java)
        try {
            sessions?.addOnActiveSessionsChangedListener(sessionsListener, component, main)
        } catch (e: SecurityException) {
            Log.w(TAG, "Kein Zugriff auf Medien-Sessions", e)
        }
        refreshSessions()
        startPolling()
        main.postDelayed(heartbeat, 60_000)
        schedulePush()
    }

    override fun onListenerDisconnected() {
        stop()
        super.onListenerDisconnected()
    }

    override fun onDestroy() {
        stop()
        io.shutdownNow()
        super.onDestroy()
    }

    private fun stop() {
        running = false
        instance = null
        main.removeCallbacksAndMessages(null)
        try { sessions?.removeOnActiveSessionsChangedListener(sessionsListener) } catch (_: Exception) {}
        controller?.unregisterCallback(callback)
        controller = null
        pollThread?.interrupt()
        pollThread = null
    }

    // ------------------------------------------------------------ Sessions

    private fun refreshSessions() {
        try {
            pick(sessions?.getActiveSessions(component) ?: emptyList())
        } catch (e: SecurityException) {
            Log.w(TAG, "getActiveSessions verweigert", e)
        }
    }

    private fun pick(list: List<MediaController>) {
        val best = list.firstOrNull { it.playbackState?.state == PlaybackState.STATE_PLAYING } ?: list.firstOrNull()
        if (best?.sessionToken == controller?.sessionToken) return
        controller?.unregisterCallback(callback)
        controller = best
        best?.registerCallback(callback, main)
        schedulePush()
    }

    private fun isPlaying(): Boolean {
        val s = controller?.playbackState?.state
        return s == PlaybackState.STATE_PLAYING || s == PlaybackState.STATE_BUFFERING
    }

    // ------------------------------------------------------------ Status senden

    fun schedulePush(delayMs: Long = 400) {
        main.removeCallbacks(pushRunnable)
        main.postDelayed(pushRunnable, delayMs)
    }

    private fun appLabel(pkg: String): String = try {
        packageManager.getApplicationLabel(packageManager.getApplicationInfo(pkg, 0)).toString()
    } catch (_: Exception) {
        pkg
    }

    private fun pushNow() {
        val c = controller
        val state = JSONObject()
        var art: Bitmap? = null
        if (c == null || c.metadata == null) {
            state.put("state", "stopped")
        } else {
            val md = c.metadata!!
            val ps = c.playbackState
            val playing = isPlaying()
            val title = md.getString(MediaMetadata.METADATA_KEY_TITLE)
                ?: md.description?.title?.toString() ?: ""
            val artist = md.getString(MediaMetadata.METADATA_KEY_ARTIST)
                ?: md.getString(MediaMetadata.METADATA_KEY_ALBUM_ARTIST)
                ?: md.description?.subtitle?.toString() ?: ""
            val album = md.getString(MediaMetadata.METADATA_KEY_ALBUM) ?: ""
            var pos = ps?.position ?: 0L
            if (playing && ps != null && ps.lastPositionUpdateTime > 0) {
                pos += ((SystemClock.elapsedRealtime() - ps.lastPositionUpdateTime) * ps.playbackSpeed).toLong()
            }
            state.put("state", when {
                playing -> "playing"
                ps?.state == PlaybackState.STATE_PAUSED -> "paused"
                title.isNotEmpty() && ps?.state != PlaybackState.STATE_STOPPED && ps?.state != PlaybackState.STATE_NONE -> "paused"
                else -> "stopped"
            })
            state.put("app", appLabel(c.packageName))
            state.put("title", title)
            state.put("artist", artist)
            state.put("album", album)
            state.put("position_ms", max(0L, pos))
            state.put("duration_ms", max(0L, md.getLong(MediaMetadata.METADATA_KEY_DURATION)))
            state.put("speed", (ps?.playbackSpeed ?: 1f).toDouble())
            c.playbackInfo?.let { if (it.maxVolume > 0) state.put("volume", 100 * it.currentVolume / it.maxVolume) }
            val artId = Integer.toHexString("${c.packageName}|$title|$artist|$album".hashCode())
            state.put("art_id", artId)
            if (artId != sentArtId) {
                art = md.getBitmap(MediaMetadata.METADATA_KEY_ALBUM_ART)
                    ?: md.getBitmap(MediaMetadata.METADATA_KEY_ART)
                    ?: md.getBitmap(MediaMetadata.METADATA_KEY_DISPLAY_ICON)
            }
            lastTitle = if (title.isNotEmpty()) "$title – $artist" else ""
        }
        val artCopy = art
        io.execute { send(state, artCopy) }
    }

    private fun encode(bmp: Bitmap): String? = try {
        val scale = 128f / max(bmp.width, bmp.height)
        val small = if (scale < 1f)
            Bitmap.createScaledBitmap(bmp, (bmp.width * scale).toInt().coerceAtLeast(1), (bmp.height * scale).toInt().coerceAtLeast(1), true)
        else bmp
        val out = ByteArrayOutputStream()
        small.compress(Bitmap.CompressFormat.JPEG, 85, out)
        Base64.encodeToString(out.toByteArray(), Base64.NO_WRAP)
    } catch (e: Exception) {
        null
    }

    private fun send(state: JSONObject, art: Bitmap?) {
        val url = Prefs.serverUrl(this)
        if (url.isEmpty()) return
        try {
            if (art != null) encode(art)?.let { state.put("art", it) }
            val res = ServerClient(url, Prefs.token(this)).postState(state)
            val artId = state.optString("art_id")
            if (state.has("art")) sentArtId = artId
            if (res.optBoolean("need_art")) {
                // Server kennt das Cover nicht (z. B. nach Neustart): beim nächsten Mal mitschicken
                sentArtId = ""
                if (art == null) main.post { schedulePush(100) }
            }
            Prefs.setOk(this, "Status gesendet")
        } catch (e: Exception) {
            Prefs.setError(this, "Senden: ${e.message ?: e.javaClass.simpleName}")
        }
    }

    // ------------------------------------------------------------ Befehle vom Display

    private fun startPolling() {
        if (pollThread?.isAlive == true) return
        pollThread = Thread {
            var backoff = 2000L
            while (running) {
                val url = Prefs.serverUrl(this)
                if (url.isEmpty()) {
                    sleep(5000)
                    continue
                }
                try {
                    val cmds = ServerClient(url, Prefs.token(this)).pollCommands(25)
                    for (i in 0 until cmds.length()) {
                        val cmd = cmds.getJSONObject(i)
                        main.post { execute(cmd.optString("action"), cmd.optInt("delta")) }
                    }
                    Prefs.setOk(this, "Verbunden")
                    backoff = 2000L
                } catch (e: Exception) {
                    if (!running) break
                    Prefs.setError(this, "Verbindung: ${e.message ?: e.javaClass.simpleName}")
                    sleep(backoff)
                    backoff = (backoff * 2).coerceAtMost(30_000L)
                }
            }
        }.apply {
            name = "crowclock-poll"
            isDaemon = true
            start()
        }
    }

    private fun sleep(ms: Long) = try { Thread.sleep(ms) } catch (_: InterruptedException) {}

    private fun execute(action: String, delta: Int) {
        val c = controller
        val tc = c?.transportControls
        Log.i(TAG, "Befehl $action $delta")
        when (action) {
            "play_pause" -> when {
                tc == null -> mediaKey(KeyEvent.KEYCODE_MEDIA_PLAY_PAUSE)
                isPlaying() -> tc.pause()
                else -> tc.play()
            }
            "play" -> tc?.play() ?: mediaKey(KeyEvent.KEYCODE_MEDIA_PLAY)
            "pause" -> tc?.pause() ?: mediaKey(KeyEvent.KEYCODE_MEDIA_PAUSE)
            "next" -> tc?.skipToNext() ?: mediaKey(KeyEvent.KEYCODE_MEDIA_NEXT)
            "previous" -> tc?.skipToPrevious() ?: mediaKey(KeyEvent.KEYCODE_MEDIA_PREVIOUS)
            "volume" -> {
                val dir = if (delta > 0) AudioManager.ADJUST_RAISE else AudioManager.ADJUST_LOWER
                val audio = getSystemService(AudioManager::class.java)
                repeat(abs(delta).coerceIn(1, 15)) {
                    if (c != null) c.adjustVolume(dir, 0)
                    else audio.adjustStreamVolume(AudioManager.STREAM_MUSIC, dir, 0)
                }
            }
        }
        schedulePush(800)
    }

    private fun mediaKey(code: Int) {
        val audio = getSystemService(AudioManager::class.java)
        audio.dispatchMediaKeyEvent(KeyEvent(KeyEvent.ACTION_DOWN, code))
        audio.dispatchMediaKeyEvent(KeyEvent(KeyEvent.ACTION_UP, code))
    }
}
