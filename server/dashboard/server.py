"""E-Paper-Dashboard: holt Daten im Hintergrund und liefert fertige Bilder an das CrowPanel.

Start:  python -m dashboard.server config.toml
"""
from __future__ import annotations

import collections
import datetime as dt
import hashlib
import hmac
import html
import io
import json
import logging
import os
import sys
import threading
import time
import tomllib
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse
from zoneinfo import ZoneInfo

from PIL import ImageChops

from . import render
from .media import MediaHub
from .oepl import OeplPusher
from .reminders import Reminders
from .model import Data
from .sources import calendar, demo, untis, uptime, weather

log = logging.getLogger("dashboard")


class Dashboard:
    def __init__(self, cfg: dict):
        self.cfg = cfg
        self.tz = ZoneInfo(cfg.get("display", {}).get("timezone", "Europe/Berlin"))
        self.demo = bool(cfg.get("demo", False))
        self.data = Data()
        self.lock = threading.Lock()
        self.last_fetch: dict[str, float] = {}
        self.history: collections.OrderedDict[str, tuple] = collections.OrderedDict()
        self._cache_key = None
        self._cache = None
        self.hub = MediaHub(cfg)
        self.reminders = Reminders(cfg)
        self.media_enabled = cfg.get("media", {}).get("enabled", True)
        if self.demo:
            self.hub.update_state(demo.media_state())
        # OpenEPaperLink-Preisschilder (optional, [oepl] in config.toml)
        self.oepl = OeplPusher(self) if cfg.get("oepl", {}).get("enabled") else None

    def now(self) -> dt.datetime:
        return dt.datetime.now(self.tz).replace(tzinfo=None, second=0, microsecond=0)

    # ------------------------------------------------------------ Daten
    def _source(self, name: str, interval_min: float, fn):
        if time.time() - self.last_fetch.get(name, 0) < interval_min * 60:
            return
        self.last_fetch[name] = time.time()
        try:
            value = fn()
            with self.lock:
                setattr(self.data, {"untis": "school", "uptime": "monitors", "calendar": "events"}.get(name, name), value)
                self.data.errors.pop(name, None)
                self._cache_key = None
            log.info("%s aktualisiert", name)
        except Exception as e:  # noqa: BLE001 – eine kaputte Quelle darf den Rest nicht stoppen
            with self.lock:
                self.data.errors[name] = f"{type(e).__name__}: {e}"[:120]
            log.warning("%s fehlgeschlagen: %s", name, e)
            # nach einem Fehler früher erneut versuchen
            self.last_fetch[name] = time.time() - interval_min * 60 + 120

    def refresh(self):
        c = self.cfg
        today = self.now().date()
        if self.demo:
            self._source("untis", 60, lambda: demo.school(today))
            self._source("weather", 60, demo.weather)
            self._source("uptime", 1, lambda: demo.monitors(self.now()))
            self._source("calendar", 60, lambda: demo.events(today))
            return
        if c.get("untis", {}).get("key"):
            self._source("untis", c["untis"].get("interval_min", 10), lambda: untis.fetch(c["untis"], today))
        if "weather" in c:
            self._source("weather", c["weather"].get("interval_min", 30), lambda: weather.fetch(c["weather"]))
        if c.get("calendar", {}).get("ics"):
            self._source("calendar", c["calendar"].get("interval_min", 5), lambda: calendar.fetch(c["calendar"], self.tz, today))
        if c.get("uptime", {}).get("api_key"):
            self._source("uptime", c["uptime"].get("interval_min", 5), lambda: uptime.fetch(c["uptime"], self.tz))

    def loop(self):
        while True:
            try:
                self.refresh()
            except Exception:  # noqa: BLE001
                traceback.print_exc()
            time.sleep(20)

    # ------------------------------------------------------------ Bilder
    def music(self, now: dt.datetime) -> dict | None:
        if not self.media_enabled:
            return None
        m = self.hub.active()
        if m is None and not self.hub.phone_online() and not self.hub.phone_seen:
            return None  # noch nie ein Handy verbunden -> Uptime zeigen
        real = dt.datetime.now(self.tz).replace(tzinfo=None)
        t = time.time() - max(0.0, (real - now).total_seconds())
        return {"m": m, "pos": m.position_at(t) if m else 0, "online": self.hub.phone_online(),
                "cover": {s: self.hub.cover(m.art_id, s) for s in (96, 76)} if m else {}}

    def frame(self, now: dt.datetime | None = None, mode: str | None = None):
        live = now is None and mode is None
        now = now or self.now()
        notices = self.reminders.current(now, self.data.events, self.data.school) if mode is None or mode == "notice" else []
        key = (now, mode, self.hub.version, self.hub.phone_online(), tuple(n.key for n in notices))
        music = self.music(now)
        with self.lock:
            if key == self._cache_key:
                return self._cache
            img, m, clock = render.render(self.data, now, self.cfg, force_mode=None if mode == "notice" else mode,
                                          music=music, notices=notices)
        h = hashlib.sha1(img.tobytes()).hexdigest()[:12]
        result = (img, m, clock, h, now)
        with self.lock:
            self._cache_key, self._cache = key, result
            if live:
                self.history[h] = (img, m)
                self.history.move_to_end(h)
                while len(self.history) > 40:
                    self.history.popitem(last=False)
        return result

    def control(self, action: str, delta: int = 0) -> dict:
        # Ist eine große Mitteilung zu sehen, drückt der Drehknopf sie weg statt Play/Pause
        if action in ("play_pause", "dismiss"):
            notices = self.reminders.current(self.now(), self.data.events, self.data.school)
            if notices:
                self.reminders.dismiss(notices[0].key)
                with self.lock:
                    self._cache_key = None
                log.info("Mitteilung erledigt: %s", notices[0].title)
                return {"ok": True, "dismissed": notices[0].title}
            if action == "dismiss":
                return {"ok": True, "dismissed": None}
        res = self.hub.control(action, delta)
        log.info("Steuerung: %s %s -> %s", action, delta or "", res)
        return res

    def _next_check(self) -> int:
        to_minute = 61 - dt.datetime.now(self.tz).second
        m = self.hub.active() if self.media_enabled else None
        # bei laufender Musik öfter nachsehen, damit ein neuer Titel schnell erscheint
        return min(to_minute, int(self.cfg.get("media", {}).get("check_s", 15))) if m and m.playing else to_minute

    def meta(self, since: str | None) -> dict:
        img, mode, clock, h, now = self.frame()
        prev = self.history.get(since) if since else None
        full = prev is None or prev[1] != mode
        bbox = None
        if prev and not full and since != h:
            b = ImageChops.difference(prev[0].convert("L"), img.convert("L")).getbbox()
            if b:
                x0, y0, x1, y1 = b
                x0, x1 = x0 // 8 * 8, min(render.W, -(-x1 // 8) * 8)
                bbox = [x0, y0, x1 - x0, y1 - y0]
        return {
            "hash": h, "mode": mode, "changed": since != h, "full_refresh": full, "bbox": bbox,
            "clock": list(clock), "time": now.strftime("%Y-%m-%dT%H:%M"),
            "next_check_s": self._next_check(),
            "errors": dict(self.data.errors), "width": render.W, "height": render.H,
        }


