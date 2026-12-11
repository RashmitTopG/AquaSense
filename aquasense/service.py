"""Build a site snapshot: fetch every source, derive facts, run the rules, score activities.

Shared by the CLI (scripts/snapshot.py), the API and the scheduler, so all three always agree.

Two kinds of site:
- USGS-<number>: a US monitoring location with live sensors. Required sources (USGS, Open-Meteo) raise on failure;
  optional ones (NWS alerts, NWPS flood gauge, EPA CyAN) are reported as errors in `sources` and the rest still works.
- GEO-<lat>_<lon>: any river point in the world ("global mode"). No sensors: weather from Open-Meteo and MODELLED
  river flow from GloFAS, judged against that river cell's own 10-year record.
"""
from __future__ import annotations

import json
import math
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path

from . import field, oxygen
from .db import field_store
from .fetchers import cyan, geocode, glofas, nwps, nws, open_meteo, sentinel2, usgs
from .http import build_url
from .rules.engine import evaluate_all, load_activities, load_rules
from .rules.scoring import score_all

MAX_AGE_HOURS = 6        # sensor readings older than this are shown but not used by the rules
CYAN_MAX_AGE_DAYS = 14   # satellite estimates older than this are shown but not used
# CyAN pixels are 300 m wide. On a river most of the pixel is land, which gives false "blooms" (the Potomac at
# Little Falls reads 300k-670k cells/mL every January). So only lakes, estuaries and coasts feed the rules.
CYAN_SITE_TYPES = ("LK", "ES", "OC")

_pool = ThreadPoolExecutor(max_workers=16, thread_name_prefix="fetch")


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _local_now(weather: dict) -> datetime:
    """Open-Meteo times are naive local times for the site; compare against local 'now'."""
    return (_now() + timedelta(seconds=weather.get("utc_offset_seconds", 0))).replace(tzinfo=None)


def _local_to_utc_iso(t: str, offset_s: int) -> str:
    return (datetime.fromisoformat(t) - timedelta(seconds=offset_s)).replace(tzinfo=timezone.utc).isoformat()


def pick_primary(latest: list[dict]) -> dict[str, dict]:
    """One reading per parameter name: the freshest (a site can have several series per parameter)."""
    best: dict[str, dict] = {}
    for r in latest:
        if r["name"] not in usgs.PARAMETERS.values():
            continue
        if r["name"] not in best or r["age_hours"] < best[r["name"]]["age_hours"]:
            best[r["name"]] = r
    return best


WEATHER_FACTS = ("rain_48h_mm", "air_tmax_c", "wind_max_kmh", "dry_days_before")
DRY_MM = 1.0             # a day with less rain than this counts as dry
DRY_BOUND_DAYS = 14      # the longest dry spell any rule asks about (first_flush)


def dry_days_before(dates: list[str], precip: list, i: int) -> int | None:
    """Consecutive dry days before the 48-h window that ends on day i (days i-1 and i).

    If the run of dry days reaches the start of the record, the true spell may be longer: return the count only if
    it already reaches DRY_BOUND_DAYS (enough for every rule), else None (unknown).
    """
    n = 0
    j = i - 2
    while j >= 0:
        p = precip[j]
        if p is None or p >= DRY_MM:
            return n if p is not None else (n if n >= DRY_BOUND_DAYS else None)
        n += 1
        j -= 1
    return n if n >= DRY_BOUND_DAYS else None


def build_facts(latest: list[dict], weather: dict, max_age_hours: float = MAX_AGE_HOURS) -> tuple[dict, list[dict]]:
    """Current facts: fresh sensor values plus rain over the past 48 h and today's weather.

    Returns (facts, stale) where stale lists the readings ignored for being too old.
    """
    facts: dict = {}
    primary = pick_primary(latest)
    for name, r in primary.items():
        if r["age_hours"] <= max_age_hours:
            facts[name] = r["value"]
    stale = [r for r in latest if r["name"] in usgs.PARAMETERS.values() and r["age_hours"] > max_age_hours]

    now_local = _local_now(weather)
    hourly = weather["hourly"]
    rain_48h = 0.0
    for t, p in zip(hourly["time"], hourly["precipitation"]):
        ts = datetime.fromisoformat(t)
        if now_local - timedelta(hours=48) < ts <= now_local and p is not None:
            rain_48h += p
    facts["rain_48h_mm"] = round(rain_48h, 1)

    daily = weather["daily"]
    today = now_local.date().isoformat()
    if today in daily["time"]:
        i = daily["time"].index(today)
        facts["air_tmax_c"] = daily["temperature_2m_max"][i]
        facts["wind_max_kmh"] = daily["wind_speed_10m_max"][i]
        dry = dry_days_before(daily["time"], daily["precipitation_sum"], i)
        if dry is not None:
            facts["dry_days_before"] = dry
    return facts, stale


