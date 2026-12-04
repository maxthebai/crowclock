"""WebUntis über die Untis-Mobile-Schnittstelle (jsonrpc_intern + TOTP aus dem App-Schlüssel).

Den Schlüssel gibt es in WebUntis unter Profil -> Freigaben -> "Zugriff über Untis Mobile".
Liefert Stunden mit Status (AUSFALL / KA / VERTRETUNG / RAUM / SONDER) und Ferien.
"""
from __future__ import annotations

import base64
import datetime as dt
import hashlib
import hmac
import json
import struct
import time
import urllib.request

from ..model import Holiday, Lesson, SchoolData


class UntisError(RuntimeError):
    pass


def _totp(secret: str, now_ms: int) -> int:
    key = base64.b32decode(secret.upper().replace(" ", "") + "=" * (-len(secret.replace(" ", "")) % 8))
    digest = hmac.new(key, struct.pack(">Q", now_ms // 30000), hashlib.sha1).digest()
    off = digest[19] & 0xF
    return (struct.unpack(">I", digest[off:off + 4])[0] & 0x7FFFFFFF) % 1_000_000


class UntisClient:
    def __init__(self, server: str, school: str, user: str, key: str, timeout: int = 20):
        self.url = f"https://{server}/WebUntis/jsonrpc_intern.do?school={school}"
        self.user = user
        self.key = key
        self.timeout = timeout

    def _auth(self) -> dict:
        now_ms = int(time.time() * 1000)
        return {"user": self.user, "otp": _totp(self.key, now_ms), "clientTime": now_ms}

    def call(self, method: str, params: dict):
        body = json.dumps({"id": "1", "method": method, "jsonrpc": "2.0",
                           "params": [dict(params, auth=self._auth())]}).encode()
        req = urllib.request.Request(self.url, body, {"Content-Type": "application/json",
                                                      "User-Agent": "epaper-dashboard"})
        with urllib.request.urlopen(req, timeout=self.timeout) as r:
            res = json.loads(r.read())
        if "error" in res:
            err = res["error"]
            raise UntisError(f"{method}: {err.get('message')} ({err.get('code')})")
        return res["result"]


def _local(s: str) -> dt.datetime:
    # Untis Mobile schickt z. B. "2026-11-30T07:45Z" – das ist Schulzeit (lokal), trotz "Z".
    return dt.datetime.strptime(s[:16], "%Y-%m-%dT%H:%M")


def _hhmm(s: str) -> dt.time:
    s = s.lstrip("T")
    return dt.time(int(s[:2]), int(s[3:5]))


def _status(p: dict, els: dict) -> str:
    states = set(p.get("is") or [])
    if "CANCELLED" in states:
        return "AUSFALL"
    if "EXAM" in states or p.get("exam"):
        return "KA"
    if any(e.get("orgId") for e in els.get("TEACHER", []) + els.get("SUBJECT", [])) or "SUBSTITUTION" in states:
        return "VERTRETUNG"
    if any(e.get("orgId") for e in els.get("ROOM", [])) or "ROOMSUBSTITUTION" in states:
        return "RAUM"
    if states & {"IRREGULAR", "ADDITIONAL", "EVENT"}:
        return "SONDER"
    return ""


def parse(user_data: dict, timetable: dict) -> SchoolData:
    """Macht aus getUserData2017 + getTimetable2017 unser Datenmodell (getrennt, damit es testbar ist)."""
    names: dict[tuple[str, int], tuple[str, str]] = {}
    grid: dict[str, list[tuple[dt.time, str]]] = {}
    holidays: list[Holiday] = []
    for md in (user_data.get("masterData") or {}, timetable.get("masterData") or {}):
        for kind, key in (("SUBJECT", "subjects"), ("TEACHER", "teachers"), ("ROOM", "rooms"), ("CLASS", "klassen")):
            for e in md.get(key) or []:
                short = e.get("name") or e.get("displayName") or str(e["id"])
                long_ = e.get("longName") or ""
                if kind == "TEACHER":
                    long_ = " ".join(filter(None, (e.get("firstName"), e.get("lastName")))) or long_
                names[(kind, e["id"])] = (short, long_ or short)
        tg = md.get("timeGrid") or {}
        for d in tg.get("days") or []:
            grid[d.get("day", "")] = [(_hhmm(u["startTime"]), str(u.get("label", ""))) for u in d.get("units") or []]
        for h in md.get("holidays") or []:
            try:
                holidays.append(Holiday(h.get("longName") or h.get("name") or "Ferien",
                                        dt.date.fromisoformat(h["startDate"][:10]),
                                        dt.date.fromisoformat(h["endDate"][:10])))
            except (KeyError, ValueError):
                pass

    days = ["MON", "TUE", "WED", "THU", "FRI", "SAT", "SUN"]
    lessons: list[Lesson] = []
    for p in (timetable.get("timetable") or {}).get("periods") or []:
        try:
            start, end = _local(p["startDateTime"]), _local(p["endDateTime"])
        except (KeyError, ValueError):
            continue
        els: dict[str, list[dict]] = {}
        for e in p.get("elements") or []:
            els.setdefault(e.get("type", ""), []).append(e)

        def nm(kind: str, long_: bool = False, orig: bool = False) -> str:
            out = []
            for e in els.get(kind, []):
                i = e.get("orgId") if orig else e.get("id")
                if i and (kind, i) in names:
                    out.append(names[(kind, i)][1 if long_ else 0])
            return ", ".join(out)

        num = None
        for t, label in grid.get(days[start.weekday()], []):
            if t == start.time():
                num = int(label) if label.isdigit() else None
                break
        text = p.get("text") or {}
        lessons.append(Lesson(
            start=start, end=end, num=num,
            subject=nm("SUBJECT"), subject_long=nm("SUBJECT", long_=True),
            teacher=nm("TEACHER"), room=nm("ROOM"),
            status=_status(p, els),
            was=", ".join(filter(None, (nm("TEACHER", orig=True), nm("SUBJECT", orig=True), nm("ROOM", orig=True)))),
            info=" | ".join(filter(None, (text.get("lesson"), text.get("substitution"), text.get("info")))),
        ))

    lessons.sort(key=lambda l: (l.start, l.subject))
    # Ohne Zeitraster: Stundennummer nach Reihenfolge der Startzeiten pro Tag
    by_day: dict[dt.date, list[dt.datetime]] = {}
    for l in lessons:
        by_day.setdefault(l.start.date(), [])
        if l.start not in by_day[l.start.date()]:
            by_day[l.start.date()].append(l.start)
    for l in lessons:
        if l.num is None:
            l.num = by_day[l.start.date()].index(l.start) + 1
    return SchoolData(lessons=lessons, holidays=holidays)


def fetch(cfg: dict, today: dt.date) -> SchoolData:
    c = UntisClient(cfg["server"], cfg["school"], cfg["user"], cfg["key"])
    user = c.call("getUserData2017", {"elementId": 0, "deviceOs": "AND", "deviceOsVersion": ""})
    me = user["userData"]
    days = int(cfg.get("days_ahead", 14))
    tt = c.call("getTimetable2017", {
        "id": me["elemId"], "type": me["elemType"],
        "startDate": today.isoformat(), "endDate": (today + dt.timedelta(days=days)).isoformat(),
        "masterDataTimestamp": 0, "timetableTimestamp": 0, "timetableTimestamps": [],
    })
    return parse(user, tt)
