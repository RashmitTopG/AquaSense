# AquaSense (working name)

Water-quality context for rivers, lakes and beaches, built **only from free public APIs** and **transparent rules**. There's no ML and no hardware.

For any site it answers three questions: *what's the water like now, what's the risk over the next few days, and why?* It pulls together USGS real-time sensors, Open-Meteo/NWS weather, NOAA river forecasts, EPA satellite bloom data, pollution permits and land use.

> ⚠️ "AquaSense" is already the name of an aquaculture sensor paper (Arasu et al., 2024). Rename before publishing. See [docs/DESIGN.md](docs/DESIGN.md).

## Run it (day one, no keys, no installs)

Needs Python 3.10+. Uses the standard library only.

```bash
python3 scripts/snapshot.py                 # Potomac River at Little Falls, DC
python3 scripts/snapshot.py USGS-04193500   # Maumee River, OH (Lake Erie algal-bloom hotspot)
python3 scripts/snapshot.py --json
```

The script fetches the latest USGS sensor values (and flags stale ones), recent and forecast weather from Open-Meteo, and then runs the starter rules. It prints **risk now** and a **7-day risk outlook**, each with the reason it fired.

## Layout

```
aquasense/
  config.py          env + .env loading
  http.py            GET JSON with User-Agent, TTL disk cache, backoff on 429/5xx
  fetchers/          one module per API (open_meteo.py, usgs.py; more per docs/DESIGN.md §2)
  rules/             engine.py + starter_rules.json (placeholder thresholds)
  db/schema.sql      sites · observations · forecasts · rule_results · subscriptions
  api/               FastAPI app (next)
  scheduler/         periodic refresh jobs (next)
scripts/snapshot.py  day-one demo
web/                 map frontend (next)
docs/DESIGN.md       APIs, features, architecture, roadmap
data/                local cache + SQLite (git-ignored)
```

## Next steps

See the roadmap in [docs/DESIGN.md](docs/DESIGN.md#5-roadmap). In short: add the NWS alerts, NWPS and CyAN fetchers, store to SQLite, then build a FastAPI endpoint and a MapLibre page.

Copy `.env.example` to `.env` only when you add a source that needs a key (ATTAINS, AirNow, Copernicus, Earthdata).
