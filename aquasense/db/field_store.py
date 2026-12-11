"""Storage for field sites and field samples (SQLite, same database and conventions as store.py)."""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

from .store import _upsert_site, _write_lock, connect

SITE_COLS = "id, name, lat, lon, water_body, notes, model_lat, model_lon, created_at"


def _site(row) -> dict:
    d = dict(row)
    d.update({"kind": "field", "state": None, "country": None, "huc": None, "site_type_code": "FIELD",
              "site_type": f"{d['water_body'].capitalize()} (field measurements)"})
    return d


def _sample(row) -> dict:
    d = dict(row)
    d["values"] = json.loads(d.pop("values_json"))
    d["derived"] = json.loads(d.pop("derived_json") or "{}")
    ctx = d.pop("context_json")
    d["context"] = json.loads(ctx) if ctx else None
    return d


def unique_id(base: str, db_path: Path | None = None) -> str:
    with connect(db_path) as conn:
        taken = {r[0] for r in conn.execute("SELECT id FROM field_sites WHERE id = ? OR id LIKE ?", (base, f"{base}-%"))}
    if base not in taken:
        return base
    n = 2
    while f"{base}-{n}" in taken:
        n += 1
    return f"{base}-{n}"


def create_site(site: dict, db_path: Path | None = None) -> dict:
    row = {**site, "created_at": datetime.now(timezone.utc).isoformat()}
    with _write_lock, connect(db_path) as conn:
        _upsert_site(conn, {**row, "kind": "field"})
        conn.execute(f"INSERT INTO field_sites ({SITE_COLS}) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                     tuple(row.get(c) for c in SITE_COLS.split(", ")))
    return get_site(row["id"], db_path)


def get_site(site_id: str, db_path: Path | None = None) -> dict | None:
    with connect(db_path) as conn:
        row = conn.execute(f"SELECT {SITE_COLS} FROM field_sites WHERE id = ?", (site_id,)).fetchone()
    return _site(row) if row else None


def find_site_by_name(name: str, db_path: Path | None = None) -> dict | None:
    with connect(db_path) as conn:
        row = conn.execute(f"SELECT {SITE_COLS} FROM field_sites WHERE lower(name) = lower(?)", (name,)).fetchone()
    return _site(row) if row else None


def list_sites(db_path: Path | None = None) -> list[dict]:
    """Field sites with sample counts, the last sample time and the latest overall level (if a snapshot exists)."""
    with connect(db_path) as conn:
        rows = conn.execute(
            f"SELECT {', '.join('f.' + c for c in SITE_COLS.split(', '))}, COUNT(s.id) AS n_samples, "
            "MAX(s.sampled_at) AS last_sampled, n.worst_level, n.fetched_at "
            "FROM field_sites f LEFT JOIN field_samples s ON s.site_id = f.id "
            "LEFT JOIN snapshots n ON n.site_id = f.id GROUP BY f.id ORDER BY f.name").fetchall()
    return [{**_site({k: r[k] for k in SITE_COLS.split(", ")}), "n_samples": r["n_samples"],
             "last_sampled": r["last_sampled"], "worst_level": r["worst_level"], "fetched_at": r["fetched_at"]}
            for r in rows]


def add_sample(site_id: str, sample: dict, db_path: Path | None = None) -> dict:
    """sample: sampled_at (ISO), method, kit, observer, values, derived, notes, photo, context (optional)."""
    now = datetime.now(timezone.utc).isoformat()
    obs_source = f"field_{sample['method']}"
    with _write_lock, connect(db_path) as conn:
        cur = conn.execute(
            "INSERT INTO field_samples (site_id, sampled_at, method, kit, observer, values_json, derived_json, "
            "context_json, notes, photo, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (site_id, sample["sampled_at"], sample["method"], sample.get("kit"), sample.get("observer"),
             json.dumps(sample["values"]), json.dumps(sample.get("derived") or {}),
             json.dumps(sample["context"]) if sample.get("context") else None, sample.get("notes"),
             sample.get("photo"), now))
        sid = cur.lastrowid
        t_utc = datetime.fromisoformat(sample["sampled_at"]).astimezone(timezone.utc).isoformat()
        conn.executemany("INSERT OR REPLACE INTO observations VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                         [(site_id, obs_source, k, t_utc, v, None, f"sample {sid}", now, None)
                          for k, v in {**sample["values"], **(sample.get("derived") or {})}.items()])
    return get_sample(sid, db_path)


def set_context(sample_id: int, context: dict, db_path: Path | None = None) -> None:
    with _write_lock, connect(db_path) as conn:
        conn.execute("UPDATE field_samples SET context_json = ? WHERE id = ?", (json.dumps(context), sample_id))


def set_photo(sample_id: int, name: str, db_path: Path | None = None) -> None:
    with _write_lock, connect(db_path) as conn:
        conn.execute("UPDATE field_samples SET photo = ? WHERE id = ?", (name, sample_id))


def get_sample(sample_id: int, db_path: Path | None = None) -> dict | None:
    with connect(db_path) as conn:
        row = conn.execute("SELECT * FROM field_samples WHERE id = ?", (sample_id,)).fetchone()
    return _sample(row) if row else None


def samples(site_id: str | None = None, *, missing_context: bool = False, db_path: Path | None = None) -> list[dict]:
    """Samples, oldest first. site_id=None: every site."""
    q, args = "SELECT * FROM field_samples WHERE 1=1", []
    if site_id:
        q += " AND site_id = ?"
        args.append(site_id)
    if missing_context:
        q += " AND context_json IS NULL"
    with connect(db_path) as conn:
        rows = conn.execute(q + " ORDER BY sampled_at, id", args).fetchall()
    return [_sample(r) for r in rows]


def delete_sample(sample_id: int, db_path: Path | None = None) -> dict | None:
    s = get_sample(sample_id, db_path)
    if not s:
        return None
    t_utc = datetime.fromisoformat(s["sampled_at"]).astimezone(timezone.utc).isoformat()
    with _write_lock, connect(db_path) as conn:
        conn.execute("DELETE FROM field_samples WHERE id = ?", (sample_id,))
        conn.execute("DELETE FROM observations WHERE site_id = ? AND source = ? AND time = ? AND qualifier = ?",
                     (s["site_id"], f"field_{s['method']}", t_utc, f"sample {sample_id}"))
    return s
