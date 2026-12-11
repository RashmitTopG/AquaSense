"""NOAA National Water Prediction Service: flood stages and river stage forecasts. Docs: https://api.water.noaa.gov/nwps/v1/docs/

Gauges can be looked up by USGS site number, which is how we link a USGS sensor to its NWS forecast point.
"""
from __future__ import annotations

from datetime import datetime, timedelta

from ..http import get_json

BASE = "https://api.water.noaa.gov/nwps/v1/gauges"

# Flood categories as numbers, so the rules engine can compare them.
CATEGORY_LEVEL = {"no_flooding": 0, "action": 1, "minor": 2, "moderate": 3, "major": 4}
LEVEL_NAMES = ["action", "minor", "moderate", "major"]


def _valid(x) -> bool:
    return isinstance(x, (int, float)) and x > -999


def fetch_gauge(usgs_number: str) -> dict | None:
    """Flood stages, the current observation and the stage forecast for the NWPS gauge at a USGS site. None if there is none."""
    g = get_json(f"{BASE}/{usgs_number}", ttl=900, not_found_ok=True, timeout=15, retries=1)
    if not g:
        return None
    cats = {k: v.get("stage") for k, v in (g.get("flood", {}).get("categories") or {}).items()
            if _valid(v.get("stage"))}
    status = g.get("status") or {}
    obs = status.get("observed") or {}
    out = {
        "lid": g.get("lid"),
        "name": g.get("name"),
        "stage_unit": (g.get("flood") or {}).get("stageUnits") or "ft",
        "flood_stages": cats,
        "observed": {
            "stage": obs.get("primary") if _valid(obs.get("primary")) else None,
            "category": obs.get("floodCategory"),
            "level": CATEGORY_LEVEL.get(obs.get("floodCategory")),
            "time": obs.get("validTime"),
        },
        "forecast": [],
        "forecast_issued": None,
        "url": f"https://water.noaa.gov/gauges/{g.get('lid')}",
    }
    if (g.get("pedts") or {}).get("forecast"):
        # /stageflow/forecast answers in ~1 s; the combined /stageflow can take 40 s+.
        fc = get_json(f"{BASE}/{g['lid']}/stageflow/forecast", ttl=1800, not_found_ok=True,
                      timeout=15, retries=1) or {}
        out["forecast_issued"] = fc.get("issuedTime")
        out["forecast"] = [{"time": d["validTime"], "stage": d["primary"]}
                           for d in fc.get("data") or [] if _valid(d.get("primary"))]
    return out


def stage_level(stage: float | None, flood_stages: dict) -> int | None:
    """Map a stage to 0 (below action) .. 4 (major), using whichever thresholds the gauge defines."""
    if stage is None or not flood_stages:
        return None
    level = 0
    for i, name in enumerate(LEVEL_NAMES, start=1):
        t = flood_stages.get(name)
        if t is not None and stage >= t:
            level = i
    return level


def daily_forecast_levels(gauge: dict | None, utc_offset_seconds: int = 0) -> dict[str, int]:
    """{local date: flood level of the day's highest forecast stage}."""
    if not gauge or not gauge["forecast"]:
        return {}
    peak: dict[str, float] = {}
    for d in gauge["forecast"]:
        t = datetime.fromisoformat(d["time"].replace("Z", "+00:00")) + timedelta(seconds=utc_offset_seconds)
        day = t.date().isoformat()
        peak[day] = max(peak.get(day, d["stage"]), d["stage"])
    out = {}
    for day, stage in peak.items():
        lvl = stage_level(stage, gauge["flood_stages"])
        if lvl is not None:
            out[day] = lvl
    return out