PAGE = """<!doctype html><html lang="de"><meta charset="utf-8"><meta name="viewport" content="width=device-width">
<title>E-Paper-Dashboard</title><meta http-equiv="refresh" content="60">
<style>body{{font-family:system-ui,sans-serif;margin:24px;background:#eee}}img{{background:#fff;box-shadow:0 1px 4px #0003;
max-width:100%;image-rendering:pixelated}}h2{{font-size:15px;margin:24px 0 8px}}code{{background:#fff;padding:2px 4px}}</style>
<h1 style="font-size:20px">E-Paper-Dashboard {demo}</h1>
<p>Modus jetzt: <b>{mode}</b> · Hash <code>{hash}</code> · {time}</p>
<p>Handy: <b>{phone}</b>{track}</p>{notices}{errors}
<img src="image.png{tq}" width="792" height="272" alt="Aktuelles Bild">
<h2>Vorschau: Morgens</h2><img src="preview.png?mode=morning{ta}" width="792" height="272" alt="Morgens">
<h2>Vorschau: Unterricht</h2><img src="preview.png?mode=school{ta}" width="792" height="272" alt="Unterricht">
<h2>Vorschau: Freizeit</h2><img src="preview.png?mode=free{ta}" width="792" height="272" alt="Freizeit">
<p>Andere Uhrzeit testen: <code>preview.png?at=2026-12-01T09:40</code></p>{oepl}</html>"""


