"""Welche großen Mitteilungen gerade anstehen: Termin-Erinnerungen und tägliche Habits.

- Termine: von `before_min` vor Beginn bis `after_min` nach Beginn, oder bis weggedrückt.
- Habits: an Schultagen erst nach der letzten Stunde, sonst ab `free_day_from`;
  bleiben, bis sie weggedrückt werden (jeden Tag neu).
Weggedrückt wird mit dem Drehschalter (Drücken). Der Zustand liegt in /data/state.json.
"""
from __future__ import annotations

import datetime as dt
import json
import logging
import os
import threading
from pathlib import Path

from .model import Event, Notice, SchoolData

log = logging.getLogger("dashboard")
DAYS = {"mo": 0, "di": 1, "mi": 2, "do": 3, "fr": 4, "sa": 5, "so": 6}


def parse_days(spec: str | list | None) -> set[int]:
    """"Mo-Fr", "Sa,So", "täglich" oder eine Liste -> Wochentage 0..6."""
    if not spec or str(spec).lower() in ("täglich", "taeglich", "jeden tag", "alle"):
        return set(range(7))
    parts = spec if isinstance(spec, list) else str(spec).replace(" ", "").split(",")
    out: set[int] = set()
    for part in parts:
        part = str(part).lower()
        if "-" in part:
            a, b = (DAYS[x[:2]] for x in part.split("-", 1))
            out |= set(range(a, b + 1)) if a <= b else set(range(a, 7)) | set(range(0, b + 1))
        elif part[:2] in DAYS:
            out.add(DAYS[part[:2]])
    return out or set(range(7))


def _hm(t: dt.datetime) -> str:
    return t.strftime("%H:%M")


class Reminders:
    def __init__(self, cfg: dict, state_dir: str | None = None):
        self.cfg = cfg
        self.lock = threading.Lock()
        d = state_dir or os.environ.get("CROWCLOCK_DATA", "/data")
        self.path = Path(d) / "state.json"
        self.dismissed: dict[str, str] = {}   # key -> Zeitpunkt
        try:
            self.dismissed = json.loads(self.path.read_text()).get("dismissed", {})
        except (OSError, ValueError):
            pass

    def _save(self):
        # nur die letzten Tage behalten
        cutoff = (dt.date.today() - dt.timedelta(days=3)).isoformat()
        self.dismissed = {k: v for k, v in self.dismissed.items() if v[:10] >= cutoff}
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.write_text(json.dumps({"dismissed": self.dismissed}))
        except OSError as e:
            log.debug("Zustand nicht gespeichert: %s", e)  # dann eben nur bis zum Neustart

    def dismiss(self, key: str):
        with self.lock:
            self.dismissed[key] = dt.datetime.now().isoformat(timespec="seconds")
            self._save()

    # ------------------------------------------------------------
    def current(self, now: dt.datetime, events: list[Event] | None, school: SchoolData | None) -> list[Notice]:
        out: list[Notice] = []
        rc = self.cfg.get("reminders", {})
        if rc.get("enabled", True) and events:
            before = dt.timedelta(minutes=float(rc.get("before_min", 5)))
            after = dt.timedelta(minutes=float(rc.get("after_min", 10)))
            skip = [w.lower() for w in rc.get("ignore", [])]
            for e in events:
                if e.all_day or any(w in e.title.lower() for w in skip):
                    continue
                if not (e.start - before <= now < min(e.start + after, max(e.end, e.start + dt.timedelta(minutes=1)))):
                    continue
                key = f"event:{e.uid}"
                if key in self.dismissed:
                    continue
                mins = int((e.start - now).total_seconds() // 60)
                when = f"in {mins} Min" if mins > 0 else "jetzt"
                sub = f"{_hm(e.start)}–{_hm(e.end)}" if e.end > e.start else _hm(e.start)
                if e.location:
                    sub += f" · {e.location}"
                out.append(Notice(key=key, kind="event", title=e.title, subtitle=sub,
                                  label=f"TERMIN · {when.upper()}"))

        today = now.date()
        held = [l for l in (school.on(today) if school else []) if not l.cancelled]
        school_end = max((l.end for l in held), default=None)
        free_from = dt.time.fromisoformat(self.cfg.get("display", {}).get("habits_free_day_from", "10:00"))
        for h in self.cfg.get("habits", []) or []:
            if not h.get("name") or today.weekday() not in parse_days(h.get("days")):
                continue
            start = school_end + dt.timedelta(minutes=float(h.get("after_school_min", 0))) if school_end \
                else dt.datetime.combine(today, dt.time.fromisoformat(h.get("from", free_from.isoformat())))
            if h.get("not_before"):
                start = max(start, dt.datetime.combine(today, dt.time.fromisoformat(h["not_before"])))
            if now < start:
                continue
            if h.get("until") and now.time() >= dt.time.fromisoformat(h["until"]):
                continue
            key = f"habit:{h['name']}:{today.isoformat()}"
            if key in self.dismissed:
                continue
            out.append(Notice(key=key, kind="habit", title=h["name"], subtitle=h.get("detail", ""),
                              label="HEUTE NOCH"))
        # Termine zuerst
        return out
