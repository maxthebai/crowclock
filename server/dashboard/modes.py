"""Welche Ansicht gerade dran ist: morning (Stundenplan), school (Jetzt & Danach), free (große Uhr)."""
from __future__ import annotations

import datetime as dt
from dataclasses import dataclass

from .model import Holiday, Lesson, SchoolData

WEEKDAYS = ["Montag", "Dienstag", "Mittwoch", "Donnerstag", "Freitag", "Samstag", "Sonntag"]
WD_SHORT = ["Mo", "Di", "Mi", "Do", "Fr", "Sa", "So"]
MONTHS = ["Januar", "Februar", "März", "April", "Mai", "Juni", "Juli", "August",
          "September", "Oktober", "November", "Dezember"]


@dataclass
class State:
    mode: str                       # morning | school | free
    today: list[Lesson]             # alle Stunden heute (auch Ausfälle)
    reason: str = ""                # free: WOCHENENDE | <Ferienname> | SCHULSCHLUSS | FREI
    holiday: Holiday | None = None
    next_day: dt.date | None = None  # nächster Schultag
    next_first: Lesson | None = None


def _held(lessons: list[Lesson]) -> list[Lesson]:
    return [l for l in lessons if not l.cancelled]


def next_school_day(data: SchoolData, after: dt.date) -> tuple[dt.date | None, Lesson | None]:
    days = sorted({l.start.date() for l in _held(data.lessons) if l.start.date() > after})
    if days:
        first = min(_held(data.on(days[0])), key=lambda l: l.start)
        return days[0], first
    # außerhalb des geladenen Zeitraums: Tag nach Ferienende (Wochenende überspringen)
    h = next((h for h in data.holidays if h.start <= after + dt.timedelta(days=1) <= h.end or h.start > after), None)
    if h:
        d = h.end + dt.timedelta(days=1)
        while d.weekday() >= 5:
            d += dt.timedelta(days=1)
        return d, None
    return None, None


def decide(data: SchoolData | None, now: dt.datetime, morning_from: dt.time) -> State:
    today = now.date()
    if data is None:
        return State("free", [], reason="FREI")
    lessons = sorted(data.on(today), key=lambda l: l.start)
    held = _held(lessons)
    nd, nf = next_school_day(data, today)
    holiday = data.holiday_on(today)
    base = dict(today=lessons, next_day=nd, next_first=nf)

    if today.weekday() >= 5 and not held:
        return State("free", reason="WOCHENENDE", holiday=holiday, **base)
    if holiday and not held:
        return State("free", reason=holiday.name.upper(), holiday=holiday, **base)
    if not held:
        return State("free", reason="FREI", **base)

    first, last = held[0].start, max(l.end for l in held)
    if now >= last:
        return State("free", reason="SCHULSCHLUSS", **base)
    if now >= first:
        return State("school", **base)
    if now.time() >= morning_from:
        return State("morning", **base)
    return State("free", reason="GLEICH SCHULE", **base)


def now_and_next(lessons: list[Lesson], now: dt.datetime) -> tuple[Lesson | None, Lesson | None]:
    held = _held(lessons)
    cur = next((l for l in held if l.start <= now < l.end), None)
    ref = cur.end if cur else now
    nxt = next((l for l in held if l.start >= ref and l is not cur), None)
    return cur, nxt


def date_long(d: dt.date) -> str:
    return f"{WEEKDAYS[d.weekday()]}, {d.day}. {MONTHS[d.month - 1]}"


def date_short(d: dt.date) -> str:
    return f"{WD_SHORT[d.weekday()]} {d.day:02d}.{d.month:02d}."
