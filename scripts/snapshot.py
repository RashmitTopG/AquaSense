#!/usr/bin/env python3
"""Day-one demo: live USGS readings + Open-Meteo weather for one site, run through the starter rules.

    python3 scripts/snapshot.py                    # Potomac River at Little Falls (USGS-01646500)
    python3 scripts/snapshot.py USGS-04193500      # Maumee River at Waterville, OH (Lake Erie basin)
    python3 scripts/snapshot.py --json             # machine-readable output

Stdlib only, no keys needed.
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from aquasense.fetchers import open_meteo, usgs  # noqa: E402
from aquasense.rules.engine import evaluate_all, load_rules  # noqa: E402

LEVEL_ICON = {"high": "🔴", "elevated": "🟠", "low": "🟢", "unknown": "⚪"}


def build_facts(latest: list[dict], weather: dict, max_age_hours: float) -> tuple[dict, list[dict]]:
    """Current facts: fresh sensor values plus rain over the past 48 h and today's weather."""
    facts: dict = {}
    stale = []
    for r in latest:
        if r["name"] not in usgs.PARAMETERS.values():
            continue
        if r["age_hours"] <= max_age_hours:
            facts[r["name"]] = r["value"]
        else:
            stale.append(r)

    # Open-Meteo hourly times are in the site's local time; compare against local "now".
    offset = timedelta(seconds=weather.get("utc_offset_seconds", 0))
    now_local = (datetime.now(timezone.utc) + offset).replace(tzinfo=None)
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
    return facts, stale


def build_outlook(weather: dict) -> list[dict]:
    """Weather-only rule evaluation for each forecast day (the 'risk outlook', no ML)."""
    daily = weather["daily"]
    offset = timedelta(seconds=weather.get("utc_offset_seconds", 0))
    today = (datetime.now(timezone.utc) + offset).date().isoformat()
    rules = load_rules()
    out = []
    for i, day in enumerate(daily["time"]):
        if day <= today or i == 0:
            continue
        rain = (daily["precipitation_sum"][i] or 0) + (daily["precipitation_sum"][i - 1] or 0)
        facts = {"rain_48h_mm": round(rain, 1), "air_tmax_c": daily["temperature_2m_max"][i],
                 "wind_max_kmh": daily["wind_speed_10m_max"][i]}
        results = [r for r in evaluate_all(facts, rules) if r["level"] != "unknown"]
        out.append({"date": day, "facts": facts, "results": results})
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("site", nargs="?", default="USGS-01646500", help="USGS monitoring location id")
    ap.add_argument("--max-age-hours", type=float, default=6, help="ignore sensor values older than this")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    site = usgs.fetch_site(args.site)
    latest = usgs.fetch_latest(args.site)
    weather = open_meteo.fetch_weather(site["lat"], site["lon"])
    facts, stale = build_facts(latest, weather, args.max_age_hours)
    now = evaluate_all(facts)
    outlook = build_outlook(weather)

    if args.json:
        print(json.dumps({"site": site, "latest": latest, "facts": facts, "now": now, "outlook": outlook}, indent=2))
        return 0

    print(f"\n{site['name']}  ({site['id']}, {site['lat']:.4f}, {site['lon']:.4f}, {site['state']})\n")
    print("Latest sensor readings")
    for r in sorted(latest, key=lambda r: r["age_hours"]):
        flag = "" if r["age_hours"] <= args.max_age_hours else f"   ⚠ stale ({r['time'][:10]}), ignored"
        print(f"  {r['name']:<18} {r['value']:>10g} {r['unit'] or '':<8} {r['age_hours']:>9.1f} h ago{flag}")
    print(f"\nWeather: rain past 48 h {facts.get('rain_48h_mm')} mm · today max {facts.get('air_tmax_c')} °C"
          f" · wind max {facts.get('wind_max_kmh')} km/h")

    print("\nRisk now")
    for r in now:
        why = "; ".join(r["because"]) or "no threshold crossed"
        miss = f"  (no data: {', '.join(r['missing'])})" if r["missing"] else ""
        print(f"  {LEVEL_ICON[r['level']]} {r['title']:<36} {r['level']:<9} {why}{miss}")

    print("\nRisk outlook (weather-only rules on the forecast)")
    for day in outlook:
        cells = " ".join(f"{LEVEL_ICON[r['level']]}{r['id']}" for r in day["results"])
        f = day["facts"]
        print(f"  {day['date']}  rain48h {f['rain_48h_mm']:>5} mm  tmax {f['air_tmax_c']:>5} °C   {cells}")
    print("\nSources: api.waterdata.usgs.gov (USGS), api.open-meteo.com (Open-Meteo). Thresholds are placeholders.\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
