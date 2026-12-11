"""Schnelltests ohne Netzwerk:  python -m pytest tests   (oder  python tests/test_basic.py)"""
import datetime as dt
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))

from dashboard import modes, render
from dashboard.model import Data
from dashboard.sources import demo, untis, uptime

USER = {"userData": {"elemId": 42, "elemType": "STUDENT", "displayName": "Max"},
        "masterData": {
            "subjects": [{"id": 1, "name": "M", "longName": "Mathematik"}, {"id": 2, "name": "E", "longName": "Englisch"},
                         {"id": 3, "name": "Ph", "longName": "Physik"}],
            "teachers": [{"id": 10, "name": "Sr"}, {"id": 11, "name": "Mü"}, {"id": 12, "name": "Gr"}],
            "rooms": [{"id": 20, "name": "R201"}, {"id": 21, "name": "R305"}, {"id": 22, "name": "R012"}],
            "holidays": [{"id": 1, "name": "Weih", "longName": "Weihnachtsferien",
                          "startDate": "2026-12-23", "endDate": "2027-01-06"}],
            "timeGrid": {"days": [{"day": "MON", "units": [
                {"label": "1", "startTime": "T07:45", "endTime": "T08:30"},
                {"label": "2", "startTime": "T08:30", "endTime": "T09:15"},
                {"label": "3", "startTime": "T09:35", "endTime": "T10:20"}]}]}}}
TT = {"timetable": {"periods": [
    {"id": 1, "startDateTime": "2026-11-30T07:45Z", "endDateTime": "2026-11-30T08:30Z", "is": ["EXAM"],
     "elements": [{"type": "SUBJECT", "id": 1}, {"type": "TEACHER", "id": 10}, {"type": "ROOM", "id": 20}]},
    {"id": 2, "startDateTime": "2026-11-30T08:30Z", "endDateTime": "2026-11-30T09:15Z", "is": ["CANCELLED"],
     "elements": [{"type": "SUBJECT", "id": 2}]},
    {"id": 3, "startDateTime": "2026-11-30T09:35Z", "endDateTime": "2026-11-30T10:20Z", "is": ["SUBSTITUTION"],
     "elements": [{"type": "SUBJECT", "id": 3}, {"type": "TEACHER", "id": 11, "orgId": 12},
                  {"type": "ROOM", "id": 21}], "text": {"substitution": "Vertretung"}},
]}}


def test_untis_parse():
    s = untis.parse(USER, TT)
    assert [l.status for l in s.lessons] == ["KA", "AUSFALL", "VERTRETUNG"]
    assert [l.num for l in s.lessons] == [1, 2, 3]
    assert s.lessons[0].subject_long == "Mathematik" and s.lessons[0].room == "R201"
    assert s.lessons[2].teacher == "Mü" and s.lessons[2].was == "Gr"
    assert s.holiday_on(dt.date(2026, 12, 24)).name == "Weihnachtsferien"


def test_totp_rfc6238():
    import base64
    secret = base64.b32encode(b"12345678901234567890").decode()
    assert untis._totp(secret, 59_000) == 287082


def test_modes():
    s = demo.school(dt.date(2026, 11, 30))
    f = dt.time(5, 30)
    at = lambda t: modes.decide(s, dt.datetime.fromisoformat(t), f)
    assert at("2026-11-30T05:00").mode == "free" and at("2026-11-30T05:00").reason == "GLEICH SCHULE"
    assert at("2026-11-30T07:00").mode == "morning"
    assert at("2026-11-30T07:45").mode == "school"
    assert at("2026-11-30T14:25").mode == "free" and at("2026-11-30T14:25").reason == "SCHULSCHLUSS"
    assert at("2026-12-05T10:00").reason == "WOCHENENDE"
    cur, nxt = modes.now_and_next(s.on(dt.date(2026, 11, 30)), dt.datetime(2026, 11, 30, 10, 30))
    assert cur.num == 4 and nxt.num == 6  # 5. Stunde fällt aus -> wird übersprungen


