"""SQLite storage (stdlib sqlite3). One short-lived connection per call; WAL so readers don't block the scheduler."""
from __future__ import annotations

import json
import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path

from .. import config

SCHEMA = Path(__file__).with_name("schema.sql")
_write_lock = threading.Lock()


@contextmanager
def connect(db_path: Path | None = None):
    path = db_path or config.DB_PATH
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


def init(db_path: Path | None = None) -> None:
    with connect(db_path) as conn:
        conn.execute("PRAGMA journal_mode = WAL")
        conn.executescript(SCHEMA.read_text())


def _upsert_site(conn, site: dict) -> None:
    conn.execute(
        "INSERT INTO sites (id, name, lat, lon, huc, meta_json) VALUES (?, ?, ?, ?, ?, ?) "
        "ON CONFLICT(id) DO UPDATE SET name=excluded.name, lat=excluded.lat, lon=excluded.lon, "
        "huc=excluded.huc, meta_json=excluded.meta_json",
        (site["id"], site.get("name") or site["id"], site["lat"], site["lon"], site.get("huc"),
         json.dumps({"state": site.get("state"), "country": site.get("country"), "kind": site.get("kind")})))


def save_snapshot(snap: dict, db_path: Path | None = None) -> None:
    """Persist a snapshot: site, observations, forecasts, rule results, and the snapshot itself."""
    from ..service import worst_level

    site, fetched = snap["site"], snap["fetched_at"]
    sid = site["id"]
    usgs_url = (snap["sources"].get("usgs") or {}).get("url")
    obs = [(sid, "usgs", r["name"], r["time"], r["value"], r["unit"], r.get("approval"), fetched, usgs_url)
           for r in snap["readings"]]
    model = snap.get("model")
    model_url = (snap["sources"].get("glofas") or {}).get("url")
    obs += [(sid, "open_meteo", "precip_mm", p["time"], p["mm"], "mm", None, fetched,
             snap["sources"]["open_meteo"]["url"]) for p in snap["weather"]["precip"]]
    if snap.get("cyan"):
        c = snap["cyan"]
        obs.append((sid, "cyan", "cyan_cells_ml", c["time"], c["cells_ml"], "cells/mL", c.get("frequency"),
                    fetched, snap["sources"]["cyan"]["url"]))

    today = (datetime.fromisoformat(fetched) + timedelta(seconds=snap["weather"]["utc_offset_seconds"])).date().isoformat()
    issued_hour = fetched[:13] + ":00:00+00:00"  # Open-Meteo has no issue time; one row set per hour is plenty
    fc = []
    for d in snap["weather"]["days"]:
        for param, key, unit in (("precip_mm", "precip_mm", "mm"), ("air_tmax_c", "tmax_c", "degC"),
                                 ("wind_max_kmh", "wind_max_kmh", "km/h")):
            fc.append((sid, "open_meteo", param, issued_hour, d["date"], d[key], unit))
    if model:
        for r in model["series"]:
            row = (sid, "glofas", "discharge_m3s")
            if r["date"] <= today:  # modelled "now" and past days: stored as observations, flagged as model
                obs.append((*row, r["date"], r["m3s"], "m3/s", "model", fetched, model_url))
            else:
                fc.append((*row, issued_hour, r["date"], r["m3s"], "m3/s"))
    g = snap.get("gauge")
    if g and g["forecast"]:
        fc += [(sid, "nwps", "stage_ft", g["forecast_issued"] or issued_hour, f["time"], f["stage"], g["stage_unit"])
               for f in g["forecast"]]

    rr = [(sid, r["id"], today, r["level"], json.dumps(r["because"]), fetched) for r in snap["now"]]
    for day in snap["outlook"]:
        rr += [(sid, r["id"], day["date"], r["level"], json.dumps(r["because"]), fetched) for r in day["results"]]

    with _write_lock, connect(db_path) as conn:
        _upsert_site(conn, site)
        conn.executemany("INSERT OR IGNORE INTO observations VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)", obs)
        conn.executemany("INSERT OR REPLACE INTO forecasts VALUES (?, ?, ?, ?, ?, ?, ?)", fc)
        conn.executemany("INSERT OR REPLACE INTO rule_results VALUES (?, ?, ?, ?, ?, ?)", rr)
        conn.execute("INSERT OR REPLACE INTO snapshots VALUES (?, ?, ?, ?)",
                     (sid, fetched, worst_level(snap["now"]), json.dumps(snap)))