def build_outlook(weather: dict, extra_by_day: dict[str, dict] | None = None, rules: list[dict] | None = None) -> list[dict]:
    """Rules applied to each forecast day: weather facts, plus per-day extras (NWPS stage forecast level for US
    gauges, modelled-flow percentiles in global mode)."""
    rules = load_rules() if rules is None else rules
    daily = weather["daily"]
    today = _local_now(weather).date().isoformat()
    out = []
    for i, day in enumerate(daily["time"]):
        if day <= today or i == 0:
            continue
        rain = (daily["precipitation_sum"][i] or 0) + (daily["precipitation_sum"][i - 1] or 0)
        facts = {"rain_48h_mm": round(rain, 1), "air_tmax_c": daily["temperature_2m_max"][i],
                 "wind_max_kmh": daily["wind_speed_10m_max"][i]}
        dry = dry_days_before(daily["time"], daily["precipitation_sum"], i)
        if dry is not None:
            facts["dry_days_before"] = dry
        if extra_by_day and day in extra_by_day:
            facts.update(extra_by_day[day])
        results = [r for r in evaluate_all(facts, rules) if r["level"] != "unknown"]
        out.append({"date": day, "facts": facts, "results": results})
    return out


def _optional(name: str, fn, *args):
    """Run an optional fetcher; return (value, source-status dict)."""
    try:
        value = fn(*args)
        return value, {"status": "ok" if value not in (None, []) else "none"}
    except Exception as err:  # noqa: BLE001 - one flaky API must not sink the page
        return None, {"status": "error", "error": f"{type(err).__name__}: {err}"[:300]}


GEO_ID = re.compile(r"^GEO-(-?\d{1,2}\.\d{1,3})_(-?\d{1,3}\.\d{1,3})$")
PRESETS_FILE = Path(__file__).with_name("global_sites.json")
# Rough boxes for USGS coverage (CONUS, Alaska, Hawaii, Puerto Rico): skip USGS queries elsewhere.
US_BOXES = [(-125.0, 24.0, -66.0, 50.0), (-170.0, 51.0, -129.0, 72.0), (-161.0, 18.5, -154.0, 22.5),
            (-68.0, 17.5, -65.0, 18.6)]


def in_us(lat: float, lon: float) -> bool:
    return any(w <= lon <= e and s <= lat <= n for w, s, e, n in US_BOXES)


def _box_overlaps_us(w: float, s: float, e: float, n: float) -> bool:
    return any(w <= be and e >= bw and s <= bn and n >= bs for bw, bs, be, bn in US_BOXES)


def presets() -> list[dict]:
    return json.loads(PRESETS_FILE.read_text())["sites"]


def geo_id(lat: float, lon: float) -> str:
    return f"GEO-{lat:.3f}_{lon:.3f}"


def resolve_site(site_id: str) -> dict:
    """Site metadata for any kind of id. Raises LookupError for an unknown or malformed id."""
    if site_id.startswith("FIELD-"):
        site = field_store.get_site(site_id)
        if not site:
            raise LookupError(f"unknown field site {site_id!r}")
        return site
    if site_id.startswith("USGS-"):
        return {**usgs.fetch_site(site_id), "kind": "sensors"}
    m = GEO_ID.match(site_id)
    if not m:
        raise LookupError(f"unknown site id {site_id!r}")
    lat, lon = float(m.group(1)), float(m.group(2))
    if not (-90 <= lat <= 90 and -180 <= lon <= 180):
        raise LookupError(f"coordinates out of range in {site_id!r}")
    preset = next((p for p in presets() if p["id"] == site_id), None)
    if preset:
        name, region, country = preset["name"], preset["region"], preset["country"]
    else:
        try:
            place = geocode.reverse(lat, lon)
        except Exception:  # noqa: BLE001 - a name is nice to have
            place = {}
        name = f"River near {place['place']}" if place.get("place") else f"River at {lat:.3f}, {lon:.3f}"
        region, country = place.get("region"), place.get("country")
    return {"id": site_id, "name": name, "lat": lat, "lon": lon, "state": region, "country": country,
            "huc": None, "site_type_code": "MODEL", "site_type": "River (modelled flow)", "kind": "model"}


