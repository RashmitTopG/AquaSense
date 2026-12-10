# AquaSense: design doc (API-only, rules-based)

Status: draft, 2026-12-10. The project has pivoted: **no ML, no hardware.** Every input comes from free public APIs, and every score comes from rules that a user can read.

> **Naming note.** "AquaSense" is already the name of an aquaculture sensor paper (Arasu et al., 2024). That's fine for a working name. Before publishing anything (a paper, a public site, or a package name), pick a distinct name or add a qualifier to avoid confusion and search collisions. Some candidates: *Waterline*, *ShoreCheck*, *RiverPulse*, *ClearCurrent*.

---

## 1. Goal

For any river, lake or beach in the US (and partly worldwide), answer three questions in plain language:

1. **What's the water like right now?** Live sensor readings near the site, plus recent weather.
2. **What's likely in the next few days?** A *risk outlook* from weather forecasts, river forecasts and drought status, using simple rules.
3. **Why?** Show the evidence behind each score: which rule fired, which data it used, and how fresh that data was. Nearby pollution sources, land use, impairment listings and history make up the rest of the evidence.

The old plan fused hourly sensor data, 5–16-day satellite data and annual land-use data inside an ML model. The new design keeps the **same multi-rate data**, but combines it with a rules engine and a timeline UI instead of a learned model. Each source stays at its native cadence, and every reading is tagged with how stale it is.

---

## 2. Data sources (APIs)

Legend: ✅ = I called it on 2026-12-10 and got a real response · 🔑 = needs a free key · 📄 = taken from the docs, not tested here.

### 2.1 Weather

| API | Provides | Key | Limits | Coverage | Notes |
|---|---|---|---|---|---|
| **Open-Meteo Forecast** ✅ `api.open-meteo.com/v1/forecast` | Hourly/daily precipitation, temperature, wind, cloud, shortwave radiation; up to 16-day forecast; `past_days` for recent observations-like data | No | ~10k calls/day for non-commercial use | Global | **Primary weather source.** No key, JSON, very easy. |
| **Open-Meteo Historical** ✅ `archive-api.open-meteo.com/v1/archive` | ERA5 reanalysis back to 1940 | No | same | Global | For seasonality, and to backtest your rules. |
| **Open-Meteo Flood** ✅ `flood-api.open-meteo.com/v1/flood` | GloFAS modelled river discharge, forecast and history | No | same | Global (~5 km rivers) | Gives a flow forecast outside the US. |
| **Open-Meteo Geocoding** ✅ `geocoding-api.open-meteo.com/v1/search` | Place name → lat/lon | No | same | Global | Search box. |
| **NWS API** ✅ `api.weather.gov` | Official US forecasts (`/points/{lat},{lon}` → gridpoint forecast), **active alerts** (`/alerts/active?point=`) | No, but **requires a `User-Agent`** header | Undocumented, generous | US | Use it for official flood/heat alerts. |
| **OpenWeatherMap** 📄🔑 `api.openweathermap.org` | Current weather, 5-day/3-h forecast, air pollution | Yes (401 without one) | Free tier ~60 calls/min, 1M/month | Global | Optional. Open-Meteo already covers this. |

### 2.2 Water: real-time sensors and lab samples

| API | Provides | Key | Limits | Coverage | Notes |
|---|---|---|---|---|---|
| **USGS Water Data OGC API** ✅ `api.waterdata.usgs.gov/ogcapi/v0` | Collections `latest-continuous`, `continuous`, `daily`, `monitoring-locations`, `parameter-codes`, `field-measurements`, `peaks`, … Real-time **discharge (00060), gage height (00065), water temp (00010), DO (00300), pH (00400), specific conductance (00095), turbidity (63680), nitrate (99133)** | Optional 🔑 (`api_key` param or `X-Api-Key`); works without one at lower limits | Rate-limited; returns 429 when exceeded, with `X-RateLimit-*` headers | ~10k+ US sites | **Use this one.** The legacy `waterservices.usgs.gov/nwis/iv` still answers (✅ 200), but USGS says it will be **decommissioned around early 2027**. Don't build on it. |
| **USGS NLDI** ✅ `api.water.usgs.gov/nldi` | Network navigation: upstream/downstream flowlines, upstream gauges, basin polygon for a site | No | Fair use | US | **Key for "what's upstream?"** It finds upstream sensors and the catchment polygon, which you can then use to query land cover, farms and polluters. |
| **Water Quality Portal (WQP)** ✅ `waterqualitydata.us` | Discrete lab samples from USGS, EPA and 400+ state/tribal/local agencies: nutrients, E. coli, metals, chlorophyll… Endpoints `/data/Station/search`, `/data/Result/search` (WQX 2.2) and `/wqx3/Result/search` (WQX 3.0) | No | Large queries are slow. Filter by site/bbox/date and cache results | US | **Use WQX 3.0 for USGS data.** Since 2024, new USGS results only appear in the WQX 3.0 profiles. Data is historical and sparse (weeks to months between samples), which makes it good for trends. |
| **NOAA NWPS** ✅ `api.water.noaa.gov/nwps/v1` | River gauge metadata, **flood stages** (action/minor/moderate/major), observed and **forecast stage/flow** (`/gauges/{lid}`, `/gauges/{lid}/stageflow`) | No | Fair use | US (~3,500 forecast points) | Returns a `usgsId`, which links NWS gauges to USGS sites. |
| **EPA CyAN** ✅ `cyan.epa.gov/cyan/cyano/location/data/{lat}/{lon}/all` | Satellite cyanobacteria index (Sentinel-3 OLCI, 300 m, weekly/daily) for a lake point | No | Fair use | ~2,000 larger US lakes | **Easiest algal-bloom signal.** It's already processed, so you don't have to touch imagery. |