def get_snapshot(site_id: str, max_age_s: float, db_path: Path | None = None) -> dict | None:
    with connect(db_path) as conn:
        row = conn.execute("SELECT fetched_at, json FROM snapshots WHERE site_id = ?", (site_id,)).fetchone()
    if not row:
        return None
    age = (datetime.now(timezone.utc) - datetime.fromisoformat(row["fetched_at"])).total_seconds()
    return json.loads(row["json"]) if age <= max_age_s else None


def drop_snapshot(site_id: str, db_path: Path | None = None) -> None:
    """Forget a site's stored snapshot so the next request rebuilds it (e.g. after a new field sample)."""
    with _write_lock, connect(db_path) as conn:
        conn.execute("DELETE FROM snapshots WHERE site_id = ?", (site_id,))


def watchlist(db_path: Path | None = None) -> list[dict]:
    with connect(db_path) as conn:
        rows = conn.execute(
            "SELECT w.site_id, w.added_at, s.name, s.lat, s.lon, s.meta_json, n.fetched_at, n.worst_level, n.json "
            "FROM watchlist w JOIN sites s ON s.id = w.site_id LEFT JOIN snapshots n ON n.site_id = w.site_id "
            "ORDER BY s.name").fetchall()
    summaries = latest_summaries([r["site_id"] for r in rows if r["json"]], db_path)
    out = []
    for r in rows:
        now = json.loads(r["json"])["now"] if r["json"] else []
        meta = json.loads(r["meta_json"] or "{}")
        out.append({"id": r["site_id"], "name": r["name"], "lat": r["lat"], "lon": r["lon"],
                    "state": meta.get("state"), "country": meta.get("country"),
                    "added_at": r["added_at"], "fetched_at": r["fetched_at"], "worst_level": r["worst_level"],
                    "levels": {x["id"]: x["level"] for x in now}, "summary": summaries.get(r["site_id"])})
    return out


def latest_levels(site_ids: list[str], db_path: Path | None = None) -> dict[str, dict]:
    """{site_id: {"worst_level", "fetched_at"}} for sites that have a stored snapshot."""
    if not site_ids:
        return {}
    with connect(db_path) as conn:
        rows = conn.execute(f"SELECT site_id, worst_level, fetched_at FROM snapshots WHERE site_id IN "
                            f"({','.join('?' * len(site_ids))})", site_ids).fetchall()
    return {r["site_id"]: {"worst_level": r["worst_level"], "fetched_at": r["fetched_at"]} for r in rows}


_summary_cache: dict[tuple[str, str], dict] = {}


def latest_summaries(site_ids: list[str], db_path: Path | None = None) -> dict[str, dict]:
    """{site_id: service.summarize(snapshot)} for sites with a stored snapshot. Cached per (site, fetched_at)."""
    from ..service import summarize

    if not site_ids:
        return {}
    with connect(db_path) as conn:
        rows = conn.execute(f"SELECT site_id, fetched_at FROM snapshots WHERE site_id IN "
                            f"({','.join('?' * len(site_ids))})", site_ids).fetchall()
        out = {}
        for r in rows:
            key = (r["site_id"], r["fetched_at"])
            if key not in _summary_cache:
                snap = json.loads(conn.execute("SELECT json FROM snapshots WHERE site_id = ?", (r["site_id"],)).fetchone()[0])
                for old in [k for k in _summary_cache if k[0] == r["site_id"]]:
                    del _summary_cache[old]
                _summary_cache[key] = summarize(snap)
            out[r["site_id"]] = _summary_cache[key]
    return out


def snapshot_age_s(site_id: str, db_path: Path | None = None) -> float | None:
    with connect(db_path) as conn:
        row = conn.execute("SELECT fetched_at FROM snapshots WHERE site_id = ?", (site_id,)).fetchone()
    return None if not row else (datetime.now(timezone.utc) - datetime.fromisoformat(row["fetched_at"])).total_seconds()


def watch(site: dict, db_path: Path | None = None) -> None:
    with _write_lock, connect(db_path) as conn:
        _upsert_site(conn, site)
        conn.execute("INSERT OR IGNORE INTO watchlist VALUES (?, ?)",
                     (site["id"], datetime.now(timezone.utc).isoformat()))


def unwatch(site_id: str, db_path: Path | None = None) -> None:
    with _write_lock, connect(db_path) as conn:
        conn.execute("DELETE FROM watchlist WHERE site_id = ?", (site_id,))


def watched_ids(db_path: Path | None = None) -> list[str]:
    with connect(db_path) as conn:
        return [r[0] for r in conn.execute("SELECT site_id FROM watchlist")]


def counts(db_path: Path | None = None) -> dict:
    with connect(db_path) as conn:
        return {t: conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
                for t in ("sites", "observations", "forecasts", "rule_results", "watchlist", "field_sites",
                          "field_samples")}