def point_site(lat: float, lon: float) -> dict | None:
    """Snap a clicked/searched point onto the nearest modelled river. None if there is no river nearby."""
    for p in presets():  # clicking right on a featured site should open it, not a near-duplicate
        if abs(p["lat"] - lat) <= 0.03 and abs(p["lon"] - lon) <= 0.03:
            return {"id": p["id"], "lat": p["lat"], "lon": p["lon"], "moved_km": 0.0, "mean_m3s": p["mean_m3s"]}
    s = glofas.snap(lat, lon)
    if not s:
        return None
    return {"id": geo_id(s["lat"], s["lon"]), **s}


def build_snapshot(site_id: str, *, max_age_hours: float = MAX_AGE_HOURS) -> dict:
    if site_id.startswith("FIELD-"):
        return build_field_snapshot(site_id)
    if site_id.startswith("GEO-"):
        return build_geo_snapshot(site_id)
    return build_usgs_snapshot(site_id, max_age_hours=max_age_hours)


def build_usgs_snapshot(site_id: str, *, max_age_hours: float = MAX_AGE_HOURS) -> dict:
    fetched_at = _now().isoformat()
    site = {**usgs.fetch_site(site_id), "kind": "sensors"}
    usgs_number = site_id.split("-", 1)[-1]
    lat, lon = site["lat"], site["lon"]

    f_latest = _pool.submit(usgs.fetch_latest, site_id)
    f_weather = _pool.submit(open_meteo.fetch_weather, lat, lon)
    f_alerts = _pool.submit(_optional, "nws", nws.fetch_alerts, lat, lon)
    f_gauge = _pool.submit(_optional, "nwps", nwps.fetch_gauge, usgs_number)
    f_cyan = _pool.submit(_optional, "cyan", cyan.fetch_latest, lat, lon)

    latest = f_latest.result()
    weather = f_weather.result()
    alerts, s_alerts = f_alerts.result()
    gauge, s_gauge = f_gauge.result()
    cy, s_cyan = f_cyan.result()
    alerts = alerts or []
    offset = weather.get("utc_offset_seconds", 0)

    facts, stale = build_facts(latest, weather, max_age_hours)
    fact_sources = {k: "usgs" for k in facts}
    fact_sources.update({k: "open_meteo" for k in WEATHER_FACTS if k in facts})

    if s_alerts["status"] != "error":
        facts["nws_flood_alert"] = nws.flood_alert_level(alerts)
        fact_sources["nws_flood_alert"] = "nws"
    flood_by_day = {}
    if gauge:
        if gauge["observed"]["level"] is not None:
            facts["flood_stage_level"] = gauge["observed"]["level"]
            fact_sources["flood_stage_level"] = "nwps"
        flood_by_day = nwps.daily_forecast_levels(gauge, offset)
        if flood_by_day:
            facts["flood_forecast_level"] = max(flood_by_day.values())
            fact_sources["flood_forecast_level"] = "nwps"
    if cy:
        site_ok = (site.get("site_type_code") or "").startswith(CYAN_SITE_TYPES)
        cy["used"] = site_ok and cy["cells_ml"] is not None and cy["age_days"] <= CYAN_MAX_AGE_DAYS
        cy["note"] = (None if cy["used"] else
                      "not used: satellite estimates are unreliable on rivers (300 m pixels mix water and land)"
                      if not site_ok else f"not used: image older than {CYAN_MAX_AGE_DAYS} days")
        if cy["used"]:
            facts["cyan_cells_ml"] = cy["cells_ml"]
            fact_sources["cyan_cells_ml"] = "cyan"

    rules = load_rules()
    now = evaluate_all(facts, rules)
    outlook = build_outlook(weather, {d: {"flood_stage_level": lv} for d, lv in flood_by_day.items()}, rules)
    activities = score_all(load_activities(), now, facts)

    weather_out = _weather_for_ui(weather)

    readings = sorted(latest, key=lambda r: r["age_hours"])
    primary_ids = {id(r) for r in pick_primary(latest).values()}
    for r in readings:
        r["fresh"] = r["age_hours"] <= max_age_hours
        r["used"] = id(r) in primary_ids and r["fresh"]

    sources = {
        "usgs": {"title": "USGS Water Data (real-time sensors)", "status": "ok" if latest else "none",
                 "url": f"https://waterdata.usgs.gov/monitoring-location/{usgs_number}/"},
        "open_meteo": {"title": "Open-Meteo (weather + 7-day forecast)", "status": "ok",
                       "url": build_url(open_meteo.FORECAST_URL, {"latitude": lat, "longitude": lon})},
        "nws": {"title": "NWS active alerts", **s_alerts,
                "url": f"https://forecast.weather.gov/MapClick.php?lat={lat:.4f}&lon={lon:.4f}"},
        "nwps": {"title": "NOAA NWPS flood gauge", **s_gauge, "url": gauge["url"] if gauge else None},
        "cyan": {"title": "EPA CyAN satellite cyanobacteria", **s_cyan,
                 "url": "https://www.epa.gov/water-research/cyanobacteria-assessment-network-application-cyan-app"},
    }

    return {
        "site": site,
        "fetched_at": fetched_at,
        "max_age_hours": max_age_hours,
        "readings": readings,
        "stale_count": len(stale),
        "facts": facts,
        "fact_sources": fact_sources,
        "now": now,
        "outlook": outlook,
        "activities": activities,
        "alerts": alerts,
        "gauge": gauge,
        "cyan": cy,
        "kind": "sensors",
        "model": None,
        "weather": weather_out,
        "sources": sources,
    }