def test_uptime_parse():
    payload = {"stat": "ok", "monitors": [
        {"friendly_name": "a", "status": 2, "custom_uptime_ratio": "99.900"},
        {"friendly_name": "b", "status": 9, "custom_uptime_ratio": "97.000",
         "logs": [{"type": 1, "datetime": 1764489600}]},
        {"friendly_name": "c", "status": 0}]}
    ms = uptime.parse(payload)
    assert ms[0].name == "b" and not ms[0].up and ms[0].down_since is not None
    assert ms[2].paused


def test_render_all_modes():
    d = Data(school=demo.school(dt.date(2026, 11, 30)), weather=demo.weather(),
             monitors=demo.monitors(dt.datetime(2026, 11, 30, 9)))
    for t, mode in [("2026-11-30T07:00", "morning"), ("2026-11-30T09:00", "school"), ("2026-11-30T18:00", "free")]:
        img, m, clock = render.render(d, dt.datetime.fromisoformat(t), {})
        assert m == mode and img.size == (792, 272) and len(render.pack(img)) == 26928
    # ohne Daten darf nichts abstürzen
    for mode in ("morning", "school", "free"):
        render.render(Data(errors={"untis": "x"}), dt.datetime(2026, 11, 30, 9), {}, force_mode=mode)


def test_media_hub():
    import time
    from dashboard.media import MediaHub
    hub = MediaHub({})
    assert hub.active() is None
    r = hub.update_state(demo.media_state())
    assert r["ok"] and not r["need_art"] and hub.cover("demo", 96).size == (96, 96)
    assert hub.update_state(dict(demo.media_state(), art=None))["need_art"] is False
    r = hub.update_state(dict(demo.media_state(), art=None, art_id="neu"))
    assert r["need_art"] is True
    hub.update_state(demo.media_state())
    assert hub.active().playing
    hub.control("play_pause")
    assert not hub.active().playing            # sofort als pausiert angezeigt
    hub.control("volume", 1); hub.control("volume", 2)
    cmds = hub.wait_commands(0)
    assert cmds == [{"action": "play_pause", "delta": 0}, {"action": "volume", "delta": 3}]
    t0 = time.time(); assert hub.wait_commands(0.2) == [] and time.time() - t0 >= 0.19
    assert hub.control("rm -rf")["ok"] is False
    hub.update_state({"state": "stopped"})
    assert hub.active() is None


def test_render_music():
    import time
    from dashboard.media import MediaHub
    hub = MediaHub({}); hub.update_state(demo.media_state()); m = hub.active()
    music = {"m": m, "pos": m.position_at(time.time()), "online": True, "cover": {s: hub.cover("demo", s) for s in (96, 76)}}
    d = Data(school=demo.school(dt.date(2026, 11, 30)), weather=demo.weather(), monitors=[])
    for t in ("2026-11-30T07:00", "2026-11-30T09:00", "2026-11-30T18:00"):
        img, _, _ = render.render(d, dt.datetime.fromisoformat(t), {}, music=music)
        assert img.size == (792, 272)
    render.render(d, dt.datetime(2026, 11, 30, 9), {"display": {"right_widget": "music"}}, music={"m": None, "online": False})


ICS = b"""BEGIN:VCALENDAR
VERSION:2.0
PRODID:test
BEGIN:VEVENT
UID:a1
DTSTART;TZID=Europe/Berlin:20261204T110000
DTEND;TZID=Europe/Berlin:20261204T113000
RRULE:FREQ=DAILY;COUNT=5
SUMMARY:Vokabeln Franz\u00f6sisch
END:VEVENT
BEGIN:VEVENT
UID:a2
DTSTART:20261205T120000Z
DTEND:20261205T130000Z
SUMMARY:Weihnachtsmarkt
LOCATION:Marktplatz
END:VEVENT
BEGIN:VEVENT
UID:a3
DTSTART;VALUE=DATE:20261205
DTEND;VALUE=DATE:20261206
SUMMARY:Ganzt\u00e4gig
END:VEVENT
END:VCALENDAR
"""