def make_handler(app: Dashboard):
    token = app.cfg.get("server", {}).get("token", "")

    class H(BaseHTTPRequestHandler):
        def log_message(self, fmt, *args):
            log.debug("%s %s", self.address_string(), fmt % args)

        def send(self, body: bytes, ctype: str, code=200, headers=None):
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            for k, v in (headers or {}).items():
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(body)

        def json(self, obj, code=200):
            return self.send(json.dumps(obj).encode(), "application/json", code)

        def authorized(self, q) -> bool:
            return not token or hmac.compare_digest(q.get("token", self.headers.get("X-Token", "")), token)

        def do_POST(self):
            u = urlparse(self.path)
            q = {k: v[0] for k, v in parse_qs(u.query).items()}
            if not self.authorized(q):
                return self.send(b"forbidden", "text/plain", 403)
            try:
                n = int(self.headers.get("Content-Length", 0))
                if n > 2_000_000:
                    return self.send(b"too large", "text/plain", 413)
                body = json.loads(self.rfile.read(n) or b"{}")
                if u.path == "/api/phone/state":
                    return self.json(app.hub.update_state(body))
                if u.path == "/api/control":
                    return self.json(app.control(str(body.get("action", "")), int(body.get("delta", 0) or 0)))
                self.send(b"not found", "text/plain", 404)
            except (ValueError, TypeError) as e:
                self.send(f"bad request: {e}".encode(), "text/plain", 400)

        def do_GET(self):
            u = urlparse(self.path)
            q = {k: v[0] for k, v in parse_qs(u.query).items()}
            if not self.authorized(q):
                return self.send(b"forbidden", "text/plain", 403)
            tq = f"?token={token}" if token else ""
            ta = f"&token={token}" if token else ""
            try:
                if u.path in ("/", "/index.html"):
                    img, mode, clock, h, now = app.frame()
                    errs = "".join(f"<p style='color:#b00'>{html.escape(k)}: {html.escape(v)}</p>"
                                   for k, v in app.data.errors.items())
                    ms = app.hub.status()
                    phone = "verbunden" if ms["phone_online"] else "nicht verbunden"
                    track = f" · {html.escape(ms['title'])}" if ms["title"] else ""
                    ns = app.reminders.current(app.now(), app.data.events, app.data.school)
                    notices = (f"<p>Mitteilung: <b>{html.escape(ns[0].title)}</b> · <a href='api/dismiss{tq}'>erledigt</a></p>"
                               if ns else "")
                    oepl = ""
                    if app.oepl:
                        oepl = "<h2>Preisschilder (OpenEPaperLink)</h2>" + "".join(
                            f"<p><b>{html.escape(t['name'] or t['mac'])}</b> · <code>{t['mac']}</code> · "
                            f"{'gesendet ' + t['sent'] if t['sent'] else 'noch nicht gesendet'}"
                            f"{' · <span style=color:#b00>' + html.escape(t['error']) + '</span>' if t['error'] else ''}<br>"
                            f"<img src='oepl.png?tag={t['mac']}{ta}' style='margin-top:6px' alt='Schild'></p>"
                            for t in app.oepl.status()["tags"]) + f"<p><a href='api/oepl/push{tq}'>Jetzt an alle Schilder senden</a></p>"
                    body = PAGE.format(demo="(Demo-Daten)" if app.demo else "", mode=mode, hash=h, phone=phone, track=track,
                                       notices=notices, oepl=oepl,
                                       time=now.strftime("%d.%m.%Y %H:%M"), errors=errs, tq=tq, ta=ta)
                    return self.send(body.encode(), "text/html; charset=utf-8")
                if u.path == "/meta.json":
                    return self.send(json.dumps(app.meta(q.get("since"))).encode(), "application/json")
                if u.path in ("/image.png", "/image.bin", "/preview.png"):
                    at = dt.datetime.fromisoformat(q["at"]) if "at" in q else None
                    mode = q.get("mode") if q.get("mode") in ("morning", "school", "free", "notice") else None
                    if u.path == "/preview.png" and at is None and mode:
                        at = _example_time(app, mode)
                    img, m, clock, h, _ = app.frame(at, mode) if (at or mode) else app.frame()
                    hdr = {"X-Hash": h, "X-Mode": m}
                    if u.path == "/image.bin":
                        return self.send(render.pack(img), "application/octet-stream", headers=hdr)
                    buf = io.BytesIO()
                    img.save(buf, "PNG")
                    return self.send(buf.getvalue(), "image/png", headers=hdr)
                if u.path == "/oepl.png":  # Vorschau eines Preisschilds: ?tag=<MAC oder Nummer>&view=...&at=...
                    if not app.oepl:
                        return self.send(b"[oepl] ist nicht aktiviert", "text/plain", 404)
                    tag = app.oepl.tag(q.get("tag"))
                    if tag is None:
                        return self.send(b"Schild nicht in der Konfiguration", "text/plain", 404)
                    at = dt.datetime.fromisoformat(q["at"]) if "at" in q else None
                    img, view = app.oepl.frame(tag, at, q.get("view"))
                    buf = io.BytesIO()
                    img.save(buf, "PNG")
                    return self.send(buf.getvalue(), "image/png", headers={"X-View": view})
                if u.path == "/api/oepl/push":  # alle Schilder sofort neu schicken
                    if not app.oepl:
                        return self.json({"ok": False, "error": "[oepl] ist nicht aktiviert"}, 404)
                    app.oepl.push_once(force=True)
                    return self.json(app.oepl.status())
                if u.path == "/healthz":
                    return self.send(b"ok", "text/plain")
                if u.path == "/api/phone/commands":
                    wait = max(0.0, min(50.0, float(q.get("wait", 25))))
                    return self.json({"commands": app.hub.wait_commands(wait)})
                if u.path == "/api/control":  # zum Testen im Browser: /api/control?action=next
                    return self.json(app.control(q.get("action", ""), int(q.get("delta", 0) or 0)))
                if u.path == "/api/dismiss":  # Mitteilung wegdrücken, auch aus dem Browser
                    return self.json(app.control("dismiss"))
                if u.path == "/api/status":
                    notices = app.reminders.current(app.now(), app.data.events, app.data.school)
                    return self.json({"media": app.hub.status(), "errors": dict(app.data.errors),
                                      "notices": [n.title for n in notices],
                                      "oepl": app.oepl.status() if app.oepl else None})
                self.send(b"not found", "text/plain", 404)
            except Exception as e:  # noqa: BLE001
                traceback.print_exc()
                self.send(f"error: {e}".encode(), "text/plain", 500)

    return H


