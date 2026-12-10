"""USGS Water Data OGC API (successor to waterservices.usgs.gov/nwis, which is being decommissioned).

Docs: https://api.waterdata.usgs.gov/docs/ogcapi/  ·  Works without a key; set USGS_API_KEY for higher limits.
"""
from __future__ import annotations

from datetime import datetime, timezone

from .. import config
from ..http import get_json

BASE = "https://api.waterdata.usgs.gov/ogcapi/v0/collections"

# Parameter codes we care about -> short names used by the rules engine.
PARAMETERS = {
    "00060": "discharge_cfs",
    "00065": "gage_height_ft",
    "00010": "water_temp_c",
    "00300": "do_mg_l",
    "00400": "ph",
    "00095": "spec_cond_us_cm",
    "63680": "turbidity_fnu",
    "99133": "nitrate_mg_l",
    "63160": "stream_level_navd88_ft",
    "32316": "chlorophyll_ug_l",       # in-situ chlorophyll fluorescence (fChl)
    "32315": "chlorophyll_rfu",
    "32319": "phycocyanin_ug_l",       # in-situ phycocyanin (fPC): cyanobacteria pigment, great bloom signal
    "32321": "phycocyanin_rfu",
}
# Note: a site can have several series for one code (e.g. sensors at different depths).
# The MVP keeps the last fresh one; v1 should key by time_series_id and pick a primary.


def _params(extra: dict) -> dict:
    return {"f": "json", "api_key": config.USGS_API_KEY, **extra}


def fetch_site(site_id: str) -> dict:
    """Name and coordinates for e.g. 'USGS-01646500'."""
    data = get_json(f"{BASE}/monitoring-locations/items/{site_id}", _params({}), ttl=86400)
    lon, lat = data["geometry"]["coordinates"][:2]
    props = data["properties"]
    return {"id": site_id, "name": props.get("monitoring_location_name"), "lat": lat, "lon": lon,
            "state": props.get("state_name"), "huc": props.get("hydrologic_unit_code")}


def fetch_latest(site_id: str) -> list[dict]:
    """Latest value of every continuous time series at a site, with its age in hours.

    'Latest' can be years old for discontinued sensors, so always check age_hours.
    """
    data = get_json(f"{BASE}/latest-continuous/items",
                    _params({"monitoring_location_id": site_id, "limit": 200}), ttl=600)
    now = datetime.now(timezone.utc)
    out = []
    for feat in data.get("features", []):
        p = feat["properties"]
        try:
            value = float(p["value"])
        except (TypeError, ValueError):
            continue
        t = datetime.fromisoformat(p["time"])
        out.append({
            "parameter_code": p["parameter_code"],
            "name": PARAMETERS.get(p["parameter_code"], p["parameter_code"]),
            "value": value,
            "unit": p.get("unit_of_measure"),
            "time": p["time"],
            "age_hours": round((now - t).total_seconds() / 3600, 1),
            "approval": p.get("approval_status"),
        })
    return out
