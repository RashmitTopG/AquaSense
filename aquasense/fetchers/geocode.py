"""Place search and reverse geocoding via OpenStreetMap Nominatim (finds named lakes and rivers, not just towns).

Policy: identify yourself with a User-Agent and stay under 1 request/second. We only call it on a user action,
and cache answers for a day (search) or a month (reverse).
"""
from __future__ import annotations

import threading
import time

from ..http import get_json

SEARCH_URL = "https://nominatim.openstreetmap.org/search"
REVERSE_URL = "https://nominatim.openstreetmap.org/reverse"
_lock = threading.Lock()
_last = 0.0


def _throttle() -> None:
    global _last
    with _lock:
        wait = 1.0 - (time.time() - _last)
        if wait > 0:
            time.sleep(wait)
        _last = time.time()


def search(q: str, limit: int = 8) -> list[dict]:
    _throttle()
    rows = get_json(SEARCH_URL, {"q": q, "format": "jsonv2", "limit": limit, "addressdetails": 1}, ttl=86400) or []
    out = []
    for r in rows:
        bb = r.get("boundingbox")
        addr = r.get("address") or {}
        out.append({
            "name": r.get("display_name"),
            "short": r.get("name") or (r.get("display_name") or "").split(",")[0],
            "kind": r.get("type"),
            "country_code": (addr.get("country_code") or "").upper() or None,
            "lat": float(r["lat"]),
            "lon": float(r["lon"]),
            # Nominatim order is [south, north, west, east]; we return [west, south, east, north].
            "bbox": [float(bb[2]), float(bb[0]), float(bb[3]), float(bb[1])] if bb else None,
        })
    return out


def reverse(lat: float, lon: float) -> dict:
    """Nearest town/district and country for a point: {"place", "region", "country", "country_code"}."""
    _throttle()
    r = get_json(REVERSE_URL, {"lat": f"{lat:.3f}", "lon": f"{lon:.3f}", "format": "jsonv2", "zoom": 10,
                               "addressdetails": 1}, ttl=30 * 86400) or {}
    a = r.get("address") or {}
    place = (a.get("city") or a.get("town") or a.get("village") or a.get("county") or a.get("state_district")
             or a.get("municipality"))
    return {"place": place, "region": a.get("state") or a.get("region"), "country": a.get("country"),
            "country_code": (a.get("country_code") or "").upper() or None}
