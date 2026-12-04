from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field


@dataclass
class Lesson:
    start: dt.datetime
    end: dt.datetime
    num: int | None
    subject: str          # Kürzel, z. B. "M"
    subject_long: str     # z. B. "Mathematik"
    teacher: str = ""
    room: str = ""
    status: str = ""      # "" | AUSFALL | KA | VERTRETUNG | RAUM | SONDER
    was: str = ""         # ursprünglich geplant (Lehrer/Fach/Raum)
    info: str = ""

    @property
    def cancelled(self) -> bool:
        return self.status == "AUSFALL"


@dataclass
class Holiday:
    name: str
    start: dt.date
    end: dt.date  # inklusive


@dataclass
class SchoolData:
    lessons: list[Lesson] = field(default_factory=list)
    holidays: list[Holiday] = field(default_factory=list)

    def on(self, day: dt.date) -> list[Lesson]:
        return [l for l in self.lessons if l.start.date() == day]

    def holiday_on(self, day: dt.date) -> Holiday | None:
        return next((h for h in self.holidays if h.start <= day <= h.end), None)


@dataclass
class Weather:
    temp: float
    t_max: float
    t_min: float
    rain_prob: int
    kind: str   # sun | partly | cloud | fog | drizzle | rain | snow | thunder
    text: str


@dataclass
class Monitor:
    name: str
    up: bool
    paused: bool
    uptime: float | None      # Prozent, 30 Tage
    down_since: dt.datetime | None = None


@dataclass
class Data:
    school: SchoolData | None = None
    weather: Weather | None = None
    monitors: list[Monitor] | None = None
    events: list["Event"] | None = None
    errors: dict[str, str] = field(default_factory=dict)


@dataclass
class Event:
    uid: str
    title: str
    start: dt.datetime
    end: dt.datetime
    all_day: bool = False
    location: str = ""
    calendar: str = ""


@dataclass
class Notice:
    """Große Mitteilung auf dem Display (Termin-Erinnerung oder Habit)."""
    key: str        # eindeutig, zum Wegdrücken
    kind: str       # "event" | "habit"
    title: str
    subtitle: str = ""
    label: str = ""
