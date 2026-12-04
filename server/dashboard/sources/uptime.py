"""UptimeRobot-Monitore (API v2 getMonitors, funktioniert mit dem Read-only-API-Key)."""
from __future__ import annotations

import datetime as dt
import json
import urllib.parse
import urllib.request

from ..model import Monitor

# status: 0 pausiert, 1 noch nicht geprüft, 2 online, 8 scheint offline, 9 offline


def parse(payload: dict, include: list[str] | None = None, rename: dict[str, str] | None = None,
          tz: dt.tzinfo | None = None) -> list[Monitor]:
    if payload.get("stat") != "ok":
        raise RuntimeError(f"UptimeRobot: {payload.get('error') or payload}")
    rename = rename or {}
    out = []
    for m in payload.get("monitors") or []:
        name = m.get("friendly_name") or m.get("url") or "?"
        if include and name not in include:
            continue
        status = int(m.get("status", 1))
        ratio = m.get("custom_uptime_ratio") or m.get("all_time_uptime_ratio")
        down_since = None
        if status in (8, 9):
            for log in m.get("logs") or []:
                if int(log.get("type", 0)) == 1:  # 1 = down
                    down_since = dt.datetime.fromtimestamp(int(log["datetime"]), tz).replace(tzinfo=None)
                    break
        out.append(Monitor(
            name=rename.get(name, name),
            up=status in (0, 1, 2),
            paused=status == 0,
            uptime=float(ratio) if ratio not in (None, "") else None,
            down_since=down_since,
        ))
    if include:  # Reihenfolge wie in der Konfiguration
        order = {rename.get(n, n): i for i, n in enumerate(include)}
        out.sort(key=lambda m: order.get(m.name, 999))
    # Ausgefallene immer nach oben
    out.sort(key=lambda m: m.up)
    return out


def fetch(cfg: dict, tz: dt.tzinfo | None = None) -> list[Monitor]:
    body = urllib.parse.urlencode({
        "api_key": cfg["api_key"], "format": "json",
        "custom_uptime_ratios": str(cfg.get("ratio_days", 30)),
        "logs": 1, "logs_limit": 1,
    }).encode()
    req = urllib.request.Request("https://api.uptimerobot.com/v2/getMonitors", body,
                                 {"Content-Type": "application/x-www-form-urlencoded",
                                  "Cache-Control": "no-cache", "User-Agent": "epaper-dashboard"})
    with urllib.request.urlopen(req, timeout=20) as r:
        payload = json.loads(r.read())
    return parse(payload, cfg.get("include") or None, cfg.get("rename") or None, tz)
