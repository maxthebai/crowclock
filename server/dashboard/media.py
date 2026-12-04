"""Musik vom Handy: Zustand, Cover und Befehls-Warteschlange.

Die Android-App (CrowClock Companion) schickt per POST /api/phone/state, was gerade läuft,
und holt per Long-Poll GET /api/phone/commands die Befehle ab, die das Display per
POST /api/control einreiht (Play/Pause, Weiter, Zurück, Lautstärke).
"""
from __future__ import annotations

import base64
import collections
import io
import threading
import time
from dataclasses import dataclass

from PIL import Image, ImageOps

ACTIONS = {"play_pause", "play", "pause", "next", "previous", "volume"}


@dataclass
class Media:
    app: str = ""
    title: str = ""
    artist: str = ""
    album: str = ""
    playing: bool = False
    position_ms: int = 0
    duration_ms: int = 0
    speed: float = 1.0
    volume: int | None = None      # 0–100
    art_id: str = ""
    updated: float = 0.0           # time.time() des letzten Updates

    def position_at(self, t: float) -> int:
        pos = self.position_ms
        if self.playing:
            pos += int(max(0.0, t - self.updated) * 1000 * (self.speed or 1.0))
        if self.duration_ms:
            pos = min(pos, self.duration_ms)
        return max(0, pos)


def _dither(img: Image.Image, size: int) -> Image.Image:
    g = ImageOps.autocontrast(img.convert("L"), cutoff=2)
    g = ImageOps.fit(g, (size, size), Image.LANCZOS)
    return g.convert("1").convert("L")  # Floyd-Steinberg, als 0/255-Graustufenbild zum Einfügen


class MediaHub:
    def __init__(self, cfg: dict):
        self.cfg = cfg
        self.lock = threading.Condition()
        self.media: Media | None = None
        self.art: dict[str, dict[int, Image.Image]] = {}   # art_id -> {größe: bild}
        self.queue: collections.deque[dict] = collections.deque(maxlen=20)
        self.phone_seen = 0.0
        self.version = 0  # steigt bei jeder Änderung -> Bild-Cache ungültig

    # ---------------------------------------------------------- vom Handy
    def update_state(self, d: dict) -> dict:
        state = str(d.get("state", "stopped"))
        art_id = str(d.get("art_id") or "")[:64]
        need_art = False
        with self.lock:
            self.phone_seen = time.time()
            if state == "stopped" or not d.get("title"):
                self.media = None
            else:
                self.media = Media(
                    app=str(d.get("app", ""))[:40], title=str(d.get("title", ""))[:200],
                    artist=str(d.get("artist", ""))[:200], album=str(d.get("album", ""))[:200],
                    playing=state == "playing",
                    position_ms=int(d.get("position_ms") or 0), duration_ms=int(d.get("duration_ms") or 0),
                    speed=float(d.get("speed") or 1.0),
                    volume=int(d["volume"]) if d.get("volume") is not None else None,
                    art_id=art_id, updated=time.time(),
                )
            if art_id and d.get("art"):
                try:
                    raw = base64.b64decode(d["art"], validate=False)
                    img = Image.open(io.BytesIO(raw))
                    img.load()
                    self.art = {art_id: {96: _dither(img, 96), 76: _dither(img, 76)}}  # nur das aktuelle Cover behalten
                except Exception:  # noqa: BLE001 – kaputtes Bild: einfach ohne Cover
                    pass
            need_art = bool(art_id) and art_id not in self.art
            self.version += 1
            self.lock.notify_all()
        return {"ok": True, "need_art": need_art}

    def wait_commands(self, timeout: float) -> list[dict]:
        end = time.time() + timeout
        with self.lock:
            self.phone_seen = time.time()
            while not self.queue:
                left = end - time.time()
                if left <= 0:
                    break
                self.lock.wait(left)
            out = list(self.queue)
            self.queue.clear()
            self.phone_seen = time.time()
            return out

    # ---------------------------------------------------------- vom Display
    def control(self, action: str, delta: int = 0) -> dict:
        if action not in ACTIONS:
            return {"ok": False, "error": f"unbekannte Aktion {action}"}
        with self.lock:
            # Lautstärke-Schritte zusammenfassen, solange das Handy sie noch nicht abgeholt hat
            if action == "volume" and self.queue and self.queue[-1]["action"] == "volume":
                self.queue[-1]["delta"] = max(-15, min(15, self.queue[-1]["delta"] + delta))
            else:
                self.queue.append({"action": action, "delta": max(-15, min(15, int(delta)))})
            # sofort anzeigen, was passieren wird (das Handy bestätigt kurz danach)
            m = self.media
            if m and action in ("play_pause", "play", "pause"):
                now = time.time()
                m.position_ms = m.position_at(now)
                m.updated = now
                m.playing = {"play": True, "pause": False}.get(action, not m.playing)
            if m and action == "volume" and m.volume is not None:
                m.volume = max(0, min(100, m.volume + 7 * delta))
            self.version += 1
            self.lock.notify_all()
            return {"ok": True, "phone_online": self.phone_online()}

    # ---------------------------------------------------------- Abfragen
    def phone_online(self) -> bool:
        return time.time() - self.phone_seen < 90

    def active(self) -> Media | None:
        """Was das Musik-Widget zeigen soll, oder None (dann z. B. Uptime)."""
        mc = self.cfg.get("media", {})
        stale = float(mc.get("stale_min", 3)) * 60
        keep = float(mc.get("paused_keep_min", 30)) * 60
        with self.lock:
            m = self.media
            if not m:
                return None
            age = time.time() - m.updated
            if m.playing and age > stale and not self.phone_online():
                return None   # Handy weg, Stand veraltet
            if not m.playing and age > keep:
                return None
            return m

    def cover(self, art_id: str, size: int) -> Image.Image | None:
        with self.lock:
            return self.art.get(art_id, {}).get(size)

    def status(self) -> dict:
        m = self.active()
        return {"phone_online": self.phone_online(), "playing": bool(m and m.playing),
                "title": m.title if m else None, "queued": len(self.queue)}
