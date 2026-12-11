#!/usr/bin/env python3
"""Snapshot of one site in the terminal: live USGS readings, weather, flood gauge, alerts, satellite
bloom estimate, run through the rules. Same data as the web app (both use aquasense.service).

    python3 scripts/snapshot.py                    # Potomac River at Little Falls (USGS-01646500)
    python3 scripts/snapshot.py USGS-04193500      # Maumee River at Waterville, OH (Lake Erie basin)
    python3 scripts/snapshot.py --json             # machine-readable output

Stdlib only, no keys needed.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from aquasense import service  # noqa: E402

LEVEL_ICON = {"high": "🔴", "elevated": "🟠", "low": "🟢", "unknown": "⚪"}
VERDICT_ICON = {"good": "🟢", "caution": "🟠", "poor": "🔴", "avoid": "⛔", "limited": "⚪"}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("site", nargs="?", default="USGS-01646500",
                    help="USGS id (e.g. USGS-04193500) or a global-mode river cell (e.g. GEO-25.325_83.025, Ganga at Varanasi)")
    ap.add_argument("--max-age-hours", type=float, default=service.MAX_AGE_HOURS,
                    help="ignore sensor values older than this")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    snap = service.build_snapshot(args.site, max_age_hours=args.max_age_hours)

    if args.json:
        print(json.dumps(snap, indent=2))
        return 0

    site = snap["site"]
    where = ", ".join(x for x in (site.get("state"), site.get("country")) if x)
    print(f"\n{site['name']}  ({site['id']}, {site['lat']:.4f}, {site['lon']:.4f}, {where})\n")
    if snap["kind"] == "model":
        m = snap["model"]
        t, sq = m["today"], m["season_quantiles"]
        print("River flow (MODELLED by GloFAS, not measured)")
        if t:
            print(f"  today {t['m3s']:,.0f} m³/s · {m['pct_season']}th percentile for this time of year"
                  f" (normal {sq.get('p10', 0):,.0f}–{sq.get('p90', 0):,.0f}) · {m['pct_all']}th of all days")
        if m["forecast_peak"]:
            print(f"  7-day forecast peak {m['forecast_peak']['m3s']:,.0f} m³/s on {m['forecast_peak']['date']}")
    else:
        print("Latest sensor readings")
        width = max((len(r["name"]) for r in snap["readings"]), default=10) + 2
        for r in snap["readings"]:
            flag = "" if r["fresh"] else f"   ⚠ stale ({r['time'][:10]}), ignored"
            print(f"  {r['name']:<{width}} {r['value']:>10g} {r['unit'] or '':<10} {r['age_hours']:>9.1f} h ago{flag}")

    f = snap["facts"]
    print(f"\nWeather: rain past 48 h {f.get('rain_48h_mm')} mm · today max {f.get('air_tmax_c')} °C"
          f" · wind max {f.get('wind_max_kmh')} km/h")
    g = snap["gauge"]
    if g:
        stages = ", ".join(f"{k} {v:g}" for k, v in g["flood_stages"].items()) or "none defined"
        print(f"Flood gauge {g['lid']}: stage {g['observed']['stage']} {g['stage_unit']} "
              f"({g['observed']['category']}); flood stages: {stages}")
    c = snap["cyan"]
    if c:
        print(f"Satellite cyanobacteria (EPA CyAN): {c['cells_ml']:,.0f} cells/mL, image {c['time'][:10]}"
              f" ({c['age_days']:g} days old){'' if c['used'] else '; ' + c['note']}")
    for a in snap["alerts"]:
        print(f"NWS alert: {a['headline']}")

    print("\nRisk now")
    for r in snap["now"]:
        why = "; ".join(r["because"]) or "no threshold crossed"
        miss = f"  (no data: {', '.join(r['missing'])})" if r["missing"] and snap["kind"] == "sensors" else ""
        print(f"  {LEVEL_ICON[r['level']]} {r['title']:<36} {r['level']:<9} {why}{miss}")

    print("\nActivities (guidance only, see disclaimer)")
    for a in snap["activities"].values():
        score = "  —" if a["score"] is None else f"{a['score']:>3}"
        print(f"  {VERDICT_ICON[a['verdict']]} {a['title']:<8} {score}/100  {a['verdict']:<8} "
              f"{'; '.join(a['reasons']) or 'no penalties'}")

    print("\nRisk outlook (rules on the weather + river forecast)")
    for day in snap["outlook"]:
        cells = " ".join(f"{LEVEL_ICON[r['level']]}{r['id']}" for r in day["results"])
        f = day["facts"]
        print(f"  {day['date']}  rain48h {f['rain_48h_mm']:>5} mm  tmax {f['air_tmax_c']:>5} °C   {cells}")

    failed = [s["title"] for s in snap["sources"].values() if s["status"] == "error"]
    used = [s["title"].split(" (")[0] for s in snap["sources"].values() if s["status"] == "ok"]
    print(f"\nSources: {', '.join(used)}."
          + (f" Unavailable this time: {', '.join(failed)}." if failed else "")
          + " Thresholds are placeholders, not health guidance.\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
