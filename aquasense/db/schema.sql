-- SQLite for the MVP; ports to Postgres/PostGIS later (add geometry columns there).
-- One narrow observations table keeps every source on the same footing (hourly sensors, weekly satellite, annual land cover).

CREATE TABLE IF NOT EXISTS sites (
    id          TEXT PRIMARY KEY,          -- e.g. 'USGS-01646500', 'NWPS-BRKM2', 'CYAN-<lake id>'
    name        TEXT NOT NULL,
    lat         REAL NOT NULL,
    lon         REAL NOT NULL,
    kind        TEXT,                      -- river | lake | beach | reservoir
    huc         TEXT,
    meta_json   TEXT
);

CREATE TABLE IF NOT EXISTS observations (
    site_id     TEXT NOT NULL REFERENCES sites(id),
    source      TEXT NOT NULL,             -- usgs | wqp | open_meteo | cyan | nwps | drought_monitor ...
    parameter   TEXT NOT NULL,             -- normalized name, e.g. water_temp_c
    time        TEXT NOT NULL,             -- ISO 8601 UTC, when it was measured
    value       REAL,
    unit        TEXT,
    qualifier   TEXT,                      -- provisional/approved, detection flags
    fetched_at  TEXT NOT NULL,
    source_url  TEXT,
    PRIMARY KEY (site_id, source, parameter, time)
);

CREATE TABLE IF NOT EXISTS forecasts (
    site_id     TEXT NOT NULL REFERENCES sites(id),
    source      TEXT NOT NULL,             -- open_meteo | nwps
    parameter   TEXT NOT NULL,
    issued_at   TEXT NOT NULL,             -- keep every issue so rules can be backtested later
    valid_time  TEXT NOT NULL,
    value       REAL,
    unit        TEXT,
    PRIMARY KEY (site_id, source, parameter, issued_at, valid_time)
);

CREATE TABLE IF NOT EXISTS rule_results (
    site_id     TEXT NOT NULL REFERENCES sites(id),
    rule_id     TEXT NOT NULL,
    for_date    TEXT NOT NULL,             -- the day the outlook applies to
    level       TEXT NOT NULL,             -- low | elevated | high | unknown
    because     TEXT,                      -- JSON list of fired conditions
    evaluated_at TEXT NOT NULL,
    PRIMARY KEY (site_id, rule_id, for_date, evaluated_at)
);

CREATE TABLE IF NOT EXISTS subscriptions (       -- v2: alerts
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    site_id     TEXT NOT NULL REFERENCES sites(id),
    email       TEXT NOT NULL,
    min_level   TEXT NOT NULL DEFAULT 'elevated',
    created_at  TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS watchlist (            -- sites the scheduler keeps fresh and the UI lists
    site_id     TEXT PRIMARY KEY REFERENCES sites(id),
    added_at    TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS snapshots (            -- latest full snapshot per site, served while fresh
    site_id     TEXT PRIMARY KEY REFERENCES sites(id),
    fetched_at  TEXT NOT NULL,
    worst_level TEXT NOT NULL,
    json        TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_obs_site_param_time ON observations (site_id, parameter, time);

-- Field data: your own measurements (kits, Secchi disk, lab results). Each value is also copied into observations
-- (source 'field_<method>') so field data sits on the same footing as every other source.
CREATE TABLE IF NOT EXISTS field_sites (
    id          TEXT PRIMARY KEY REFERENCES sites(id),   -- 'FIELD-pashan-lake'
    name        TEXT NOT NULL,
    lat         REAL NOT NULL,
    lon         REAL NOT NULL,
    water_body  TEXT NOT NULL,             -- river | lake | reservoir | pond | canal | estuary | coastal | other
    notes       TEXT,
    model_lat   REAL,                      -- GloFAS river cell for flowing water (NULL for lakes)
    model_lon   REAL,
    created_at  TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS field_samples (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    site_id     TEXT NOT NULL REFERENCES field_sites(id) ON DELETE CASCADE,
    sampled_at  TEXT NOT NULL,             -- ISO 8601 with offset (IST if none was given)
    method      TEXT NOT NULL,             -- field_kit | meter | lab
    kit         TEXT,                      -- brand / lot / instrument, for the methods section of a paper
    observer    TEXT,
    values_json TEXT NOT NULL,             -- {"ph": 7.6, "secchi_cm": 42, ...} as measured
    derived_json TEXT,                     -- {"free_ammonia_n_mg_l": ...}
    context_json TEXT,                     -- weather, modelled flow and Sentinel-2 passes for that date (NULL = pending)
    notes       TEXT,
    photo       TEXT,                      -- file name under data/photos
    created_at  TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_field_samples_site_time ON field_samples (site_id, sampled_at);