def _weather_for_ui(weather: dict) -> dict:
    """Weather series for the UI, in UTC so it lines up with river data on one chart."""
    offset = weather.get("utc_offset_seconds", 0)
    hourly = weather["hourly"]
    now_local = _local_now(weather)
    precip, precip_fc = [], []
    for t, p in zip(hourly["time"], hourly["precipitation"]):
        if p is None:
            continue
        (precip if datetime.fromisoformat(t) <= now_local else precip_fc).append(
            {"time": _local_to_utc_iso(t, offset), "mm": p})
    daily = weather["daily"]
    days = [{"date": d, "precip_mm": daily["precipitation_sum"][i], "tmax_c": daily["temperature_2m_max"][i],
             "wind_max_kmh": daily["wind_speed_10m_max"][i]} for i, d in enumerate(daily["time"])]
    return {"timezone": weather.get("timezone"), "utc_offset_seconds": offset, "days": days,
            "precip": precip, "precip_fc": precip_fc}


def flow_facts(m3s: float, day: str, climate: dict[str, float]) -> dict:
    """Percentile facts for one day's modelled discharge against the cell's own record."""
    out = {}
    pa = glofas.percentile_of(m3s, list(climate.values()))
    ps = glofas.percentile_of(m3s, glofas.season_sample(climate, day))
    if pa is not None:
        out["flow_pct_all"] = pa
    if ps is not None:
        out["flow_pct_season"] = ps
    return out


def build_geo_snapshot(site_id: str) -> dict:
    """Global mode: weather + modelled river flow for any river point. No sensors, so sensor rules show 'no data'."""
    fetched_at = _now().isoformat()
    site = resolve_site(site_id)
    lat, lon = site["lat"], site["lon"]
    us = in_us(lat, lon)

    f_weather = _pool.submit(open_meteo.fetch_weather, lat, lon, past_days=30)
    f_recent = _pool.submit(glofas.fetch_recent, lat, lon)
    f_climate = _pool.submit(_optional, "glofas_climate", glofas.fetch_climate, lat, lon)
    f_alerts = _pool.submit(_optional, "nws", nws.fetch_alerts, lat, lon) if us else None

    weather = f_weather.result()
    recent = f_recent.result()
    climate, s_climate = f_climate.result()
    climate = climate or {}
    alerts, s_alerts = f_alerts.result() if f_alerts else ([], {"status": "none"})
    alerts = alerts or []
    today = _local_now(weather).date().isoformat()

    facts, _ = build_facts([], weather)
    fact_sources = {k: "open_meteo" for k in WEATHER_FACTS if k in facts}
    if us and s_alerts["status"] != "error":
        facts["nws_flood_alert"] = nws.flood_alert_level(alerts)
        fact_sources["nws_flood_alert"] = "nws"

    past = [r for r in recent if r["date"] <= today]
    now_row = past[-1] if past else (recent[0] if recent else None)
    if now_row and climate:
        facts.update(flow_facts(now_row["m3s"], now_row["date"], climate))
        fact_sources.update({k: "glofas" for k in ("flow_pct_all", "flow_pct_season") if k in facts})
    extra = {r["date"]: flow_facts(r["m3s"], r["date"], climate) for r in recent if r["date"] > today and climate}

    rules = load_rules()
    now = evaluate_all(facts, rules)
    outlook = build_outlook(weather, extra, rules)
    activities = score_all(load_activities(), now, facts)

    season = glofas.season_sample(climate, today) if climate else []
    future = [r for r in recent if r["date"] > today]
    peak = max(future, key=lambda r: r["m3s"]) if future else None
    model = {
        "source": "GloFAS (Copernicus Emergency Management Service) via Open-Meteo Flood API",
        "unit": "m³/s",
        "today": now_row,
        "pct_all": facts.get("flow_pct_all"),
        "pct_season": facts.get("flow_pct_season"),
        "season_quantiles": glofas.quantiles(season, (10, 50, 90)) if season else {},
        "all_quantiles": glofas.quantiles(list(climate.values()), (50, 98, 99.5)) if climate else {},
        "record_years": glofas.CLIMATE_YEARS if climate else 0,
        "forecast_peak": peak,
        "series": recent,
        "cell": {"lat": lat, "lon": lon, "size_km": 5},
    }

    sources = {
        "glofas": {"title": "GloFAS river model (Open-Meteo Flood API)", "status": "ok" if recent else "none",
                   "url": "https://open-meteo.com/en/docs/flood-api"},
        "glofas_climate": {"title": "GloFAS 10-year record (for percentiles)", **s_climate,
                           "url": "https://open-meteo.com/en/docs/flood-api"},
        "open_meteo": {"title": "Open-Meteo (weather + 7-day forecast)", "status": "ok",
                       "url": build_url(open_meteo.FORECAST_URL, {"latitude": lat, "longitude": lon})},
    }
    if us:
        sources["nws"] = {"title": "NWS active alerts", **s_alerts,
                          "url": f"https://forecast.weather.gov/MapClick.php?lat={lat:.4f}&lon={lon:.4f}"}

    return {
        "site": site, "fetched_at": fetched_at, "max_age_hours": None, "kind": "model",
        "readings": [], "stale_count": 0, "facts": facts, "fact_sources": fact_sources,
        "now": now, "outlook": outlook, "activities": activities, "alerts": alerts,
        "gauge": None, "cyan": None, "model": model, "weather": _weather_for_ui(weather), "sources": sources,
    }


