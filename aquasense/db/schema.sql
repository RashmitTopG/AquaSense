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

CREATE INDEX IF NOT EXISTS idx_obs_site_param_time ON observations (site_id, parameter, time);