### 2.3 Pollution and regulation

| API | Provides | Key | Limits | Coverage | Notes |
|---|---|---|---|---|---|
| **EPA ECHO (CWA)** ✅ `echodata.epa.gov/echo/cwa_rest_services.get_facilities` → `get_qid` | NPDES discharge permits, inspections, **violations and penalties** by state/area | No | **300 req/hour, 1,500/day** (throttled above that) | US | Two steps: `get_facilities` returns a `QueryID`, then `get_qid?qid=` pages the rows. `echo_rest_services.get_facilities` (all programs) accepts `p_lat/p_long/p_radius` (✅). For bulk data, use the ECHO download files. |
| **EPA ATTAINS** 🔑 `attains.epa.gov/attains-public/api` | Official **impaired waters** (303(d) list), causes such as nutrients or bacteria, TMDLs | Yes, a free **api.data.gov** key (401 without one ✅) | api.data.gov default 1,000/hour | US | There's also a keyless ArcGIS layer (✅ `gispub.epa.gov/arcgis/rest/services/OW/ATTAINS_Assessment/MapServer`) for map display. |
| **EPA AirNow** 🔑 `airnowapi.org/aq/observation/latLong/current` | Current and forecast AQI (smoke, ozone) | Yes (401 without one ✅) | 500 req/hour | US | Context only: wildfire smoke and ash runoff, ozone on hot still days. |
| **OpenStreetMap Overpass** ✅ `overpass-api.de/api/interpreter` | Nearby `man_made=wastewater_plant`, `landuse=farmland/farmyard/industrial`, `industrial=*`, outfalls, marinas, beaches | No, but **set a User-Agent** | Public server is often **at capacity (502 in testing)**. Use backoff, cache hard, keep queries small, or use a mirror such as `overpass.kumi.systems` | Global | Gives the pollution-source proximity map. |

### 2.4 Satellite, land cover and context

| API | Provides | Key | Limits | Coverage | Notes |
|---|---|---|---|---|---|
| **Microsoft Planetary Computer STAC** ✅ `planetarycomputer.microsoft.com/api/stac/v1` | Search Sentinel-2 L2A, Landsat, **ESA WorldCover** (✅ `esa-worldcover`), NLCD/USGS LCMAP, JRC surface water | No for search. Asset URLs need a free token from `/api/sas/v1/token`, no account required | Fair use | Global | **Best keyless imagery and land-cover source.** You get Cloud-Optimized GeoTIFFs, so you can read only the pixels you need. |
| **Element84 Earth Search STAC** ✅ `earth-search.aws.element84.com/v1` | Sentinel-2 L2A and Landsat on AWS | No | Fair use | Global | An alternative to Planetary Computer. |
| **Copernicus Data Space (Sentinel Hub APIs)** 📄🔑 `sh.dataspace.copernicus.eu`, STAC ✅ `stac.dataspace.copernicus.eu/v1` | Process API (server-side band math such as NDWI/NDCI → PNG), Statistical API (zonal stats) | Free account, OAuth client | Monthly free processing-unit quota | Global | Easiest way to get "chlorophyll index over this lake as an image" without GIS code. |
| **NASA AppEEARS** 📄🔑 `appeears.earthdatacloud.nasa.gov/api` ✅ (product list is public) | Async point/area extractions from MODIS/VIIRS/Landsat/ECOSTRESS (e.g. land surface temperature, NDVI) | Free Earthdata login | Async jobs (minutes to hours) | Global | Good for backfilling history, too slow for live use. |
| **NASA CMR / OB.DAAC** ✅ `cmr.earthdata.nasa.gov/search` | Catalogue search. Found `MERGED_S3_OLCI_L3m_CYAN`, `PACE_OCI_L3M_CYAN` (cyanobacteria index) | Search: no. Download: Earthdata login | Fair use | US regional | The raw form of what EPA CyAN already serves. |
| **MRLC NLCD WMS** ✅ `mrlc.gov/geoserver/mrlc_display/wms` | US land cover (30 m) as map tiles/images | No | Fair use | US | Use it as a map overlay. For % cropland in a basin, use the Planetary Computer COGs plus the NLDI basin polygon. |
| **US Drought Monitor** ✅ `usdmdataservices.unl.edu/api/...` (e.g. `CountyStatistics/GetDroughtSeverityStatisticsByAreaPercent?aoi={FIPS}`) | Weekly % area in D0–D4 by county/state/HUC | No | Fair use | US | Drought context, e.g. low flow concentrating pollutants. |
| **Nominatim** ✅ `nominatim.openstreetmap.org/search` | Geocoding, including water bodies by name ("Lake Erie") | No, but **User-Agent required** | **1 req/s max**, no bulk use | Global | Use Open-Meteo geocoding for cities, and Nominatim for named lakes and rivers. |

