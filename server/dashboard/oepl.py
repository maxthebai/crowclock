"""Bilder für OpenEPaperLink-Preisschilder (z. B. SoluM 2,9", 296×128, schwarz/weiß/rot).

CrowClock zeichnet pro Schild ein eigenes, kleines Bild und schickt es an einen OpenEPaperLink-
Access-Point (oder an oepl-multihub, das dieselbe Schnittstelle hat): POST /imgupload.
Neu geschickt wird nur, wenn sich der Inhalt ändert. Die Bilder enthalten deshalb keine
minutengenaue Uhr – jedes Neuzeichnen kostet das Schild Batterie.

Ansichten (view):
  auto       Mitteilung > im Unterricht "Jetzt/Danach" > morgens Stundenplan heute >
             nach der Schule Stundenplan des nächsten Schultags (falls bald) > sonst Wetter
  timetable  Stundenplan (heute, nach Schulschluss der nächste Schultag)
  now        Jetzt/Danach
  weather    Datum, Wetter, nächster Schultag
"""
from __future__ import annotations

import datetime as dt
import hashlib
import io
import logging
import threading
import time
import urllib.error
import urllib.request
import uuid

from PIL import Image

from . import modes
from .model import Data, Lesson, Notice
from .render import BLACK, WHITE, Pen, font, icon

log = logging.getLogger("dashboard")

RED_RGB = (255, 0, 0)
STATUS_TAG = {"KA": "KA", "VERTRETUNG": "VERTR.", "RAUM": "RAUM", "SONDER": "INFO"}


# ------------------------------------------------------------------ Zeichnen

class Canvas:
    """Zwei Ebenen: schwarz/weiß und rot. Beide werden mit Pen gezeichnet (0 = Farbe, 255 = leer)."""

    def __init__(self, w: int, h: int):
        self.w, self.h = w, h
        self.bw_img = Image.new("L", (w, h), WHITE)
        self.red_img = Image.new("L", (w, h), WHITE)
        self.bw = Pen(self.bw_img)
        self.red = Pen(self.red_img)

    def image(self) -> Image.Image:
        out = Image.new("RGB", (self.w, self.h), (255, 255, 255))
        black = self.bw_img.point(lambda v: 255 if v < 128 else 0).convert("1")
        red = self.red_img.point(lambda v: 255 if v < 128 else 0).convert("1")
        out.paste((0, 0, 0), mask=black)
        out.paste(RED_RGB, mask=red)
        return out


def _hm(t: dt.datetime) -> str:
    return t.strftime("%H:%M")