# ------------------------------------------------------------------ compact summaries (home page, map colours)
LEVEL_ORDER = ["unknown", "low", "elevated", "high"]


def flow_words(pct: float | None) -> str | None:
    """Plain words for a flow percentile against the same time of year."""
    if pct is None:
        return None
    if pct < 10:
        return "Much lower than usual"
    if pct < 25:
        return "Lower than usual"
    if pct <= 75:
        return "Usual for the season"
    if pct <= 90:
        return "Higher than usual"
    return "Much higher than usual"


def summarize(snap: dict, rules: list[dict] | None = None) -> dict:
    """What a list row or map dot needs, in plain words: today's level, the week's worst, flow and its trend,
    rain ahead and a 37-day sparkline. Built from a stored snapshot, so it costs no API calls."""
    rules = load_rules() if rules is None else rules
    skip = {r["id"] for r in rules if r.get("in_overall") is False}
    titles = {r["id"]: r["title"].split(" /")[0] for r in rules}
    now_level = worst_level(snap["now"], rules)
    hot_now = [r for r in snap["now"] if r["id"] not in skip and r["level"] in ("elevated", "high")]
    ahead = []  # (date, rule id, level) for rules that rise later this week
    seen = {r["id"] for r in hot_now}
    week_level = now_level
    for d in snap.get("outlook") or []:
        for r in d["results"]:
            if r["id"] in skip or r["level"] not in ("elevated", "high"):
                continue
            if LEVEL_ORDER.index(r["level"]) > LEVEL_ORDER.index(week_level):
                week_level = r["level"]
            if r["id"] not in seen:
                seen.add(r["id"])
                ahead.append({"date": d["date"], "rule": r["id"], "title": titles.get(r["id"], r["id"]), "level": r["level"]})
    days = (snap.get("weather") or {}).get("days") or []
    today = (snap.get("model") or {}).get("today", {}) or {}
    today_date = today.get("date") or (days[0]["date"] if days else None)
    rain_ahead = sum((d.get("precip_mm") or 0) for d in days if today_date and d["date"] > today_date)

    out = {
        "fetched_at": snap["fetched_at"], "kind": snap["kind"], "level": now_level, "week_level": week_level,
        "now_issues": [{"rule": r["id"], "title": titles.get(r["id"], r["id"]), "level": r["level"]} for r in hot_now],
        "ahead": ahead[:3], "rain_48h_mm": snap["facts"].get("rain_48h_mm"),
        "rain_next_7d_mm": round(rain_ahead, 1) if days else None,
    }
    m = snap.get("model")
    if m and m.get("today"):
        series = m.get("series") or []
        t = m["today"]["date"]
        past = [r for r in series if r["date"] <= t]
        spark = [r for r in series if r["date"] > (past[-31]["date"] if len(past) > 30 else "")]
        trend = None
        if len(past) >= 4 and past[-4]["m3s"]:
            change = (past[-1]["m3s"] - past[-4]["m3s"]) / past[-4]["m3s"]
            trend = "rising" if change > 0.15 else "falling" if change < -0.15 else "steady"
        sq = m.get("season_quantiles") or {}
        out["flow"] = {
            "m3s": m["today"]["m3s"], "pct_season": m.get("pct_season"), "words": flow_words(m.get("pct_season")),
            "normal": [sq.get("p10"), sq.get("p90")] if sq.get("p10") is not None else None, "trend": trend,
            "spark": [round(r["m3s"], 2) for r in spark], "spark_today": sum(1 for r in spark if r["date"] <= t) - 1,
        }
    return out


