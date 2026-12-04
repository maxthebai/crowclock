"""Wetter von Open-Meteo (kostenlos, kein API-Key)."""
from __future__ import annotations

import json
import urllib.parse
import urllib.request

from ..model import Weather

# WMO-Wettercodes -> (Symbol, Text)
_CODES = {
    0: ("sun", "Klar"), 1: ("sun", "Überwiegend klar"), 2: ("partly", "Teils bewölkt"), 3: ("cloud", "Bewölkt"),
    45: ("fog", "Nebel"), 48: ("fog", "Reifnebel"),
    51: ("drizzle", "Nieselregen"), 53: ("drizzle", "Nieselregen"), 55: ("drizzle", "Nieselregen"),
    56: ("drizzle", "Gefr. Niesel"), 57: ("drizzle", "Gefr. Niesel"),
    61: ("rain", "Leichter Regen"), 63: ("rain", "Regen"), 65: ("rain", "Starker Regen"),
    66: ("rain", "Gefr. Regen"), 67: ("rain", "Gefr. Regen"),
    71: ("snow", "Leichter Schnee"), 73: ("snow", "Schnee"), 75: ("snow", "Starker Schnee"), 77: ("snow", "Schneegriesel"),
    80: ("rain", "Schauer"), 81: ("rain", "Schauer"), 82: ("rain", "Starke Schauer"),
    85: ("snow", "Schneeschauer"), 86: ("snow", "Schneeschauer"),
    95: ("thunder", "Gewitter"), 96: ("thunder", "Gewitter"), 99: ("thunder", "Gewitter"),
}


def fetch(cfg: dict) -> Weather:
    q = urllib.parse.urlencode({
        "latitude": cfg["latitude"], "longitude": cfg["longitude"],
        "current": "temperature_2m,weather_code",
        "daily": "temperature_2m_max,temperature_2m_min,precipitation_probability_max",
        "timezone": cfg.get("timezone", "Europe/Berlin"), "forecast_days": 1,
    })
    req = urllib.request.Request(f"https://api.open-meteo.com/v1/forecast?{q}",
                                 headers={"User-Agent": "epaper-dashboard"})
    with urllib.request.urlopen(req, timeout=20) as r:
        d = json.loads(r.read())
    cur, day = d["current"], d["daily"]
    kind, text = _CODES.get(int(cur.get("weather_code", 3)), ("cloud", "Bewölkt"))
    return Weather(
        temp=float(cur["temperature_2m"]),
        t_max=float(day["temperature_2m_max"][0]),
        t_min=float(day["temperature_2m_min"][0]),
        rain_prob=int(day.get("precipitation_probability_max", [0])[0] or 0),
        kind=kind, text=text,
    )
