"""Zeichnet das Dashboard als 1-Bit-Bild (792×272) für das CrowPanel 5,79"."""
from __future__ import annotations

import datetime as dt
from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from . import modes
from .model import Data, Lesson, Monitor, Notice, Weather

W, H = 792, 272
BLACK, WHITE = 0, 255
FONT_DIR = Path(__file__).resolve().parent.parent / "fonts"
_FILES = {"reg": "Inter-Regular.ttf", "semi": "Inter-SemiBold.ttf", "bold": "Inter-Bold.ttf",
          "xbold": "Inter-ExtraBold.ttf", "ital": "Inter-Italic.ttf", "disp": "InterDisplay-Bold.ttf"}


@lru_cache(maxsize=None)
def font(kind: str, size: int) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(str(FONT_DIR / _FILES[kind]), size)


class Pen:
    def __init__(self, img: Image.Image):
        self.d = ImageDraw.Draw(img)
        self.d.fontmode = "1"  # ohne Kantenglättung: scharf auf 1-Bit-E-Paper

    @staticmethod
    def width(s: str, f) -> float:
        return f.getlength(s)

    def fit(self, s: str, f, maxw: float) -> str:
        if self.width(s, f) <= maxw:
            return s
        while s and self.width(s + "…", f) > maxw:
            s = s[:-1]
        return s.rstrip() + "…" if s else ""

    def text(self, x, y, s, f, fill=BLACK, anchor="lm"):
        self.d.text((x, y), s, font=f, fill=fill, anchor=anchor)
        return self.width(s, f)

    def label(self, x, y, s, size=10, fill=BLACK, spacing=1.5, anchor="l"):
        """Großbuchstaben mit Sperrung, wie im Entwurf."""
        f = font("xbold", size)
        total = sum(self.width(c, f) + spacing for c in s) - spacing
        if anchor == "r":
            x -= total
        for c in s:
            self.d.text((x, y), c, font=f, fill=fill, anchor="lm")
            x += self.width(c, f) + spacing
        return total

    def box(self, x, y, w, h, width=2, fill=None):
        self.d.rectangle([x, y, x + w - 1, y + h - 1], outline=BLACK, width=width, fill=fill)

    def fill(self, x, y, w, h, color=BLACK):
        if w <= 0 or h <= 0:
            return
        self.d.rectangle([x, y, x + w - 1, y + h - 1], fill=color)

    def hline(self, x0, x1, y, width=1, color=BLACK):
        self.d.rectangle([x0, y, x1, y + width - 1], fill=color)

    def biggest(self, s: str, kind: str, sizes, maxw: float):
        for size in sizes:
            f = font(kind, size)
            if self.width(s, f) <= maxw:
                return f
        return font(kind, sizes[-1])


def _hm(t: dt.datetime) -> str:
    return t.strftime("%H:%M")


def _pct(v: float | None) -> str:
    if v is None:
        return "–"
    return "100 %" if v >= 99.995 else f"{v:.2f} %".replace(".", ",")