def worst_level(results: list[dict], rules: list[dict] | None = None) -> str:
    """The site's overall level: the worst rule, skipping rules marked "in_overall": false."""
    rules = load_rules() if rules is None else rules
    skip = {r["id"] for r in rules if r.get("in_overall") is False}
    order = ["unknown", "low", "elevated", "high"]
    return max((r["level"] for r in results if r["id"] not in skip), key=order.index, default="unknown")


def sites_in_bbox(west: float, south: float, east: float, north: float, *, max_tiles: int = 24) -> list[dict]:
    """USGS sites with recent continuous data in a bounding box, with names. Fetched in cached 1° tiles."""

    tiles = [(x, y) for x in range(math.floor(west), math.floor(east) + 1)
             for y in range(math.floor(south), math.floor(north) + 1)
             if _box_overlaps_us(x, y, x + 1, y + 1)]  # no USGS sites elsewhere: don't ask
    if len(tiles) > max_tiles:
        raise ValueError(f"area too large ({len(tiles)} tiles > {max_tiles}); zoom in")
    sites: dict[str, dict] = {}
    for tile_sites in _pool.map(lambda t: usgs.fetch_tile(*t), tiles):
        for s in tile_sites:
            # Skip sites with none of our parameters (mostly groundwater wells).
            if s["params"] and west <= s["lon"] <= east and south <= s["lat"] <= north:
                sites[s["id"]] = s
    names = usgs.fetch_names(list(sites)) if sites else {}
    out = []
    for s in sites.values():
        s["name"] = names.get(s["id"]) or s["id"]
        s["quality"] = bool(set(s["params"]) & usgs.QUALITY_PARAMS)
        out.append(s)
    return out


# ------------------------------------------------------------------ field sites (your own measurements)
FIELD_WEATHER_DAYS = 90  # rain history on a field site's chart: about one sampling season


