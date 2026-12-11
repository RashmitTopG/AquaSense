"""National Weather Service active alerts (US only, keyless, needs a User-Agent). Docs: https://www.weather.gov/documentation/services-web-api"""
from __future__ import annotations

from ..http import get_json

ALERTS_URL = "https://api.weather.gov/alerts/active"


def fetch_alerts(lat: float, lon: float) -> list[dict]:
    data = get_json(ALERTS_URL, {"point": f"{lat:.4f},{lon:.4f}", "status": "actual"},
                    ttl=600, headers={"Accept": "application/geo+json"}, timeout=15, retries=1)
    out = []
    for feat in (data or {}).get("features", []):
        p = feat["properties"]
        out.append({
            "event": p.get("event"),
            "severity": p.get("severity"),
            "urgency": p.get("urgency"),
            "headline": p.get("headline") or p.get("event"),
            "onset": p.get("onset") or p.get("effective"),
            "ends": p.get("ends") or p.get("expires"),
            "sender": p.get("senderName"),
            "url": p.get("@id") or feat.get("id"),
        })
    return out


def flood_alert_level(alerts: list[dict]) -> int:
    """2 = flood/flash-flood warning, 1 = flood watch/advisory/statement, 0 = none."""
    level = 0
    for a in alerts:
        ev = (a.get("event") or "").lower()
        if "flood" not in ev:
            continue
        level = max(level, 2 if "warning" in ev else 1)
    return level
