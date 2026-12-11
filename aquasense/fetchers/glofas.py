"""Modelled river discharge, worldwide: GloFAS via the Open-Meteo Flood API (keyless). Docs: https://open-meteo.com/en/docs/flood-api

These are MODEL values on a ~5 km grid (0.05°), not measurements. They are what we have for rivers with no public
real-time sensors (e.g. most of India). Two things matter:

- Snapping: a cell one step off the river reads ~0 m³/s (Ganga at Varanasi: 1,168 m³/s; the cell 5 km south: 0.09).
  So every point is snapped to the wettest cell nearby before use.
- Context: a raw m³/s number means little to most people, so we compare it with the cell's own 10-year record
  (overall, and for the same time of year).
"""
from __future__ import annotations

import math
from datetime import date, datetime, timedelta, timezone

from ..http import get_json

URL = "https://flood-api.open-meteo.com/v1/flood"
GRID = 0.05
MIN_RIVER_M3S = 5.0  # below this (yearly mean) we say "no river here" rather than show a desert trickle
CLIMATE_YEARS = 10
SEASON_WINDOW_DAYS = 15  # "same time of year" = within ±15 days of the calendar day


def _cell(v: float) -> float:
    """Centre of the 0.05° grid cell containing v (cells are centred on .025, .075, ...)."""
    return round(math.floor(v / GRID) * GRID + GRID / 2, 3)


def snap(lat: float, lon: float, radius_cells: int = 2) -> dict | None:
    """Move a point onto the modelled river: the NEAREST cell within ±radius_cells whose mean discharge over the past
    year is at least half that of the biggest river in the window. (Taking the wettest cell outright drags points
    downstream past confluences: Varanasi would jump 17 km to below the Gomti.)

    Returns {"lat", "lon", "mean_m3s", "moved_km"} or None if every nearby cell is dry (not on a modelled river).
    """
    c_lat, c_lon = _cell(lat), _cell(lon)
    cells = [(round(c_lat + i * GRID, 3), round(c_lon + j * GRID, 3))
             for i in range(-radius_cells, radius_cells + 1) for j in range(-radius_cells, radius_cells + 1)]
    end = date.today() - timedelta(days=1)
    data = get_json(URL, {
        "latitude": ",".join(str(a) for a, _ in cells),
        "longitude": ",".join(str(b) for _, b in cells),
        "daily": "river_discharge",
        "start_date": (end - timedelta(days=365)).isoformat(),
        "end_date": end.isoformat(),
    }, ttl=30 * 86400, timeout=40)
    results = data if isinstance(data, list) else [data]
    means = []
    for (a, b), r in zip(cells, results):
        vals = [v for v in (r.get("daily") or {}).get("river_discharge") or [] if v is not None]
        if vals:
            means.append((a, b, sum(vals) / len(vals)))
    if not means:
        return None
    biggest = max(m for _, _, m in means)
    if biggest < MIN_RIVER_M3S:
        return None
    a, b, m = min((x for x in means if x[2] >= 0.5 * biggest), key=lambda x: _km(lat, lon, x[0], x[1]))
    return {"lat": a, "lon": b, "mean_m3s": round(m, 2), "moved_km": round(_km(lat, lon, a, b), 1)}


def _km(lat1, lon1, lat2, lon2) -> float:
    p = math.pi / 180
    a = (math.sin((lat2 - lat1) * p / 2) ** 2
         + math.cos(lat1 * p) * math.cos(lat2 * p) * math.sin((lon2 - lon1) * p / 2) ** 2)
    return 12742 * math.asin(math.sqrt(a))


def fetch_recent(lat: float, lon: float, *, past_days: int = 30, forecast_days: int = 7) -> list[dict]:
    """Daily modelled discharge for the past `past_days` and the next `forecast_days` (ensemble median + spread)."""
    data = get_json(URL, {
        "latitude": lat, "longitude": lon,
        "daily": "river_discharge,river_discharge_median,river_discharge_p25,river_discharge_p75",
        "past_days": past_days, "forecast_days": forecast_days,
    }, ttl=3 * 3600)
    d = data["daily"]
    out = []
    for i, t in enumerate(d["time"]):
        q = d["river_discharge"][i]
        if q is None:
            continue
        out.append({"date": t, "m3s": q, "median": d["river_discharge_median"][i],
                    "p25": d["river_discharge_p25"][i], "p75": d["river_discharge_p75"][i]})
    return out


def fetch_climate(lat: float, lon: float) -> dict[str, float]:
    """{date: m3s} for the past CLIMATE_YEARS years. Cached for 30 days (the record barely changes)."""
    end = date.today() - timedelta(days=1)
    start = date(end.year - CLIMATE_YEARS, 1, 1)
    data = get_json(URL, {"latitude": lat, "longitude": lon, "daily": "river_discharge",
                          "start_date": start.isoformat(), "end_date": end.isoformat()}, ttl=30 * 86400, timeout=60)
    d = data["daily"]
    return {t: q for t, q in zip(d["time"], d["river_discharge"]) if q is not None}


def percentile_of(value: float, sample: list[float]) -> float | None:
    """Share of the sample below `value`, in percent (0-100)."""
    if not sample:
        return None
    below = sum(1 for v in sample if v < value)
    equal = sum(1 for v in sample if v == value)
    return round(100 * (below + 0.5 * equal) / len(sample), 1)


def season_sample(climate: dict[str, float], day: str) -> list[float]:
    """Climate values within ±SEASON_WINDOW_DAYS of the same calendar day, across all years (wraps at New Year)."""
    target = datetime.fromisoformat(day).timetuple().tm_yday
    out = []
    for t, q in climate.items():
        doy = datetime.fromisoformat(t).timetuple().tm_yday
        diff = abs(doy - target)
        if min(diff, 366 - diff) <= SEASON_WINDOW_DAYS:
            out.append(q)
    return out


def quantiles(sample: list[float], qs=(10, 50, 90, 98, 99.5)) -> dict[str, float]:
    s = sorted(sample)
    if not s:
        return {}
    return {f"p{q:g}": round(s[min(len(s) - 1, int(len(s) * q / 100))], 2) for q in qs}


def today_utc() -> str:
    return datetime.now(timezone.utc).date().isoformat()
