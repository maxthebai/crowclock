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


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
