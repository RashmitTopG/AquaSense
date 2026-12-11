# AquaSense: project scope

Status: 2026-12-11. This document says what AquaSense is meant to do, what it delivers today, and what it deliberately leaves out. For the APIs and architecture see [DESIGN.md](DESIGN.md). For the India research plan see [RESEARCH_INDIA.md](RESEARCH_INDIA.md). For field sampling see [FIELD_PROTOCOL.md](FIELD_PROTOCOL.md).

## 1. Problem

India's rivers serve drinking water, farming, fishing and bathing, yet their daily condition is invisible to the public:
- **CPCB data is late and locked in PDFs.** The National Water Quality Monitoring Programme (NWMP) covers about 2,100 river locations, but publishes its results once a year as PDF tables.
- **Real-time data isn't public.** The real-time Ganga stations have no public API.
- **Measuring it yourself is costly.** Sensor and lab networks are expensive to build and run.

## 2. Goal

For any river point, answer three questions in plain language, using only free public data and rules anyone can read:

1. **What is the river like today?**
2. **What is likely over the next 7 days?**
3. **Why?** Which check fired, on what data, and how fresh that data is.

A second, smaller goal is to **estimate dissolved oxygen (DO)** where it was not measured, using a machine-learning model trained on CPCB records.

## 3. Users

| User | What they need from AquaSense |
|---|---|
| Residents, pilgrims, boaters, anglers | A plain verdict for today and the week: normal, worth watching, or take care |
| Students and researchers | Open, explainable rules; a clean CPCB dataset; field-sampling tools |
| Field teams, NGOs, local bodies | A place to log samples, check them against CPCB classes, and decide where to sample next |

## 4. In scope (delivered)

### 4.1 Data (public APIs only, no hardware)
- **Modelled river flow.** GloFAS via the Open-Meteo Flood API, compared with each river's own 10-year seasonal record (p10–p90).
- **Weather.** Rain and temperature from Open-Meteo (past, forecast and archive).
- **Satellite.** Sentinel-2 passes and cloud cover (Planetary Computer STAC) and EPA CyAN bloom estimates (US lakes).
- **US live sensors.** USGS real-time sensors, NOAA NWPS flood gauges and NWS alerts.
- **Search.** Place search via Nominatim.

### 4.2 Coverage
- **18 featured Indian river sites on 14 rivers:** Ganga, Yamuna, Brahmaputra, Teesta, Godavari, Krishna, Kaveri, Narmada, Mahanadi, Tapi, Chambal, Periyar and Indus.
- **Any river point worldwide** through global mode (click the map).
- **US sites** with live sensors.

### 4.3 Rules engine
- **Readable rules.** JSON rules with levels low / elevated / high / unknown. Missing data gives **unknown**, never "safe".
- **CPCB criteria.** CPCB designated-best-use classes A–E and the bathing-water criteria.
- **Fish stress.** Free ammonia (Emerson 1975) feeds the fish-stress rule.
- **India-specific checks.** Flow against the seasonal normal, a 3-day flow trend, a monsoon check, and first-flush (heavy rain after a dry spell).
- **7-day outlook.** The same rules run on each forecast day.

### 4.4 Web app and API
- **River pages.** Answer-first pages: a headline verdict, activity chips (bathing, boating, fishing), a 7-day strip, "What we checked", and a "Details for experts" section.
- **Map and home.** A map with status shown by colour, shape and word; a home list filtered by state and level, and a "Near me" button.
- **Phone layout.** A bottom sheet on small screens.
- **Freshness.** The 18 featured sites refresh when their last snapshot is over an hour old; the watchlist refreshes every 15 minutes.
- **API.** A FastAPI JSON API (listed in the README) and a terminal snapshot script.

### 4.5 Field data
- **Entering samples.** Add sampling sites, then enter kit, meter or lab results (or import a CSV), with photos.
- **Automatic context.** Each sample is joined to the rain before it, the modelled flow and the nearest Sentinel-2 pass, then checked against the CPCB classes.
- **Export.** A CSV export, plus a field protocol for teams.

