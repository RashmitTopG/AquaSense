"""Sentinel-2 scenes over a point, from Microsoft Planetary Computer's STAC API (keyless search).

Used to (1) record which satellite image matches each field sample (a "match-up"), and (2) suggest sampling days:
each Sentinel-2 satellite repeats its ground track every 10 days, so passes seen recently repeat 10 and 20 days later.
Docs: https://planetarycomputer.microsoft.com/docs/quickstarts/reading-stac/
"""
from __future__ import annotations

import copy
import functools
import json
import urllib.request
from datetime import date, datetime, timedelta, timezone

from .. import config

SEARCH_URL = "https://planetarycomputer.microsoft.com/api/stac/v1/search"
REPEAT_DAYS = 10  # one satellite's repeat cycle


def search(lat: float, lon: float, start: str, end: str, *, limit: int = 50) -> list[dict]:
    """Sentinel-2 L2A scenes covering (lat, lon) between two UTC dates (inclusive), oldest first.

    Cached in memory per (point, dates): a page view or a CSV import then costs one search per site and window.
    """
    return copy.deepcopy(_search(round(lat, 4), round(lon, 4), start, end, limit))


@functools.lru_cache(maxsize=512)
def _search(lat: float, lon: float, start: str, end: str, limit: int) -> list[dict]:
    body = {
        "collections": ["sentinel-2-l2a"],
        "intersects": {"type": "Point", "coordinates": [lon, lat]},
        "datetime": f"{start}T00:00:00Z/{end}T23:59:59Z",
        "limit": limit,
        "fields": {"include": ["id", "properties.datetime", "properties.eo:cloud_cover", "properties.platform",
                               "properties.s2:mgrs_tile"],
                   "exclude": ["assets", "links", "geometry", "bbox"]},
    }
    req = urllib.request.Request(SEARCH_URL, data=json.dumps(body).encode(), method="POST",
                                 headers={"Content-Type": "application/json", "Accept": "application/geo+json",
                                          "User-Agent": config.USER_AGENT})
    with urllib.request.urlopen(req, timeout=30) as resp:
        data = json.load(resp)
    out = []
    for f in data.get("features", []):
        p = f.get("properties", {})
        out.append({"id": f["id"], "datetime": p.get("datetime"), "cloud_pct": p.get("eo:cloud_cover"),
                    "platform": (p.get("platform") or "").lower(), "tile": p.get("s2:mgrs_tile")})
    out.sort(key=lambda s: s["datetime"] or "")
    return out


def matchup(lat: float, lon: float, sampled_at: datetime, window_days: int = 3) -> dict:
    """The scenes within ±window_days of a sample, and the closest one in time."""
    d = sampled_at.astimezone(timezone.utc).date()
    scenes = search(lat, lon, (d - timedelta(days=window_days)).isoformat(),
                    (d + timedelta(days=window_days)).isoformat())
    for s in scenes:
        t = datetime.fromisoformat(s["datetime"].replace("Z", "+00:00"))
        s["hours_from_sample"] = round((t - sampled_at).total_seconds() / 3600, 1)
    best = min(scenes, key=lambda s: abs(s["hours_from_sample"]), default=None)
    return {"window_days": window_days, "scenes": scenes, "closest": best}


def plan(lat: float, lon: float, *, lookback_days: int = 20, ahead_days: int = 21) -> dict:
    """Recent passes over the site, and estimated next passes (each recent pass + 10 and + 20 days).

    Estimates, not orbit predictions: ESA's acquisition plans are the authority. Cloud cover can't be known ahead.
    """
    today = date.today()
    recent = search(lat, lon, (today - timedelta(days=lookback_days)).isoformat(), today.isoformat())
    seen = {}
    for s in recent:
        d = datetime.fromisoformat(s["datetime"].replace("Z", "+00:00"))
        for k in range(1, 4):
            nxt = (d + timedelta(days=REPEAT_DAYS * k))
            if today < nxt.date() <= today + timedelta(days=ahead_days):
                key = nxt.date().isoformat()
                seen.setdefault(key, {"date": key, "utc_time": nxt.strftime("%H:%M"), "platforms": set()})
                seen[key]["platforms"].add(s["platform"])
    upcoming = [{**v, "platforms": sorted(v["platforms"])} for v in sorted(seen.values(), key=lambda v: v["date"])]
    return {"recent": recent, "upcoming": upcoming, "note": "Estimated from recent passes (10-day repeat per satellite)."}