def build_field_snapshot(site_id: str) -> dict:
    """A field site: live weather (+ modelled flow for rivers), plus the facts from samples taken in the last
    field.MAX_AGE_DAYS days, the CPCB class of those samples, and the sample history."""
    from .rules import cpcb

    fetched_at = _now().isoformat()
    site = resolve_site(site_id)
    lat, lon = site["lat"], site["lon"]
    has_model = site.get("model_lat") is not None
    f_weather = _pool.submit(open_meteo.fetch_weather, lat, lon, past_days=FIELD_WEATHER_DAYS)
    if has_model:
        f_recent = _pool.submit(_optional, "glofas", glofas.fetch_recent, site["model_lat"], site["model_lon"])
        f_climate = _pool.submit(_optional, "glofas_climate", glofas.fetch_climate, site["model_lat"], site["model_lon"])
    f_place = _pool.submit(_optional, "geocode", geocode.reverse, lat, lon)  # state for the oxygen model
    samples = field_store.samples(site_id)
    weather = f_weather.result()
    today = _local_now(weather).date().isoformat()

    facts, _ = build_facts([], weather)
    fact_sources = {k: "open_meteo" for k in WEATHER_FACTS if k in facts}
    sample_facts, origin = field.merge_recent(samples, _now())
    facts.update(sample_facts)
    fact_sources.update({k: "field" for k in sample_facts})

    model, extra, sources = None, {}, {}
    if has_model:
        recent, s_recent = f_recent.result()
        climate, s_climate = f_climate.result()
        recent, climate = recent or [], climate or {}
        past = [r for r in recent if r["date"] <= today]
        now_row = past[-1] if past else None
        if now_row and climate:
            facts.update(flow_facts(now_row["m3s"], now_row["date"], climate))
            fact_sources.update({k: "glofas" for k in ("flow_pct_all", "flow_pct_season") if k in facts})
        extra = {r["date"]: flow_facts(r["m3s"], r["date"], climate) for r in recent if r["date"] > today and climate}
        season = glofas.season_sample(climate, today) if climate else []
        future = [r for r in recent if r["date"] > today]
        model = {
            "source": "GloFAS (Copernicus Emergency Management Service) via Open-Meteo Flood API", "unit": "m³/s",
            "today": now_row, "pct_all": facts.get("flow_pct_all"), "pct_season": facts.get("flow_pct_season"),
            "season_quantiles": glofas.quantiles(season, (10, 50, 90)) if season else {},
            "all_quantiles": glofas.quantiles(list(climate.values()), (50, 98, 99.5)) if climate else {},
            "record_years": glofas.CLIMATE_YEARS if climate else 0,
            "forecast_peak": max(future, key=lambda r: r["m3s"]) if future else None,
            "series": recent, "cell": {"lat": site["model_lat"], "lon": site["model_lon"], "size_km": 5},
        }
        sources["glofas"] = {"title": "GloFAS river model (Open-Meteo Flood API)", **s_recent,
                             "url": "https://open-meteo.com/en/docs/flood-api"}
        sources["glofas_climate"] = {"title": "GloFAS 10-year record (for percentiles)", **s_climate,
                                     "url": "https://open-meteo.com/en/docs/flood-api"}

    rules = load_rules()
    now = evaluate_all(facts, rules)
    outlook = build_outlook(weather, extra, rules)
    activities = score_all(load_activities(), now, facts)

    for s in samples:  # small per-sample summaries for the history table
        measured = {**s["values"], **s["derived"]}
        s["cpcb_best"] = cpcb.classify(measured)["best_class"]
        s["season"] = field.india_season(datetime.fromisoformat(s["sampled_at"]).astimezone(field.DEFAULT_TZ).date())
    sources = {
        "field": {"title": f"Your field samples (last {field.MAX_AGE_DAYS} days feed the rules)",
                  "status": "ok" if sample_facts else "none", "url": None},
        "open_meteo": {"title": "Open-Meteo (weather + 7-day forecast)", "status": "ok",
                       "url": build_url(open_meteo.FORECAST_URL, {"latitude": lat, "longitude": lon})},
        **sources,
    }
    place, _ = f_place.result()
    river_text = f"{site['name']} {site.get('notes') or ''}" if site["water_body"] in field.FLOWING else None
    o2 = oxygen.from_field_samples(samples, _now(), river_text=river_text, state=(place or {}).get("region"))
    return {
        "site": site, "fetched_at": fetched_at, "max_age_hours": None, "kind": "field",
        "readings": [], "stale_count": 0, "facts": facts, "fact_sources": fact_sources,
        "now": now, "outlook": outlook, "activities": activities, "alerts": [],
        "gauge": None, "cyan": None, "model": model, "weather": _weather_for_ui(weather), "sources": sources,
        "field": {
            "samples": samples[-200:], "n_samples": len(samples), "recent_facts": sample_facts, "origin": origin,
            "cpcb": cpcb.classify(sample_facts) if sample_facts else None, "max_age_days": field.MAX_AGE_DAYS,
            "last_sampled": samples[-1]["sampled_at"] if samples else None,
            "oxygen": o2,
        },
    }


def create_field_site(data: dict) -> dict:
    name = str(data.get("name") or "").strip()
    if not 2 <= len(name) <= 120:
        raise field.FieldError("name must be 2-120 characters")
    try:
        lat, lon = float(data.get("lat")), float(data.get("lon"))
    except (TypeError, ValueError):
        raise field.FieldError("lat and lon must be numbers")
    if not (-90 <= lat <= 90 and -180 <= lon <= 180):
        raise field.FieldError("lat/lon out of range")
    water_body = str(data.get("water_body") or "other").strip().lower()
    if water_body not in field.WATER_BODIES:
        raise field.FieldError(f"water_body must be one of {', '.join(field.WATER_BODIES)}")
    if field_store.find_site_by_name(name):
        raise field.FieldError(f"a field site called {name!r} already exists")
    model = None
    if water_body in field.FLOWING:
        try:
            s = glofas.snap(lat, lon)
            if s and s["moved_km"] <= 10:
                model = s
        except Exception:  # noqa: BLE001 - modelled flow is a bonus, not a requirement
            model = None
    return field_store.create_site({
        "id": field_store.unique_id("FIELD-" + field.slugify(name)), "name": name, "lat": round(lat, 6),
        "lon": round(lon, 6), "water_body": water_body, "notes": str(data.get("notes") or "").strip()[:2000] or None,
        "model_lat": model["lat"] if model else None, "model_lon": model["lon"] if model else None,
    })


