# AquaSense (working name)

Water-quality context for rivers, lakes and beaches, built **only from free public APIs** and **transparent rules**, with no hardware. The core runs on rules; a separate dissolved-oxygen ML model trained on CPCB data lives in [colab_oxygen_model/](colab_oxygen_model/). What's in and out of scope: [docs/SCOPE.md](docs/SCOPE.md).

It works in two modes:
- **US (live sensors):** USGS real-time sensors, NOAA flood gauges, NWS alerts and EPA satellite bloom data.
- **Global mode (India and anywhere else):** modelled river flow from GloFAS (via the Open-Meteo Flood API), compared with that river's own 10-year record, plus weather. Every value is labeled as modelled. It includes 18 featured Indian rivers, and you can click any river on the map.
- **Field data (your own measurements):** add your sampling sites and enter test-kit, meter or lab results, or import a CSV. Each sample is joined to the rain before it, the modelled river flow and the nearest Sentinel-2 satellite pass. It is checked against the CPCB use classes (A–E) and bathing-water criteria, and feeds the rules for 7 days. See [docs/FIELD_PROTOCOL.md](docs/FIELD_PROTOCOL.md).

For any site it answers three questions: *what's the water like now, what's the risk over the next few days, and why?* It pulls together USGS real-time sensors, Open-Meteo/NWS weather, NOAA river forecasts, EPA satellite bloom data, pollution permits and land use.

> ⚠️ "AquaSense" is already the name of an aquaculture sensor paper (Arasu et al., 2024). Rename before publishing. See [docs/DESIGN.md](docs/DESIGN.md).

## Run it

Needs Python 3.10–3.13 (the oxygen model pins scikit-learn 1.6.1). No API keys. **Setting up on another computer:** follow [SETUP.md](SETUP.md), or run `bash scripts/setup.sh` (Windows: `scripts\setup.ps1`).

### Web app (map + site pages + JSON API)

```bash
make run          # first run creates .venv and installs FastAPI + uvicorn
```

Then open **http://127.0.0.1:8000**. Interactive API docs are at http://127.0.0.1:8000/docs.

Without `make`: `python3 -m venv .venv && .venv/bin/pip install -r requirements.txt && .venv/bin/uvicorn aquasense.api.app:app --reload`.

- **Map:** the 🇮🇳 India / 🇺🇸 USA switch in the header jumps between regions. Click any river (anywhere in the world) to check it: the point snaps to the nearest modelled river cell. In the US, zoom to level 9 or closer to load live USGS sensor sites in view. Blue dots measure water quality, gray dots measure only flow or level, and big dots are watched sites colored by overall risk. Search finds towns, rivers and lakes (US).
- **Site page:** shows activity scores (swim / paddle / fish, with editable weights), risk now with the reason each rule fired, a 7-day outlook, a rain → river chart for the past 7 days, the latest readings with freshness badges, the NOAA flood gauge, the EPA CyAN satellite bloom estimate, and every source with its status. Deep link: `/#site=USGS-01646500`.
- **Watchlist:** the server refreshes watched sites every 15 minutes in a background thread and stores each snapshot in SQLite (`data/aquasense.sqlite`). It starts with the Potomac, Maumee and Susquehanna.

### Terminal (stdlib only, no installs)

```bash
python3 scripts/snapshot.py                 # Potomac River at Little Falls, DC
python3 scripts/snapshot.py USGS-04193500   # Maumee River, OH (Lake Erie algal-bloom hotspot)
python3 scripts/snapshot.py GEO-25.325_83.025   # Ganga at Varanasi (global mode)
python3 scripts/snapshot.py --json
```

### Other commands

```bash
make test         # offline unit tests (rules, scoring, flood levels, facts, CPCB, field data)
make refresh      # one scheduler pass over watched sites
python -m aquasense.scheduler   # run the refresher on its own, without the API
make clean        # delete the HTTP cache and the database
```

Settings (all optional, via environment variables or `.env`): `AQUASENSE_REFRESH_SECONDS` (default 900), `AQUASENSE_SCHEDULER=0` to turn off the background refresher, `USGS_API_KEY` for higher USGS rate limits, and `AQUASENSE_USER_AGENT`.

## API

| Endpoint | Returns |
|---|---|
| `GET /api/sites?bbox=w,s,e,n` | GeoJSON of USGS sites with data from the last 48 h (fetched in cached 1° tiles; at most 24 tiles) |
| `GET /api/sites/{id}` | Full snapshot: readings, facts, risk now, outlook, activity scores, alerts, gauge, CyAN, sources. Served from SQLite if under 10 min old; `?refresh=true` forces a refetch |
| `GET /api/sites/{id}/history?parameter=discharge_cfs&days=7` | Hourly means for one parameter (USGS sites only) |
| `GET /api/point?lat=&lon=` | Global mode: snaps a point to the nearest modelled river and returns its `GEO-<lat>_<lon>` id (404 if no river within ~10 km) |
| `GET /api/presets` | The featured Indian rivers, with their last known level |
| `GET /api/search?q=` | Place search worldwide (OpenStreetMap Nominatim) |
| `GET/POST/DELETE /api/watchlist[/{id}]` | Watched sites and their latest levels |
| `GET /api/rules` | The rules, the facts they use, and the activity weights |
| `GET /api/health` | Row counts per table |
| `GET /api/field/params` | Field parameter catalog (names, units, ranges), methods, water bodies and the CPCB criteria |
| `GET/POST /api/field/sites` | List field sites (with sample counts and worst level) / create one: `{name, lat, lon, water_body, notes}` |
| `POST /api/field/sites/{id}/samples` | Add a sample: `{sampled_at, method, kit, observer, values: {param: number}, notes, photo}` (photo as base64 or a data URL, ≤ 6 MB). Context is attached before returning |
| `DELETE /api/field/samples/{id}` | Delete a sample |
| `POST /api/field/import` | CSV body (`Content-Type: text/csv`, ≤ 5 MB). Context is filled in the background |
| `GET /api/field/template.csv` | CSV template with every column and an example row |
| `GET /api/field/export.csv[?site_id=]` | One wide row per sample: values, context, CPCB class, `rule_<id>` and `wx_<id>` levels |
| `GET /api/field/sites/{id}/overpasses` | Recent Sentinel-2 passes (with cloud cover) and estimated next ones |
| `GET /api/field/photos/{name}` | A sample photo |

