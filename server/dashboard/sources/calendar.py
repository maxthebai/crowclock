"""Termine aus Google-Kalendern (die auch Notion Calendar anzeigt) über die geheime iCal-Adresse.

Google Calendar → Einstellungen → Kalender auswählen → "Privatadresse im iCal-Format".
"""
from __future__ import annotations

import datetime as dt
import urllib.error
import urllib.request
from zoneinfo import ZoneInfo

import icalendar
import recurring_ical_events

from ..model import Event


def parse(ics: bytes, name: str, tz: ZoneInfo, start: dt.date, end: dt.date) -> list[Event]:
    cal = icalendar.Calendar.from_ical(ics)
    out = []
    for ev in recurring_ical_events.of(cal).between(start, end):
        if str(ev.get("STATUS", "")).upper() == "CANCELLED":
            continue
        s, e = ev.get("DTSTART"), ev.get("DTEND")
        if s is None:
            continue
        s = s.dt
        e = e.dt if e is not None else s
        all_day = not isinstance(s, dt.datetime)
        if all_day:
            s = dt.datetime.combine(s, dt.time())
            e = dt.datetime.combine(e if not isinstance(e, dt.datetime) else e.date(), dt.time())
        else:
            if s.tzinfo:
                s = s.astimezone(tz).replace(tzinfo=None)
            if isinstance(e, dt.datetime) and e.tzinfo:
                e = e.astimezone(tz).replace(tzinfo=None)
            elif not isinstance(e, dt.datetime):
                e = dt.datetime.combine(e, dt.time())
        out.append(Event(
            uid=str(ev.get("UID", "")) + "@" + s.isoformat(),
            title=str(ev.get("SUMMARY", "")).strip() or "(ohne Titel)",
            start=s, end=e, all_day=all_day,
            location=str(ev.get("LOCATION", "") or "").strip(),
            calendar=name,
        ))
    out.sort(key=lambda e: e.start)
    return out


def fetch(cfg: dict, tz: ZoneInfo, today: dt.date) -> list[Event]:
    events: list[Event] = []
    errors = []
    for i, src in enumerate(cfg.get("ics") or []):
        url, name = (src, f"Kalender {i + 1}") if isinstance(src, str) else (src["url"], src.get("name", f"Kalender {i + 1}"))
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "crowclock"})
            with urllib.request.urlopen(req, timeout=20) as r:
                events += parse(r.read(), name, tz, today - dt.timedelta(days=1), today + dt.timedelta(days=3))
        except urllib.error.HTTPError as e:
            hint = {404: "Adresse falsch oder nicht die Privatadresse", 403: "kein Zugriff, Privatadresse nehmen"}
            errors.append(f"{name}: HTTP {e.code} ({hint.get(e.code, e.reason)})")
        except Exception as e:  # noqa: BLE001 – ein kaputter Kalender soll die anderen nicht stoppen
            errors.append(f"{name}: {type(e).__name__}: {e}"[:120])
    if errors and not events:
        raise RuntimeError(", ".join(errors))
    events.sort(key=lambda e: e.start)
    return events