def _example_time(app: Dashboard, mode: str) -> dt.datetime:
    """Für die Vorschau einen passenden Zeitpunkt am nächsten Schultag wählen."""
    now = app.now()
    school = app.data.school
    days = sorted({l.start.date() for l in (school.lessons if school else []) if not l.cancelled
                   and l.start.date() >= now.date()})
    day = days[0] if days else now.date()
    held = sorted((l for l in school.on(day) if not l.cancelled), key=lambda l: l.start) if school else []
    if not held:
        return now
    if mode == "morning":
        return held[0].start - dt.timedelta(minutes=48)
    if mode == "school":
        cur = held[min(1, len(held) - 1)]
        return cur.start + (cur.end - cur.start) * 0.6
    return max(l.end for l in held) + dt.timedelta(hours=2, minutes=7)


def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    path = sys.argv[1] if len(sys.argv) > 1 else "config.toml"
    with open(path, "rb") as f:
        cfg = tomllib.load(f)
    app = Dashboard(cfg)
    app.refresh()
    threading.Thread(target=app.loop, daemon=True).start()
    if app.oepl:
        threading.Thread(target=app.oepl.loop, daemon=True).start()
        log.info("OpenEPaperLink: %d Schild(er), Access Point %s", len(app.oepl.tags), app.oepl.ap)
    s = cfg.get("server", {})
    host = s.get("host", "0.0.0.0")
    # In Docker legt docker-compose.yml den internen Port fest; der Port nach außen steht in .env
    port = int(os.environ.get("CROWCLOCK_INTERNAL_PORT") or s.get("port", 8080))
    log.info("Dashboard läuft auf http://%s:%s/%s", host, port, " (Demo-Daten)" if app.demo else "")
    srv = ThreadingHTTPServer((host, port), make_handler(app))
    srv.daemon_threads = True
    srv.serve_forever()


if __name__ == "__main__":
    main()