Field site ids are `FIELD-<slug>`. `GET /api/sites/{id}` works for them too and returns `kind: "field"` with a `field` block (samples, recent facts, CPCB result).

## Data sources in use

USGS Water Data OGC API (real-time sensors, history), Open-Meteo (past 7–30 days and 7-day forecast), GloFAS via the Open-Meteo Flood API (modelled river flow, global), NWS active alerts, NOAA NWPS (flood stages and stage forecast, linked by USGS site number), EPA CyAN (satellite cyanobacteria) and Nominatim (search). The page still loads when an optional source (NWS, NWPS, CyAN) fails, and the Sources card marks that source as unavailable.

Lessons built into the code:
- USGS "latest" values can be years old, so the rules ignore readings older than 6 h.
- GloFAS cells are about 5 km wide, and one cell off the river reads about 0 m³/s: the Ganga at Varanasi is about 1,160 m³/s, while the cell 5 km south shows 0.09. Points are snapped to the *nearest* cell carrying at least half the flow of the biggest river nearby. Picking the wettest cell instead drags points downstream past confluences.
- Weather and flow alone can't tell whether water is clean enough to swim in. So where there's no water-quality sensor (all of global mode), Swim and Fish say "Not enough data" instead of showing a reassuring 100/100.
- India-WRIS (CWC river levels and discharge) answered our test requests but returned "no data" for every district and date we tried, and it has no documented API. It's a lead for measured Indian data later. We found no public CPCB water-quality API.
- Rules follow India first: `sewage` uses the CPCB bathing limits (faecal coliform ≤ 2,500 MPN/100 mL, BOD ≤ 3 mg/L, DO ≥ 5 mg/L, pH 6.5–8.5), `first_flush` flags heavy rain after a dry spell (Open-Meteo history), and free ammonia (Emerson 1975) feeds the fish-stress rule. The CPCB criteria live in `rules/cpcb_criteria.json`, copied from CPCB publications: check them against the current text before citing.
- CyAN reads false blooms on rivers: its 300 m pixels mix water and land, and the Potomac at Little Falls shows 300k–670k cells/mL every January. CyAN therefore feeds the bloom rule only at lake, estuary and coastal sites.

## Layout

```
aquasense/
  config.py          env + .env loading
  http.py            GET JSON with User-Agent, TTL disk cache (atomic writes), backoff on 429/5xx
  service.py         build a site snapshot for USGS-…, GEO-… or FIELD-… ids (shared by CLI, API and scheduler)
  field.py           field samples: parameter catalog, validation, free ammonia, context, CSV import/export
  global_sites.json  featured Indian rivers, pre-snapped to model river cells
  fetchers/          usgs, open_meteo, nws, nwps, cyan, glofas (global river model), sentinel2 (STAC passes), geocode
  rules/             engine.py + scoring.py + starter_rules.json (thresholds, weights) + cpcb.py/cpcb_criteria.json (CPCB classes)
  db/                schema.sql + store.py (SQLite: sites · observations · forecasts · rule_results · watchlist · snapshots)
                     + field_store.py (field_sites · field_samples; photos in data/photos)
  api/app.py         FastAPI app; also serves web/
  scheduler/         background refresh of watched sites
scripts/snapshot.py  terminal snapshot
web/                 map page: index.html, app.js, hydrograph.js, style.css (MapLibre GL, no build step)
tests/               offline unit tests
docs/DESIGN.md       APIs, features, architecture, roadmap
docs/SCOPE.md        what's in and out of scope, success criteria, limits
docs/RESEARCH_INDIA.md  research gaps, own-data plan and paper options for India
docs/FIELD_PROTOCOL.md  how to sample, QC, lab subset, CSV columns
data/                local cache + SQLite (git-ignored)
```

## Next steps

The MVP from [docs/DESIGN.md](docs/DESIGN.md#5-roadmap) is in place, plus global mode. Not built yet:
- The US Drought Monitor low-flow input. US sites show "No data" for low flow; global mode uses the river model instead.
- Measured Indian data: the India-WRIS / CWC endpoints need working district names, or another source.
- From v2: NLDI upstream basin plus land cover, ECHO dischargers and OSM sources on the map, longer history (USGS `daily` + WQP), email alerts, and comparing sites.

Copy `.env.example` to `.env` only when you add a source that needs a key (ATTAINS, AirNow, Copernicus, Earthdata).