PHOTO_MAX_BYTES = 6 * 1024 * 1024
PHOTO_TYPES = ((b"\xff\xd8\xff", "jpg"), (b"\x89PNG\r\n\x1a\n", "png"))


def save_photo(sample_id: int, data: bytes) -> str:
    import secrets

    if len(data) > PHOTO_MAX_BYTES:
        raise field.FieldError("photo is larger than 6 MB")
    ext = next((e for magic, e in PHOTO_TYPES if data.startswith(magic)), None)
    if ext is None and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        ext = "webp"
    if ext is None:
        raise field.FieldError("photo must be a JPEG, PNG or WebP image")
    field.PHOTO_DIR.mkdir(parents=True, exist_ok=True)
    name = f"sample-{sample_id}-{secrets.token_hex(4)}.{ext}"
    (field.PHOTO_DIR / name).write_bytes(data)
    return name


def add_field_sample(site_id: str, data: dict, photo: bytes | None = None, *, with_context: bool = True) -> dict:
    site = resolve_site(site_id)
    if site.get("kind") != "field":
        raise field.FieldError("samples can only be added to field sites")
    t = field.parse_time(str(data.get("sampled_at") or ""))
    method = data.get("method") or "field_kit"
    if method not in field.METHODS:
        raise field.FieldError(f"method must be one of {', '.join(field.METHODS)}")
    values = field.clean_values(data.get("values") or {})
    if not values:
        raise field.FieldError("enter at least one measurement")
    sample = field_store.add_sample(site_id, {
        "sampled_at": t.isoformat(), "method": method, "kit": str(data.get("kit") or "").strip()[:200] or None,
        "observer": str(data.get("observer") or "").strip()[:120] or None, "values": values,
        "derived": field.derive(values), "notes": str(data.get("notes") or "").strip()[:2000] or None,
        "context": field.compute_context(site, t) if with_context else None,
    })
    if photo:
        try:
            name = save_photo(sample["id"], photo)
        except field.FieldError:
            field_store.delete_sample(sample["id"])
            raise
        field_store.set_photo(sample["id"], name)
        sample["photo"] = name
    return sample


def import_field_csv(text: str) -> dict:
    """Import a CSV of samples (see field.template_csv). Sites are matched by site_id or name, else created.
    Samples are stored at once; their weather/flow/satellite context is filled in afterwards (fill_missing_context)."""
    rows = field.parse_csv(text)
    created_sites, sample_ids = [], []
    for r in rows:
        s = r["site"]
        site = field_store.get_site(s["site_id"]) if s["site_id"] else field_store.find_site_by_name(s["site_name"])
        if s["site_id"] and not site:
            raise field.FieldError(f"line {r['line']}: unknown site_id {s['site_id']!r}")
        if not site:
            if not (s["lat"] and s["lon"]):
                raise field.FieldError(f"line {r['line']}: no field site called {s['site_name']!r}; "
                                       "add lat and lon to create it")
            try:
                site = create_field_site({"name": s["site_name"], "lat": s["lat"], "lon": s["lon"],
                                          "water_body": s["water_body"] or "other"})
            except field.FieldError as err:
                raise field.FieldError(f"line {r['line']}: {err}") from None
            created_sites.append(site["id"])
        sample = field_store.add_sample(site["id"], {**r["sample"], "values": r["values"],
                                                     "derived": field.derive(r["values"])})
        sample_ids.append(sample["id"])
    return {"imported": len(sample_ids), "sample_ids": sample_ids, "sites_created": created_sites}


_context_lock = __import__("threading").Lock()


def fill_missing_context(limit: int = 500) -> int:
    """Compute weather/flow/satellite context for samples that don't have it yet. Returns how many were filled."""
    if not _context_lock.acquire(blocking=False):
        return 0  # another thread is already on it
    try:
        n = 0
        sites: dict[str, dict] = {}
        for s in field_store.samples(missing_context=True)[:limit]:
            site = sites.get(s["site_id"]) or sites.setdefault(s["site_id"], field_store.get_site(s["site_id"]))
            field_store.set_context(s["id"], field.compute_context(site, datetime.fromisoformat(s["sampled_at"])))
            n += 1
        return n
    finally:
        _context_lock.release()


def field_overpasses(site_id: str) -> dict:
    site = resolve_site(site_id)
    return sentinel2.plan(site["lat"], site["lon"])