def _ago(since: dt.datetime | None, now: dt.datetime) -> str:
    if not since:
        return "offline"
    mins = max(0, int((now - since).total_seconds() // 60))
    if mins < 60:
        return f"seit {mins} Min"
    if mins < 48 * 60:
        return f"seit {mins // 60} Std"
    return f"seit {mins // 1440} T"


def _subject(l: Lesson, p: Pen, f, maxw: float) -> str:
    name = l.subject_long or l.subject
    return name if p.width(name, f) <= maxw else p.fit(l.subject or name, f, maxw)


# ---------------------------------------------------------------- Widgets

def w_timetable(p: Pen, x, y, w, h, lessons: list[Lesson], day: dt.date, error: str | None):
    p.box(x, y, w, h)
    p.label(x + 10, y + 15, "UNTIS · HEUTE")
    p.text(x + w - 10, y + 15, modes.date_short(day), font("reg", 11), anchor="rm")
    p.hline(x + 8, x + w - 9, y + 26)
    top, bottom = y + 30, y + h - 6
    if not lessons:
        p.text(x + 10, top + 16, error or "Heute keine Stunden", font("reg", 13))
        return
    rh = min(24, (bottom - top) // len(lessons))
    size = 13 if rh >= 22 else 12 if rh >= 19 else 11
    for i, l in enumerate(lessons):
        ry = top + i * rh
        cy = ry + rh // 2
        fg = BLACK
        if l.status == "KA":
            p.fill(x + 4, ry + 1, w - 8, rh - 2)
            fg = WHITE
        p.text(x + 10, cy, str(l.num or ""), font("bold", size), fill=fg)
        room_f = font("xbold" if l.status == "RAUM" else "reg", size)
        right = "FREI" if l.cancelled else l.room
        if l.cancelled:
            room_f = font("xbold", size - 2)
        rw = p.text(x + w - 10, cy, right, room_f, fill=fg, anchor="rm")
        if l.status == "RAUM":
            p.hline(int(x + w - 10 - rw), x + w - 10, cy + size // 2 + 2, 2, fg)
        maxw = w - 36 - rw - 12
        sx = x + 28
        if l.status == "KA":
            p.text(sx, cy, p.fit(_subject(l, p, font("xbold", size), maxw - 30) + " · KA", font("xbold", size), maxw), font("xbold", size), fill=fg)
        elif l.cancelled:
            s = _subject(l, p, font("reg", size), maxw)
            sw = p.text(sx, cy, s, font("reg", size))
            p.hline(sx, int(sx + sw), cy, 1)
        elif l.status == "VERTRETUNG":
            f = font("ital", size)
            s = _subject(l, p, f, maxw - 40)
            p.text(sx, cy, p.fit(f"{s} ({l.teacher})" if l.teacher else s, f, maxw), f)
        else:
            f = font("semi" if l.status == "SONDER" else "reg", size)
            s = _subject(l, p, f, maxw - 10)
            p.text(sx, cy, s + (" *" if l.status == "SONDER" else ""), f)


def w_now(p: Pen, x, y, w, h, lessons: list[Lesson], now: dt.datetime):
    p.box(x, y, w, h)
    cur, nxt = modes.now_and_next(lessons, now)
    ix, iw = x + 12, w - 24
    held = [l for l in lessons if not l.cancelled]
    prev_end = max((l.end for l in held if l.end <= now), default=None)

    if cur:
        p.label(ix, y + 16, f"JETZT · {cur.num}. STD · BIS {_hm(cur.end)}")
        big = cur.subject_long or cur.subject
        span = (cur.start, cur.end)
    else:
        until = _hm(nxt.start) if nxt else ""
        long_gap = nxt and prev_end and (nxt.start - prev_end) >= dt.timedelta(minutes=40)
        p.label(ix, y + 16, f"{'FREISTUNDE' if long_gap else 'PAUSE'} · BIS {until}")
        big = "Freistunde" if long_gap else "Pause"
        span = (prev_end or now, nxt.start if nxt else now)
    f = p.biggest(big, "disp", (40, 34, 30, 26), iw)
    if p.width(big, f) > iw and cur:
        big = cur.subject or big  # Langname passt nicht -> Kürzel
        f = p.biggest(big, "disp", (40, 34, 30, 26), iw)
    p.text(ix, y + 48, p.fit(big, f, iw), f)

    sub_y = y + 76
    if cur:
        parts = [cur.room, cur.teacher]
        sx = ix + p.text(ix, sub_y, p.fit(" · ".join(filter(None, parts)), font("reg", 13), iw - 110), font("reg", 13))
        tag = {"KA": "KLASSENARBEIT", "VERTRETUNG": "VERTRETUNG", "RAUM": "RAUM NEU"}.get(cur.status)
        if tag:
            _badge(p, sx + 8, sub_y, tag)
    # Fortschritt
    total = (span[1] - span[0]).total_seconds() or 1
    frac = min(1, max(0, (now - span[0]).total_seconds() / total))
    p.box(ix, y + 90, iw, 10)
    p.fill(ix + 2, y + 92, int((iw - 4) * frac), 6)

    p.hline(ix, ix + iw, y + 110, 2)
    # Während einer Stunde: die nächste; in der Pause: die Stunde, die gleich beginnt
    target, head = nxt, ("DANACH" if cur else "GLEICH")
    if target:
        p.label(ix, y + 124, f"{head} · {_hm(target.start)} · {target.num}. STD")
        fs = font("disp", 22)
        name = p.fit(target.subject_long or target.subject, fs, iw - 120)
        nw = p.text(ix, y + 146, name, fs)
        tag = {"KA": "KLASSENARBEIT", "VERTRETUNG": "VERTRETUNG", "RAUM": "RAUM NEU"}.get(target.status)
        if tag:
            _badge(p, ix + nw + 8, y + 146, tag)
        p.text(ix, y + 168, p.fit(" · ".join(filter(None, (target.room, target.teacher))), font("reg", 12), iw), font("reg", 12))
    else:
        p.label(ix, y + 124, "DANACH")
        p.text(ix, y + 146, "Schulschluss", font("disp", 22))

    # Fußzeile
    later = [l for l in lessons if l.cancelled and l.start >= now]
    note = ""
    if later:
        note = "/".join(f"{l.num}." for l in later) + " Std entfällt"
    else:
        moved = [l for l in lessons if l.status == "RAUM" and l.start >= now]
        if moved:
            note = f"Raum neu: {moved[0].subject} {moved[0].room}"
    p.hline(ix, ix + iw, y + h - 26, 1)
    p.text(ix, y + h - 14, p.fit(note, font("reg", 11), iw - 90), font("reg", 11))
    last = max((l.end for l in held), default=None)
    if last:
        p.text(ix + iw, y + h - 14, f"Schluss {_hm(last)}", font("xbold", 11), anchor="rm")


def _badge(p: Pen, x, cy, s, size=11):
    f = font("xbold", size)
    w = p.width(s, f) + 12
    p.fill(x, cy - size // 2 - 4, int(w), size + 8)
    p.text(x + 6, cy, s, f, fill=WHITE)
    return w


def w_uptime(p: Pen, x, y, w, h, monitors: list[Monitor] | None, now: dt.datetime, error: str | None, rh: int = 24):
    p.box(x, y, w, h)
    p.label(x + 10, y + 15, "UPTIME")
    if monitors is None:
        p.hline(x + 8, x + w - 9, y + 26)
        p.text(x + 10, y + 44, p.fit(error or "keine Daten", font("reg", 12), w - 20), font("reg", 12))
        return
    active = [m for m in monitors if not m.paused]
    online = sum(m.up for m in active)
    p.text(x + w - 10, y + 15, f"{online}/{len(active)} online", font("xbold", 11), anchor="rm")
    p.hline(x + 8, x + w - 9, y + 26)
    top, bottom = y + 30, y + h - 6
    fits = max(1, (bottom - top) // rh)
    show = monitors if len(monitors) <= fits else monitors[:fits - 1]
    size = 13 if rh >= 22 else 12
    for i, m in enumerate(show):
        ry = top + i * rh
        cy = ry + rh // 2
        fg = BLACK
        if not m.up:
            p.fill(x + 4, ry + 1, w - 8, rh - 2)
            fg = WHITE
            p.d.line([x + 11, cy - 4, x + 19, cy + 4], fill=WHITE, width=2)
            p.d.line([x + 11, cy + 4, x + 19, cy - 4], fill=WHITE, width=2)
            right = _ago(m.down_since, now)
        elif m.paused:
            p.d.ellipse([x + 11, cy - 4, x + 19, cy + 4], outline=BLACK, width=1)
            right = "pausiert"
        else:
            p.d.ellipse([x + 11, cy - 4, x + 19, cy + 4], fill=BLACK)
            right = _pct(m.uptime)
        rw = p.text(x + w - 10, cy, right, font("reg", 11), fill=fg, anchor="rm")
        nf = font("xbold" if not m.up else "reg", size)
        p.text(x + 27, cy, p.fit(m.name, nf, w - 27 - 10 - rw - 8), nf, fill=fg)
    if len(show) < len(monitors):
        rest = monitors[len(show):]
        cy = top + len(show) * rh + rh // 2
        p.text(x + 27, cy, f"+{len(rest)} weitere online" if all(m.up for m in rest) else f"+{len(rest)} weitere",
               font("ital", 11))


def _wrap(p: Pen, s: str, f, maxw: float, lines: int) -> list[str]:
    words, out, cur = s.split(), [], ""
    for wd in words:
        t = f"{cur} {wd}".strip()
        if p.width(t, f) <= maxw:
            cur = t
            continue
        if cur:
            out.append(cur)
        cur = wd
        if len(out) == lines:
            break
    if cur and len(out) < lines:
        out.append(cur)
    used = " ".join(out)
    if len(used) < len(" ".join(words)) and out:
        out[-1] = p.fit(out[-1] + " …", f, maxw) if p.width(out[-1] + " …", f) > maxw else out[-1] + " …"
    return [p.fit(l, f, maxw) for l in out[:lines]]


def _mmss(ms: int) -> str:
    s = max(0, ms // 1000)
    return f"{s // 3600}:{s // 60 % 60:02d}:{s % 60:02d}" if s >= 3600 else f"{s // 60}:{s % 60:02d}"


def _note(p: Pen, x, y, s):
    """Platzhalter, wenn es kein Cover gibt: Rahmen mit Notensymbol."""
    p.box(x, y, s, s, width=2)
    u = s / 24
    d = p.d
    d.ellipse([x + 6 * u, y + 14 * u, x + 11 * u, y + 18.5 * u], fill=BLACK)
    d.ellipse([x + 13 * u, y + 12 * u, x + 18 * u, y + 16.5 * u], fill=BLACK)
    d.rectangle([x + 9.6 * u, y + 6 * u, x + 11 * u, y + 16.5 * u], fill=BLACK)
    d.rectangle([x + 16.6 * u, y + 4 * u, x + 18 * u, y + 14.5 * u], fill=BLACK)
    d.polygon([(x + 9.6 * u, y + 6 * u), (x + 18 * u, y + 4 * u), (x + 18 * u, y + 7 * u), (x + 9.6 * u, y + 9 * u)], fill=BLACK)


def _state_icon(p: Pen, x, cy, playing: bool, s=14, fg=BLACK):
    if playing:
        p.d.polygon([(x, cy - s / 2), (x + s * 0.85, cy), (x, cy + s / 2)], fill=fg)
    else:
        p.d.rectangle([x, cy - s / 2, x + s * 0.3, cy + s / 2], fill=fg)
        p.d.rectangle([x + s * 0.55, cy - s / 2, x + s * 0.85, cy + s / 2], fill=fg)


def w_music(p: Pen, img: Image.Image, x, y, w, h, music: dict | None, compact: bool = False):
    p.box(x, y, w, h)
    p.label(x + 10, y + 15, "MUSIK")
    m = music["m"] if music else None
    if m is None:
        p.hline(x + 8, x + w - 9, y + 26)
        msg = "Handy nicht verbunden" if music is None or not music.get("online") else "Gerade läuft nichts"
        _note(p, x + 10, y + 36, 48)
        p.text(x + 68, y + 60, p.fit(msg, font("reg", 12), w - 80), font("reg", 12))
        return
    status = "PAUSE" if not m.playing else (m.app.upper() if m.app else "")
    if status:
        p.label(x + w - 10, y + 15, p.fit(status, font("xbold", 10), w - 80), anchor="r")
    p.hline(x + 8, x + w - 9, y + 26)

    size = 76 if compact else 96
    cx, cy = x + 10, y + 34
    cover = (music.get("cover") or {}).get(size)
    if cover is not None:
        img.paste(cover, (cx, cy))
        p.box(cx - 1, cy - 1, size + 2, size + 2, width=1)
    else:
        _note(p, cx, cy, size)

    pos, dur = music.get("pos", 0), m.duration_ms
    if compact:
        tx, tw = cx + size + 10, w - size - 30
        ty = cy + 10
        for line in _wrap(p, m.title, font("bold", 14), tw, 2):
            p.text(tx, ty, line, font("bold", 14))
            ty += 18
        p.text(tx, ty + 2, p.fit(m.artist, font("reg", 12), tw), font("reg", 12))
        _state_icon(p, tx, cy + size - 8, m.playing, 12)
        if m.volume is not None:
            p.text(tx + 20, cy + size - 8, f"{m.volume} %", font("reg", 11))
        bar_y = y + h - 26
    else:
        rx, rw = cx + size + 12, w - size - 34
        _state_icon(p, rx, cy + 14, m.playing, 22)
        p.text(rx + 26, cy + 14, "läuft" if m.playing else "Pause", font("semi", 12))
        if m.volume is not None:
            p.text(rx, cy + 46, "LAUTSTÄRKE", font("xbold", 9))
            p.box(rx, cy + 56, rw, 9, width=1)
            p.fill(rx + 2, cy + 58, int((rw - 4) * m.volume / 100), 5)
            p.text(rx, cy + 78, f"{m.volume} %", font("reg", 11))
        ty = cy + size + 16
        for line in _wrap(p, m.title, font("bold", 15), w - 20, 2):
            p.text(x + 10, ty, line, font("bold", 15))
            ty += 19
        p.text(x + 10, ty + 1, p.fit(m.artist, font("reg", 13), w - 20), font("reg", 13))
        if m.album and ty + 18 < y + h - 34:
            p.text(x + 10, ty + 18, p.fit(m.album, font("ital", 11), w - 20), font("ital", 11))
        bar_y = y + h - 22
    if dur:
        bx, bw = x + 10, w - 20 - 40
        p.box(bx, bar_y - 4, bw, 8, width=1)
        p.fill(bx + 2, bar_y - 2, int((bw - 4) * min(1, pos / dur)), 4)
        p.text(x + w - 10, bar_y, _mmss(dur), font("reg", 11), anchor="rm")


def w_clock(p: Pen, x, y, w, h, now: dt.datetime, sub: str):
    p.fill(x, y, w, h)
    f = p.biggest(_hm(now), "disp", (56, 50, 44), w - 28)
    p.text(x + 14, y + h // 2 - 8, _hm(now), f, fill=WHITE)
    p.text(x + 14, y + h // 2 + 26, p.fit(sub, font("reg", 12), w - 28), font("reg", 12), fill=WHITE)


def icon(p: Pen, kind: str, x, y, s=34):
    d = p.d
    u = s / 24.0

    def P(a, b):
        return (x + a * u, y + b * u)

    def sun(cx, cy, r):
        d.ellipse([*P(cx - r, cy - r), *P(cx + r, cy + r)], outline=BLACK, width=2)
        for dx, dy in ((0, -1), (0, 1), (-1, 0), (1, 0), (.7, .7), (-.7, -.7), (.7, -.7), (-.7, .7)):
            d.line([P(cx + dx * (r + 1.6), cy + dy * (r + 1.6)), P(cx + dx * (r + 3.2), cy + dy * (r + 3.2))], fill=BLACK, width=2)

    def cloud(ox=0, oy=0):
        d.rounded_rectangle([*P(3 + ox, 13 + oy), *P(21 + ox, 20 + oy)], radius=3.5 * u, fill=BLACK)
        d.ellipse([*P(6 + ox, 8 + oy), *P(15 + ox, 17 + oy)], fill=BLACK)
        d.ellipse([*P(11 + ox, 10 + oy), *P(19 + ox, 18 + oy)], fill=BLACK)
        d.rounded_rectangle([*P(5 + ox, 15 + oy), *P(19 + ox, 18.3 + oy)], radius=1.5 * u, fill=WHITE)
        d.ellipse([*P(8 + ox, 10 + oy), *P(13 + ox, 15.5 + oy)], fill=WHITE)
        d.ellipse([*P(13 + ox, 12 + oy), *P(17 + ox, 16.5 + oy)], fill=WHITE)
        d.rectangle([*P(8 + ox, 13 + oy), *P(17 + ox, 16.5 + oy)], fill=WHITE)

    if kind == "sun":
        sun(12, 12, 4.5)
    elif kind == "partly":
        sun(8, 8, 3)
        cloud(1, 1)
    elif kind == "fog":
        for i, yy in enumerate((8, 12, 16, 20)):
            d.line([P(3 + (i % 2) * 2, yy), P(21 - ((i + 1) % 2) * 2, yy)], fill=BLACK, width=2)
    else:
        cloud(0, -3)
        if kind in ("rain", "drizzle"):
            n = 3 if kind == "rain" else 2
            for i in range(n):
                xx = 8 + i * (8 / max(1, n - 1)) if n > 1 else 12
                d.line([P(xx + 1, 18.5), P(xx - 1, 23)], fill=BLACK, width=2)
        elif kind == "snow":
            for xx in (8, 12, 16):
                d.ellipse([*P(xx - 1.1, 19.5), *P(xx + 1.1, 21.7)], fill=BLACK)
        elif kind == "thunder":
            d.line([P(13, 17), P(10, 20.5), P(13.5, 20.5), P(11, 24)], fill=BLACK, width=2)


def w_weather(p: Pen, x, y, w, h, wx: Weather | None, place: str, error: str | None):
    p.box(x, y, w, h)
    cy = y + h // 2
    if wx is None:
        p.text(x + 12, cy, p.fit(error or "Wetter: keine Daten", font("reg", 12), w - 24), font("reg", 12))
        return
    icon(p, wx.kind, x + 10, cy - 17, 34)
    p.text(x + 52, cy - 8, f"{round(wx.temp)}°", font("disp", 26))
    p.text(x + 52, cy + 15, f"{round(wx.t_max)}°/{round(wx.t_min)}° · {wx.rain_prob} %", font("reg", 11))
    p.label(x + w - 12, cy - 9, place.upper(), size=9, spacing=1, anchor="r")
    p.text(x + w - 12, cy + 9, p.fit(wx.text, font("semi", 12), w - 150), font("semi", 12), anchor="rm")


def free_left(p: Pen, x, y, w, h, now: dt.datetime, st: modes.State):
    pad = 18
    p.text(x + pad, y + 46, modes.date_long(now.date()), font("semi", 15))
    f = p.biggest(_hm(now), "disp", (132, 120, 108), w - 2 * pad)
    p.text(x + pad - 4, y + 122, _hm(now), f)

    reason = st.reason
    line = ""
    nf, nd = st.next_first, st.next_day
    if reason == "GLEICH SCHULE":
        held = [l for l in st.today if not l.cancelled]
        badge = "HEUTE SCHULE"
        if held:
            line = f"Ab {_hm(held[0].start)} · {held[0].subject_long or held[0].subject}"
    else:
        badge = reason
        if nd:
            tomorrow = now.date() + dt.timedelta(days=1)
            when = "Morgen" if nd == tomorrow else f"Nächster Schultag: {modes.WD_SHORT[nd.weekday()]}"
            if nd != tomorrow and (nd - now.date()).days > 6:
                when = f"Nächster Schultag: {modes.date_short(nd)}"
            line = f"{when} {_hm(nf.start)} · {nf.subject_long or nf.subject}" if nf else when
            if st.holiday:
                left = (st.holiday.end - now.date()).days + 1
                line = f"noch {left} {'Tag' if left == 1 else 'Tage'} · {line}"
    bw = _badge(p, x + pad, y + 204, p.fit(badge, font("xbold", 11), 220))
    p.text(x + pad + bw + 10, y + 204, p.fit(line, font("reg", 13), w - 2 * pad - bw - 10), font("reg", 13))


def w_notice(p: Pen, notices: list[Notice], now: dt.datetime):
    """Große Mitteilung über den ganzen Bildschirm (hell, mit kräftigem Rahmen)."""
    n = notices[0]
    p.box(4, 4, W - 8, H - 8, width=4)
    pad = 28
    p.label(pad, 34, n.label or ("TERMIN" if n.kind == "event" else "ERINNERUNG"), size=13, spacing=2)
    p.text(W - pad, 34, _hm(now), font("disp", 28), anchor="rm")
    # Titel: so groß wie möglich, zur Not zweizeilig
    maxw = W - 2 * pad
    f = p.biggest(n.title, "disp", (68, 60, 52, 46), maxw)
    lines = [n.title] if p.width(n.title, f) <= maxw else _wrap(p, n.title, font("disp", 44), maxw, 2)
    if len(lines) > 1:
        f = font("disp", 44)
    y = 122 if len(lines) == 1 else 98
    for line in lines:
        p.text(pad - 2, y, line, f)
        y += 50
    if n.subtitle:
        p.text(pad, 186 if len(lines) == 1 else 196, p.fit(n.subtitle, font("semi", 20), maxw), font("semi", 20))
    # Hinweis unten
    p.hline(pad, W - pad, 226, 2)
    p.d.ellipse([pad, 238, pad + 16, 254], outline=BLACK, width=2)
    p.d.ellipse([pad + 5, 243, pad + 11, 249], fill=BLACK)
    p.text(pad + 26, 246, "Drehknopf drücken = erledigt", font("reg", 14))
    if len(notices) > 1:
        p.text(W - pad, 246, f"+{len(notices) - 1} weitere", font("semi", 14), anchor="rm")


# ---------------------------------------------------------------- Layouts

def render(data: Data, now: dt.datetime, cfg: dict, force_mode: str | None = None,
           music: dict | None = None, notices: list[Notice] | None = None):
    """Gibt (Bild im Modus "1", Modus, Uhr-Bereich (x, y, w, h)) zurück."""
    img = Image.new("L", (W, H), WHITE)
    p = Pen(img)
    morning_from = dt.time.fromisoformat(cfg.get("display", {}).get("morning_from", "05:30"))
    place = cfg.get("weather", {}).get("name", "")
    st = modes.decide(data.school, now, morning_from)
    mode = force_mode or st.mode
    if notices and not force_mode:
        w_notice(p, notices, now)
        bw = img.point(lambda v: 0 if v < 128 else 255).convert("1")
        return bw, "notice", (W - 140, 10, 130, 50)
    err = data.errors
    pick = cfg.get("display", {}).get("right_widget", "auto")
    show_music = pick == "music" or (pick == "auto" and music is not None and music.get("m") is not None)

    def right(x, y, w, h, compact=False, rh=24):
        if show_music:
            w_music(p, img, x, y, w, h, music, compact)
        else:
            w_uptime(p, x, y, w, h, data.monitors, now, err.get("uptime"), rh=rh)

    if mode in ("morning", "school"):
        if mode == "morning":
            w_timetable(p, 10, 10, 270, 252, st.today, now.date(), err.get("untis"))
            held = [l for l in st.today if not l.cancelled]
            mins = int((held[0].start - now).total_seconds() // 60) if held else -1
            sub = f"1. Std in {mins} Min" if 0 <= mins <= 120 else modes.date_long(now.date())
        else:
            w_now(p, 10, 10, 270, 252, st.today, now)
            sub = modes.date_long(now.date())
        right(290, 10, 232, 252)
        clock = (532, 10, 250, 166)
        w_clock(p, *clock, now, sub)
        w_weather(p, 532, 186, 250, 76, data.weather, place, err.get("weather"))
    else:
        clock = (10, 10, 500, 252)
        free_left(p, *clock, now, st)
        right(520, 10, 262, 170, compact=True, rh=20)
        w_weather(p, 520, 190, 262, 72, data.weather, place, err.get("weather"))

    bw = img.point(lambda v: 0 if v < 128 else 255).convert("1")
    return bw, mode, clock


def pack(img: Image.Image) -> bytes:
    """1 Bit pro Pixel, Zeile für Zeile, MSB zuerst, 1 = schwarz. 792×272 -> 26 928 Bytes."""
    return bytes(b ^ 0xFF for b in img.convert("1").tobytes())