def test_calendar_and_reminders(tmp_path=None):
    import tempfile
    from zoneinfo import ZoneInfo
    from dashboard.reminders import Reminders, parse_days
    from dashboard.sources import calendar
    ev = calendar.parse(ICS, "Max", ZoneInfo("Europe/Berlin"), dt.date(2026, 12, 4), dt.date(2026, 12, 7))
    titles = [(e.title, e.start.strftime("%d %H:%M"), e.all_day) for e in ev]
    assert ("Weihnachtsmarkt", "05 13:00", False) in titles  # UTC -> Berlin
    assert sum(1 for t in titles if t[0].startswith("Vokabeln")) == 3  # 4., 5., 6. (Ende exklusiv)
    assert parse_days("Mo-Fr") == {0, 1, 2, 3, 4} and parse_days("Sa,So") == {5, 6} and len(parse_days("täglich")) == 7

    cfg = {"habits": [{"name": "Vokabeln lernen", "detail": "Phase6"}], "display": {"habits_free_day_from": "10:00"}}
    r = Reminders(cfg, state_dir=tempfile.mkdtemp())
    school = demo.school(dt.date(2026, 11, 30))
    at = lambda t: r.current(dt.datetime.fromisoformat(t), ev, school)  # noqa: E731
    assert at("2026-11-30T12:00") == []                         # Schultag, noch Unterricht
    assert [n.kind for n in at("2026-11-30T14:30")] == ["habit"]  # nach Schulschluss
    assert at("2026-12-05T09:00") == []                         # Samstag vor 10 Uhr
    sat = at("2026-12-05T10:56")
    assert [n.kind for n in sat] == ["event", "habit"] and sat[0].label == "TERMIN · IN 4 MIN"
    r.dismiss(sat[0].key)
    assert [n.kind for n in at("2026-12-05T11:01")] == ["habit"]
    r.dismiss(at("2026-12-05T11:01")[0].key)
    assert at("2026-12-05T11:02") == []
    assert [n.kind for n in at("2026-12-06T11:20")] == ["habit"]  # nächster Tag: Habit neu, Termin vorbei
    r2 = Reminders(cfg, state_dir=str(r.path.parent))            # gespeichert?
    assert at("2026-12-05T11:02") == [] and r2.current(dt.datetime(2026, 12, 5, 11, 2), ev, school) == []
    img, mode, _ = render.render(Data(), dt.datetime(2026, 12, 5, 10, 56), {}, notices=sat)
    assert mode == "notice" and img.size == (792, 272)


def test_oepl_tag_views():
    from dashboard import oepl
    from dashboard.model import Notice
    data = Data(school=demo.school(dt.date(2026, 11, 30)), weather=demo.weather())
    tag = {"mac": "0000028328493B17"}
    view = lambda t, n=None: oepl.render_tag(data, dt.datetime.fromisoformat(t), {}, tag, n)  # noqa: E731
    img, v = view("2026-11-30T07:00")
    assert v == "timetable" and img.size == (296, 128) and img.mode == "RGB"
    colors = {c for _, c in img.getcolors(1 << 16)}
    assert colors <= {(255, 255, 255), (0, 0, 0), (255, 0, 0)} and (255, 0, 0) in colors
    assert view("2026-11-30T09:00")[1] == "now"
    assert view("2026-11-30T15:00")[1] == "timetable"      # morgen ist Schule -> Plan für morgen
    assert view("2026-12-05T10:00")[1] == "weather"        # Samstag
    assert view("2026-11-30T09:00", [Notice("k", "habit", "Vokabeln lernen", "Phase6")])[1] == "notice"
    # gleiche Minute im Unterricht ohne Änderung -> gleiches Bild (keine unnötigen Updates)
    assert view("2026-11-30T09:00")[0].tobytes() == view("2026-11-30T09:01")[0].tobytes()


def test_oepl_upload_format():
    from dashboard import oepl
    assert oepl.norm_mac("00:00:02:83:28:49:3B:17") == "0000028328493B17"
    assert oepl.norm_mac("02c6a91fba37") == "000002C6A91FBA37"
    body, ctype = oepl.multipart({"mac": "AB", "dither": "0"}, "file", "x.png", b"PNGDATA")
    boundary = ctype.split("boundary=")[1]
    assert body.startswith(f"--{boundary}".encode()) and body.endswith(f"--{boundary}--\r\n".encode())
    assert b'name="mac"\r\n\r\nAB\r\n' in body and b'filename="x.png"' in body and b"PNGDATA" in body


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