### 2.5 Nice-to-have later

- **EPA BEACON / state beach advisories.** The national BEACON site blocks bots (403). Many states publish beach closures as open data (e.g. NY, MI, CA). Add them per state.
- **NOAA CO-OPS Tides & Currents** (`api.tidesandcurrents.noaa.gov`): water temperature and level for coastal and Great Lakes stations.
- **iNaturalist API**: citizen observations of algae, dead fish and invasive species near a site.

---

## 3. Features (no ML)

### MVP

1. **Site page and map.** Search a place, see nearby USGS sensors, NWPS gauges and CyAN lakes on a map. Clicking a site shows its latest readings. Each value carries a **freshness badge** ("12 min ago" / "stale: last reading 2019"). The real API does return 2019 turbidity values as "latest" for some sites, so this badge matters.
2. **Rule-based risk cards.** Each card shows a level (low/elevated/high), the rule that fired and the inputs it used. Starter rules:
   - *Runoff/turbidity risk*: rain ≥ 25 mm in the past 48 h or forecast in the next 48 h. Raised one level if the upstream basin is > 40% cropland/urban (NLDI basin + land cover), or if turbidity is already high.
   - *Algal bloom conditions*: water temp ≥ 25 °C (or air max ≥ 30 °C for 3+ days), low wind and sunny. Raised if CyAN shows a detectable bloom or the water body is ATTAINS-listed for nutrients.
   - *Low oxygen / fish stress*: DO < 5 mg/L (high < 3), or warm water + still air at night.
   - *Flood/high flow*: NWPS stage ≥ action/flood stage, or an active NWS flood alert.
   - *Low flow / concentration*: US Drought Monitor D2+ for the county.
3. **Risk outlook (forecast-like, no ML).** Apply the same rules to each day of the Open-Meteo 7-day forecast and the NWPS stage forecast, and show a strip of colored days. It's honest about uncertainty: "based on forecast rain of 32 mm Thursday".
4. **"Should I swim / fish / paddle here?" score.** A weighted sum of rule outputs (weights are visible and editable in a side panel), plus hard overrides such as an active closure or high bloom risk. Show a disclaimer and link to official advisories. This is guidance, not a health ruling.

### v2

5. **Pollution-source proximity map.** ECHO NPDES dischargers (marked red if they have recent violations), OSM wastewater plants, farmland and industrial areas. Distance and **upstream vs downstream** (via NLDI flowlines) matter more than straight-line distance.
6. **History and seasonality.** Charts from the USGS `daily` collection plus WQP samples plus the Open-Meteo archive: "this July vs typical July", and the share of days above a threshold.
7. **Rain → river response view.** Overlay precipitation bars and discharge/turbidity lines so users can *see* lag and flashiness. This is visual exploration instead of a model.
8. **Alerts.** Subscribe to a site and get email (or web push / Telegram bot) when a rule changes level or a reading crosses a threshold.
9. **Shareable site report.** A static public URL per water body (status, outlook, evidence, sources with timestamps), printable as PDF.
10. **Compare sites.** Up to 4 sites side by side, or a ranked list such as "cleanest swimming spots within 50 km right now".

### Stretch