### 4.6 ML: dissolved-oxygen model (`colab_oxygen_model/`)
- **Dataset.** 1,972 CPCB NWMP station-years (2016–2023), 483 stations, 12 of the 14 rivers. Extracted from the official CPCB river PDFs and checked: rows with blank cells, impossible values or duplicates are dropped, and one-sample years are flagged.
- **Model.** Histogram gradient boosting:
  - a regressor estimates each station's **yearly minimum DO**;
  - a classifier flags **DO below 4 mg/L**, the CPCB minimum for classes C and D.
- **Inputs.** Temperature, pH, conductivity, BOD, nitrate, coliform, river, state and year.
- **Training.** Runs in Google Colab on a CPU in about 10 s.

## 5. Out of scope

- **Hardware.** No sensors, IoT devices or buoys of our own.
- **Deep learning and data fusion.** The earlier IoT + satellite + land-use deep-learning design was dropped.
- **Drinking-water or health rulings.** AquaSense is guidance. It supports CPCB testing and never replaces it.
- **Daily oxygen forecasts.** CPCB publishes only yearly min/max, so the DO model fills in a missing value; it does not forecast oxygen day by day.
- **Official alerting.** No SMS/email alerts or integration with government systems yet.
- **Users and moderation.** No user accounts, citizen-report moderation or multi-tenant hosting.

## 6. Success criteria and where we stand

| Criterion | Target | Measured |
|---|---|---|
| Featured sites with a live daily status | 18 of 18 | 18 of 18 |
| Every verdict explains itself | Each rule shows its inputs and freshness | Yes ("What we checked" and the expert view) |
| Missing data never reads as safe | Unknown state shown | Yes |
| DO model beats simple baselines on unseen stations | Lower MAE than the median and BOD-only baselines | MAE 0.57 mg/L vs 0.89 (BOD-only) and 1.12 (median); R² 0.64 |
| DO model holds up on later years | Beats the baselines on 2022–23 | MAE 0.63 mg/L, R² 0.50 (BOD-only: 0.87, R² 0.23) |
| Low-DO flag | Catches most low-oxygen years | Recall 60%, precision 55%. **Below target:** used only as a "test this" prompt |
| Automated tests | All pass | 58 passing |

## 7. Assumptions and constraints

- **Free data only.** Public APIs stay free and keyless (USGS optionally takes a key for higher limits).
- **Modelled flow.** GloFAS flow is modelled, not measured, and is labelled that way on every page.
- **CPCB source files.** The CPCB PDFs used for training come from the Internet Archive's copies of the official files, because CPCB's new site no longer serves them.
- **Budget.** Zero hardware cost, open-source tools and a free Colab CPU.

## 8. Known limits

- **No Indus data.** The Indus at Leh has no CPCB station in the files used, so the DO model has no Indus data. Teesta (20 rows) and Periyar (9 rows) are thin.
- **Missing years.** The 2022 major-river table isn't available (only the medium and minor rivers table), and 2024 isn't published in a reachable form.
- **DO model limits.**
  - It misses about 4 in 10 low-oxygen years.
  - It needs same-visit lab values (BOD, pH, temperature) as inputs.
  - It is not yet shown on the river pages.
- **Swim and fish scores.** Weather and flow alone can't tell whether water is clean enough to swim in, so in global mode Swim and Fish say "Not enough data".
- **Name clash.** "AquaSense" is also the name of an aquaculture sensor paper (Arasu et al., 2024). Rename before publishing.

## 9. Future scope

- **DO on river pages.** Show the oxygen estimate where field or lab values exist.
- **More CPCB data.** Add monthly or real-time CPCB data if it becomes public, and more years and rivers (Teesta, Periyar, Indus).
- **Daily oxygen.** Forecast daily oxygen from flow and weather once monthly or daily DO data is available.
- **Alerts and sharing.** Alerts (email or Telegram), site comparison and shareable reports.
- **Pollution sources.** Map pollution sources, check land use upstream, and backtest rules against observed spikes.
- **Partners.** Share data with state pollution control boards; offer a mobile app.
