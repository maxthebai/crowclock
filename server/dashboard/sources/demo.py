"""Beispieldaten, damit man Layout und Modi ohne Zugangsdaten testen kann."""
from __future__ import annotations

import datetime as dt

from ..model import Holiday, Lesson, Monitor, SchoolData, Weather

_SLOTS = [((7, 45), (8, 30)), ((8, 30), (9, 15)), ((9, 35), (10, 20)), ((10, 20), (11, 5)),
          ((11, 20), (12, 5)), ((12, 5), (12, 50)), ((13, 40), (14, 25))]

_WEEK = {
    0: [("D", "Deutsch", "Kp", "R104", ""), ("D", "Deutsch", "Kp", "R104", ""),
        ("M", "Mathe", "Sr", "R201", "KA"), ("M", "Mathe", "Sr", "R201", "KA"),
        ("E", "Englisch", "Ha", "R110", "AUSFALL"), ("Ph", "Physik", "Mü", "R305", "VERTRETUNG"),
        ("Inf", "Informatik", "Rl", "R012", "RAUM")],
    1: [("Sp", "Sport", "Bk", "Halle", ""), ("Sp", "Sport", "Bk", "Halle", ""), ("Bio", "Biologie", "Wa", "R302", ""),
        ("G", "Geschichte", "Ft", "R108", ""), ("Ch", "Chemie", "Lo", "R306", "")],
    2: [("M", "Mathe", "Sr", "R201", ""), ("E", "Englisch", "Ha", "R110", ""), ("Wi", "Wirtschaft", "Ze", "R105", ""),
        ("Wi", "Wirtschaft", "Ze", "R105", ""), ("D", "Deutsch", "Kp", "R104", ""), ("Mu", "Musik", "Ar", "R020", "")],
    3: [("Ph", "Physik", "Gr", "R305", ""), ("Ph", "Physik", "Gr", "R305", ""), ("F", "Französisch", "Ld", "R111", ""),
        ("M", "Mathe", "Sr", "R201", ""), ("Inf", "Informatik", "Rl", "R012", ""), ("Inf", "Informatik", "Rl", "R012", "")],
    4: [("E", "Englisch", "Ha", "R110", ""), ("Bio", "Biologie", "Wa", "R302", "KA"), ("Bio", "Biologie", "Wa", "R302", "KA"),
        ("Rel", "Religion", "Ma", "R109", ""), ("BK", "Kunst", "Sb", "R021", "")],
}


def school(today: dt.date, days: int = 14) -> SchoolData:
    lessons = []
    for i in range(days + 1):
        d = today + dt.timedelta(days=i)
        for n, (s, e) in enumerate(_SLOTS, start=1):
            plan = _WEEK.get(d.weekday(), [])
            if n > len(plan):
                break
            short, long_, te, ro, st = plan[n - 1]
            lessons.append(Lesson(
                start=dt.datetime.combine(d, dt.time(*s)), end=dt.datetime.combine(d, dt.time(*e)), num=n,
                subject=short, subject_long=long_,
                teacher="Mü" if st == "VERTRETUNG" else te, room=ro, status=st,
                was={"VERTRETUNG": te, "RAUM": "R210"}.get(st, ""),
            ))
    xmas = dt.date(today.year, 12, 23)
    return SchoolData(lessons=lessons, holidays=[Holiday("Weihnachtsferien", xmas, dt.date(today.year + 1, 1, 6))])


def weather() -> Weather:
    return Weather(temp=3.4, t_max=6.1, t_min=0.8, rain_prob=20, kind="partly", text="Teils bewölkt")


def monitors(now: dt.datetime) -> list[Monitor]:
    return [
        Monitor("mast.rbg-l.de", up=False, paused=False, uptime=99.40, down_since=now - dt.timedelta(minutes=14)),
        Monitor("infra-max.de", True, False, 99.98), Monitor("quest.infra-max.de", True, False, 100.0),
        Monitor("lebkuchen.infra-max.de", True, False, 100.0), Monitor("Pangolin", True, False, 99.91),
        Monitor("Home Assistant", True, False, 99.70),
    ]


def media_state() -> dict:
    """Beispiel-Titel mit erzeugtem Cover (wie es die Android-App schicken würde)."""
    import base64
    import io

    from PIL import Image, ImageDraw

    img = Image.new("RGB", (128, 128), (30, 60, 120))
    d = ImageDraw.Draw(img)
    for i in range(0, 128, 8):
        d.ellipse([64 - i // 2 - 20, 64 - i // 2 - 20, 64 + i // 2 + 20, 64 + i // 2 + 20],
                  outline=(200 - i, 140 + i // 2, 90 + i))
    d.ellipse([44, 44, 84, 84], fill=(240, 220, 170))
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return {"app": "Spotify", "title": "Nachts auf der Autobahn (Radio Edit)", "artist": "Die Demo-Band",
            "album": "Beispielalbum", "state": "playing", "position_ms": 83_000, "duration_ms": 225_000,
            "volume": 45, "art_id": "demo", "art": base64.b64encode(buf.getvalue()).decode()}


def events(today: dt.date) -> list:
    from ..model import Event
    at = lambda h, m: dt.datetime.combine(today, dt.time(h, m))  # noqa: E731
    return [
        Event("demo-1", "Vokabeln Französisch", at(11, 0), at(11, 30)),
        Event("demo-2", "Chemie Übungen und Wiederholung", at(12, 0), at(12, 30)),
        Event("demo-3", "Weihnachtsmarkt", at(17, 0), at(21, 0), location="Marktplatz Langenau"),
    ]