11. **Citizen reports.** Users post a photo, location and tags (algae, odor, foam, dead fish, trash). Reports show on the map and feed into a rule ("2+ algae reports in 3 days"). Needs moderation and image storage.
12. **Satellite snapshot.** The latest cloud-free Sentinel-2 true-color and NDCI/NDWI image of the lake (Copernicus Process API or Planetary Computer), with a time slider.
13. **Rule backtesting.** Replay a rule over 5 years of archive weather plus USGS daily data, then show hit/miss counts against observed turbidity/DO spikes. You tune thresholds by looking, which keeps the project ML-free and makes it more credible.
14. **Data-gap map.** Show where there are *no* sensors. This is useful for advocacy.
15. **Embeddable widget** (`<iframe>`) for local clubs and marinas.

---

## 4. Architecture

```
            ┌────────────────── scheduler (APScheduler) ──────────────────┐
            │ every 15 min: USGS latest, NWS alerts                        │
            │ hourly: Open-Meteo forecast, NWPS stage/forecast             │
            │ daily: CyAN, ECHO, Drought Monitor                           │
            │ on demand + long cache: NLDI basin, Overpass, land cover, WQP │
            └──────────────────────────────┬───────────────────────────────┘
                                           ▼
   fetchers/ (one module per API: retry, backoff, User-Agent, key from .env)
                                           ▼
   HTTP cache (per-source TTL)  ──►  normalizer  ──►  DB: sites · observations · forecasts · sources · rule_results
                                                                  ▼
                                    rules engine (YAML rules → level + explanation)
                                                                  ▼
                                    FastAPI JSON API  ──►  web frontend (map + site page)
                                                                  ▼
                                                   alerts worker (email / push)
```

**Core data model** (see `aquasense/db/schema.sql`): one long, narrow `observations` table (`site_id, source, parameter, time, value, unit, fetched_at`). Every source gets stored the same way, whether it updates hourly, daily or annually, so the rules engine and the charts never care where a value came from. Forecasts go in their own table with `issued_at` so you can backtest later.

### Recommended stack

| Layer | Choice | Why |
|---|---|---|
| Language | **Python 3.12+** | The best libraries for geo and science data (pandas, shapely, rasterio, pystac-client). The USGS `dataretrieval` package exists. Most student teams already know it. |
| HTTP | `httpx` + `hishel` (or `requests-cache`) | Caching that follows each source's TTL, plus async fan-out across APIs. |
| API server | **FastAPI** | Typed, fast, and generates OpenAPI docs that the frontend can use. |
| Scheduler | **APScheduler** in-process (MVP), moving to cron / GitHub Actions or a worker later | No extra infrastructure on day one. |
| DB | **SQLite** (MVP), then **Postgres + PostGIS** | SQLite is zero setup. PostGIS adds "within basin" and "upstream within 10 km" queries once you need them. |
| Rules | YAML file + ~100-line evaluator | Non-programmers can read and edit the rules, and they double as documentation. |
| Frontend | **MapLibre GL JS** (or Leaflet) + a light framework (**SvelteKit** or plain HTML served by FastAPI at first) + **Observable Plot / Chart.js** | Free vector maps with no Google/Mapbox key. You can start with one static HTML page. |
| Hosting | Render/Fly.io/Railway free tier, or a single small VM | A single process plus SQLite fits on one machine. |

Ground rules for every fetcher: send a descriptive `User-Agent`, respect the rate limits above, use exponential backoff on 429/5xx, cache aggressively, and store `fetched_at` and the source URL with each record so the UI can cite it.

---

## 5. Roadmap

Assumes 2–4 students working part-time.

**MVP (≈ 4–6 weeks)**
- Fetchers: Open-Meteo, USGS OGC API (latest + daily), NWS alerts, NWPS, CyAN.
- SQLite schema, plus a scheduler that keeps ~20 chosen sites fresh.
- 4–5 YAML rules, the 7-day risk outlook and the swim/fish score.
- A single page with a map, site cards, a freshness badge and a "why" panel.
- Deliverable: a deployed demo for one region (e.g. the Potomac or the Lake Erie western basin, where blooms are well documented).

**v2 (≈ +6 weeks)**
- NLDI upstream basin, then land-cover %, ECHO dischargers and OSM sources (the proximity map).
- WQP + USGS daily history charts, plus the rain→river overlay.
- Email alerts and shareable site reports.
- Site comparison.

**Stretch**
- Citizen reports with photo upload and moderation.
- Sentinel-2 / NDCI snapshots with a time slider.
- Rule backtesting dashboard.
- Postgres/PostGIS, public embeddable widget, more states' beach advisories.

### Risks
- **API churn.** USGS is already mid-migration, and Overpass is often overloaded. Isolate each API in its own fetcher and cache results.
- **Stale "latest" values.** Always show freshness, and make rules ignore readings older than a threshold.
- **Liability.** Swim/fish scores are guidance. Link to official advisories and say so clearly.
- **Coverage.** Sensors cluster on big rivers. Make the gaps visible instead of hiding them.
