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
            "state": props.get("state_name"), "huc": props.get("hydrologic_unit_code"),
            "site_type_code": props.get("site_type_code"), "site_type": props.get("site_type")}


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


# Parameters that say something about water *quality* (vs. just flow/level). Used to style map markers.
QUALITY_PARAMS = {"water_temp_c", "do_mg_l", "ph", "spec_cond_us_cm", "turbidity_fnu", "nitrate_mg_l",
                  "chlorophyll_ug_l", "chlorophyll_rfu", "phycocyanin_ug_l", "phycocyanin_rfu"}
CODE_BY_NAME = {v: k for k, v in PARAMETERS.items()}


def _since(hours: float, round_to_hours: int = 24) -> str:
    """An ISO start time rounded down, so the request URL (and its cache entry) is stable for a while."""
    t = datetime.now(timezone.utc).timestamp() - hours * 3600
    step = round_to_hours * 3600
    t = t - (t % step)
    return datetime.fromtimestamp(t, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def fetch_tile(lon0: int, lat0: int, *, recent_hours: float = 48) -> list[dict]:
    """Sites with any continuous reading in the last `recent_hours`, inside the 1°x1° tile at (lon0, lat0).

    Tiles keep the cache useful while the user pans the map.
    """
    data = get_json(f"{BASE}/latest-continuous/items", _params({
        "bbox": f"{lon0},{lat0},{lon0 + 1},{lat0 + 1}",
        "datetime": f"{_since(recent_hours)}/..",
        "properties": "monitoring_location_id,parameter_code,time",
        "limit": 10000,
    }), ttl=900)
    sites: dict[str, dict] = {}
    for feat in (data or {}).get("features", []):
        p = feat["properties"]
        geom = feat.get("geometry") or {}
        coords = geom.get("coordinates")
        if not coords:
            continue
        s = sites.setdefault(p["monitoring_location_id"], {
            "id": p["monitoring_location_id"], "lon": coords[0], "lat": coords[1], "params": set(), "last": p["time"]})
        name = PARAMETERS.get(p["parameter_code"])
        if name:
            s["params"].add(name)
        s["last"] = max(s["last"], p["time"])
    return [{**s, "params": sorted(s["params"])} for s in sites.values()]


def fetch_names(site_ids: list[str]) -> dict[str, str]:
    """Monitoring-location names for many ids (batched, cached for a day)."""
    names: dict[str, str] = {}
    ids = sorted(set(site_ids))
    for i in range(0, len(ids), 60):
        chunk = ids[i:i + 60]
        data = get_json(f"{BASE}/monitoring-locations/items", _params({
            "id": ",".join(chunk), "properties": "monitoring_location_name", "limit": len(chunk),
            "skipGeometry": "true"}), ttl=86400)
        for feat in (data or {}).get("features", []):
            names[feat["id"]] = feat["properties"].get("monitoring_location_name")
    return names


def fetch_history(site_id: str, parameter_code: str, *, days: int = 7) -> list[dict]:
    """Continuous values for one parameter over the past `days`, averaged to hourly points.

    A site can carry several series for one code (e.g. sensors at two depths); keep the one with the most data.
    """
    data = get_json(f"{BASE}/continuous/items", _params({
        "monitoring_location_id": site_id,
        "parameter_code": parameter_code,
        "datetime": f"{_since(days * 24, round_to_hours=1)}/..",
        "properties": "time,value,time_series_id",
        "skipGeometry": "true",
        "limit": 50000,
    }), ttl=900, timeout=60)
    by_series: dict[str, dict[str, list[float]]] = {}
    for feat in (data or {}).get("features", []):
        p = feat["properties"]
        try:
            v = float(p["value"])
        except (TypeError, ValueError):
            continue
        hour = p["time"][:13]  # 'YYYY-MM-DDTHH'
        by_series.setdefault(p.get("time_series_id") or "", {}).setdefault(hour, []).append(v)
    if not by_series:
        return []
    series = max(by_series.values(), key=len)
    return [{"time": f"{h}:00:00+00:00", "value": round(sum(vs) / len(vs), 3)} for h, vs in sorted(series.items())]