def _header(c: Canvas, left: str, right: str = "") -> int:
    """Roter Balken oben mit weißer Schrift. Gibt die erste freie y-Koordinate zurück."""
    hh = 22
    c.red.fill(0, 0, c.w, hh)
    rw = c.red.text(c.w - 6, hh // 2, right, font("semi", 12), fill=WHITE, anchor="rm") if right else 0
    c.red.text(6, hh // 2, c.red.fit(left, font("xbold", 13), c.w - rw - 18), font("xbold", 13), fill=WHITE)
    return hh


def _day_title(day: dt.date, today: dt.date) -> str:
    if day == today:
        return "HEUTE"
    if day == today + dt.timedelta(days=1):
        return "MORGEN"
    return modes.WEEKDAYS[day.weekday()].upper()


def v_timetable(c: Canvas, lessons: list[Lesson], day: dt.date, today: dt.date, error: str | None):
    top = _header(c, f"{_day_title(day, today)} · STUNDENPLAN", modes.date_short(day))
    lessons = sorted(lessons, key=lambda l: l.start)
    if not lessons:
        c.bw.text(8, top + 30, c.bw.fit(error or "Keine Stunden", font("reg", 14), c.w - 16), font("reg", 14))
        return
    avail = c.h - top - 2
    rh = max(12, min(20, avail // len(lessons)))
    size = max(10, min(15, rh - 3))
    f, fb, fs = font("reg", size), font("semi", size), font("reg", max(9, size - 2))
    y = top + 1 + rh // 2
    for l in lessons[: avail // rh]:
        pen = c.red if l.cancelled else c.bw
        pen.text(6, y, f"{l.num or ''}", fb)
        room = "entfällt" if l.cancelled else l.room
        rw = (c.red if l.status in ("RAUM", "VERTRETUNG") or l.cancelled else c.bw).text(
            c.w - 6, y, room, fs, anchor="rm") if room else 0
        tag = "" if l.cancelled else STATUS_TAG.get(l.status, "")
        tw = 0
        if tag:
            tw = c.red.width(tag, font("xbold", 10)) + 8
            c.red.text(c.w - 6 - rw - tw, y, tag, font("xbold", 10))
        maxw = c.w - 28 - rw - tw - 10
        name = l.subject_long or l.subject
        if c.bw.width(name, f) > maxw:
            name = l.subject
        nw = pen.text(26, y, pen.fit(name, f, maxw), f)
        if l.cancelled:
            c.red.hline(24, 26 + nw + 2, y, 1)
        y += rh


def v_now(c: Canvas, lessons: list[Lesson], now: dt.datetime):
    cur, nxt = modes.now_and_next(lessons, now)
    held = [l for l in lessons if not l.cancelled]
    last = max((l.end for l in held), default=None)
    prev_end = max((l.end for l in held if l.end <= now), default=None)
    long_gap = bool(not cur and nxt and prev_end and (nxt.start - prev_end) >= dt.timedelta(minutes=40))
    gap = "Freistunde" if long_gap else "Pause"
    head = f"{cur.num}. STUNDE · BIS {_hm(cur.end)}" if cur else (f"{gap.upper()} · BIS {_hm(nxt.start)}" if nxt else "SCHLUSS")
    top = _header(c, head, f"Schluss {_hm(last)}" if last else "")
    iw = c.w - 16
    if cur:
        big, f = cur.subject_long or cur.subject, None
        f = c.bw.biggest(big, "disp", (30, 26, 22, 18), iw)
        if c.bw.width(big, f) > iw:
            big = cur.subject
        c.bw.text(8, top + 22, c.bw.fit(big, f, iw), f)
        sub = " · ".join(filter(None, (cur.room, cur.teacher)))
        sw = c.bw.text(8, top + 46, c.bw.fit(sub, font("reg", 13), iw - 70), font("reg", 13))
        tag = STATUS_TAG.get(cur.status)
        if tag:
            c.red.text(8 + sw + 8, top + 46, tag, font("xbold", 12))
    else:
        c.bw.text(8, top + 24, gap if nxt else "Schulschluss", font("disp", 28))
    c.bw.hline(8, c.w - 8, top + 60, 2)
    y = top + 76
    if nxt:
        head = "DANACH" if cur else "GLEICH"
        c.bw.label(8, y, f"{head} · {_hm(nxt.start)}", size=10)
        fn = font("semi", 16)
        name = nxt.subject_long or nxt.subject
        room = " · ".join(filter(None, (nxt.room, nxt.teacher)))
        rw = (c.red if nxt.status in ("RAUM", "VERTRETUNG") else c.bw).text(c.w - 8, y + 18, room, font("reg", 12), anchor="rm")
        nw = c.bw.text(8, y + 18, c.bw.fit(name, fn, iw - rw - 50), fn)
        tag = STATUS_TAG.get(nxt.status)
        if tag:
            c.red.text(8 + nw + 6, y + 18, tag, font("xbold", 11))
    later = [l for l in lessons if l.cancelled and l.start >= now]
    if later and c.h - y > 36:
        c.red.text(8, c.h - 8, c.red.fit("/".join(f"{l.num}." for l in later) + " Std entfällt", font("semi", 11), iw),
                   font("semi", 11))


def v_weather(c: Canvas, data: Data, now: dt.datetime, st: modes.State, place: str):
    top = _header(c, st.reason or "FREI", modes.date_short(now.date()))
    c.bw.text(8, top + 20, modes.date_long(now.date()), font("semi", 15))
    wx = data.weather
    if wx:
        icon(c.bw, wx.kind, 8, top + 34, 40)
        c.bw.text(56, top + 54, f"{round(wx.temp)}°", font("disp", 30))
        c.bw.text(120, top + 46, c.bw.fit(wx.text, font("semi", 13), c.w - 128), font("semi", 13))
        c.bw.text(120, top + 63, f"{round(wx.t_max)}°/{round(wx.t_min)}° · {wx.rain_prob} % · {place}", font("reg", 11))
    else:
        c.bw.text(8, top + 54, c.bw.fit(data.errors.get("weather", "Wetter: keine Daten"), font("reg", 12), c.w - 16),
                  font("reg", 12))
    nd, nf = st.next_day, st.next_first
    if nd:
        when = _day_title(nd, now.date()).capitalize() if (nd - now.date()).days <= 6 else modes.date_short(nd)
        line = f"{when} {_hm(nf.start)} · {nf.subject_long or nf.subject}" if nf else f"Nächster Schultag: {when}"
        if st.holiday:
            left = (st.holiday.end - now.date()).days + 1
            line = f"noch {left} {'Tag' if left == 1 else 'Tage'} · {line}"
        c.bw.hline(8, c.w - 8, c.h - 24, 1)
        c.bw.text(8, c.h - 11, c.bw.fit(line, font("reg", 12), c.w - 16), font("reg", 12))


def v_notice(c: Canvas, n: Notice, more: int):
    top = _header(c, n.label or ("TERMIN" if n.kind == "event" else "ERINNERUNG"), f"+{more}" if more else "")
    iw = c.w - 16
    f = c.bw.biggest(n.title, "disp", (34, 30, 26, 22), iw)
    if c.bw.width(n.title, f) <= iw:
        c.bw.text(8, top + 38, n.title, f)
        y = top + 72
    else:
        f = font("disp", 20)
        words, lines, line = n.title.split(), [], ""
        for w in words:
            if c.bw.width(f"{line} {w}".strip(), f) <= iw:
                line = f"{line} {w}".strip()
            else:
                lines.append(line)
                line = w
        lines.append(line)
        y = top + 22
        for ln in lines[:2]:
            c.bw.text(8, y, c.bw.fit(ln, f, iw), f)
            y += 26
        y += 8
    if n.subtitle:
        c.bw.text(8, min(y, c.h - 12), c.bw.fit(n.subtitle, font("semi", 14), iw), font("semi", 14))


def render_tag(data: Data, now: dt.datetime, cfg: dict, tag: dict, notices: list[Notice] | None = None,
               view: str | None = None) -> tuple[Image.Image, str]:
    """Bild (RGB, Schwarz/Weiß/Rot) und tatsächliche Ansicht für ein Schild."""
    w, h = int(tag.get("width", 296)), int(tag.get("height", 128))
    c = Canvas(w, h)
    view = view or tag.get("view", "auto")
    morning_from = dt.time.fromisoformat(cfg.get("display", {}).get("morning_from", "05:30"))
    st = modes.decide(data.school, now, morning_from)
    err = data.errors.get("untis")
    place = cfg.get("weather", {}).get("name", "")

    if view == "auto":
        if notices and tag.get("notices", True):
            view = "notice"
        elif st.mode == "school":
            view = "now"
        elif st.mode == "morning" or (st.next_day and (st.next_day - now.date()).days <= int(tag.get("plan_days", 1))
                                      and st.reason in ("SCHULSCHLUSS", "WOCHENENDE", "FREI", "GLEICH SCHULE")):
            view = "timetable"
        else:
            view = "weather"

    if view == "notice" and notices:
        v_notice(c, notices[0], len(notices) - 1)
    elif view == "now" and st.mode == "school":
        v_now(c, st.today, now)
    elif view in ("timetable", "now"):
        day, lessons = now.date(), st.today
        if st.mode == "free" and st.reason != "GLEICH SCHULE" and st.next_day and data.school:
            day, lessons = st.next_day, data.school.on(st.next_day)
        v_timetable(c, lessons, day, now.date(), err)
        view = "timetable"
    else:
        v_weather(c, data, now, st, place)
        view = "weather"
    return c.image(), view


# ------------------------------------------------------------------ Senden

def multipart(fields: dict[str, str], file_field: str, filename: str, payload: bytes,
              ctype: str = "image/png") -> tuple[bytes, str]:
    boundary = f"----crowclock{uuid.uuid4().hex}"
    out = io.BytesIO()
    for k, v in fields.items():
        out.write(f"--{boundary}\r\nContent-Disposition: form-data; name=\"{k}\"\r\n\r\n{v}\r\n".encode())
    out.write(f"--{boundary}\r\nContent-Disposition: form-data; name=\"{file_field}\"; filename=\"{filename}\"\r\n"
              f"Content-Type: {ctype}\r\n\r\n".encode())
    out.write(payload)
    out.write(f"\r\n--{boundary}--\r\n".encode())
    return out.getvalue(), f"multipart/form-data; boundary={boundary}"


def norm_mac(mac: str) -> str:
    h = "".join(ch for ch in str(mac) if ch.isalnum()).upper()
    return h.rjust(16, "0") if len(h) == 12 else h


class OeplPusher:
    def __init__(self, app):
        self.app = app
        self.cfg = app.cfg.get("oepl", {})
        self.ap = str(self.cfg.get("ap", "http://oepl-hub:8081")).rstrip("/")
        self.tags = [dict(t, mac=norm_mac(t["mac"])) for t in self.cfg.get("tags", []) if t.get("mac")]
        self.state: dict[str, dict] = {t["mac"]: {"hash": None, "sent": 0.0, "view": "", "error": "", "ok": None}
                                       for t in self.tags}
        self.lock = threading.Lock()

    def tag(self, key: str | None) -> dict | None:
        if not self.tags:
            return None
        if key is None:
            return self.tags[0]
        if key.isdigit() and int(key) < len(self.tags):
            return self.tags[int(key)]
        k = norm_mac(key)
        return next((t for t in self.tags if t["mac"] == k), None)

    def frame(self, tag: dict, now: dt.datetime | None = None, view: str | None = None):
        now = now or self.app.now()
        notices = self.app.reminders.current(now, self.app.data.events, self.app.data.school)
        with self.app.lock:
            return render_tag(self.app.data, now, self.app.cfg, tag, notices, view)

    def upload(self, mac: str, img: Image.Image) -> str:
        buf = io.BytesIO()
        img.save(buf, "PNG")
        body, ctype = multipart({"mac": mac, "dither": "0"}, "file", f"{mac}.png", buf.getvalue())
        req = urllib.request.Request(f"{self.ap}/imgupload", data=body, method="POST",
                                     headers={"Content-Type": ctype})
        with urllib.request.urlopen(req, timeout=20) as r:
            return r.read().decode(errors="replace").strip()

    def push_once(self, force: bool = False):
        for tag in self.tags:
            mac = tag["mac"]
            st = self.state[mac]
            try:
                img, view = self.frame(tag)
            except Exception as e:  # noqa: BLE001
                st["error"] = f"Zeichnen: {e}"[:120]
                log.warning("OEPL %s: Zeichnen fehlgeschlagen: %s", mac, e)
                continue
            h = hashlib.sha1(img.tobytes()).hexdigest()[:12]
            retry = st["ok"] is False and time.time() - st["sent"] > 60
            if h == st["hash"] and not force and not retry:
                continue
            st["sent"], st["view"] = time.time(), view
            try:
                answer = self.upload(mac, img)
                st.update(hash=h, ok=True, error="")
                log.info("OEPL %s (%s): neues Bild gesendet (%s, %s)", tag.get("name", mac), mac, view, answer)
            except urllib.error.HTTPError as e:
                text = e.read().decode(errors="replace").strip()
                hint = " – Schild war noch nicht beim Access Point" if "not found" in text else ""
                st.update(ok=False, error=f"HTTP {e.code}: {text}{hint}"[:160])
                log.warning("OEPL %s: %s", mac, st["error"])
            except (urllib.error.URLError, OSError) as e:
                st.update(ok=False, error=f"Access Point {self.ap} nicht erreichbar: {e}"[:160])
                log.warning("OEPL %s: %s", mac, st["error"])

    def loop(self):
        interval = max(15, int(self.cfg.get("check_s", 60)))
        time.sleep(10)  # erst Daten laden lassen
        while True:
            try:
                self.push_once()
            except Exception:  # noqa: BLE001
                log.exception("OEPL-Schleife")
            time.sleep(interval)

    def status(self) -> dict:
        return {"ap": self.ap, "tags": [{"name": t.get("name", ""), "mac": t["mac"], "view": self.state[t["mac"]]["view"],
                                         "ok": self.state[t["mac"]]["ok"], "error": self.state[t["mac"]]["error"],
                                         "sent": dt.datetime.fromtimestamp(self.state[t["mac"]]["sent"]).isoformat(
                                             timespec="seconds") if self.state[t["mac"]]["sent"] else None}
                                        for t in self.tags]}
