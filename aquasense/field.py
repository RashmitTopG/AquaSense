"""Field samples: your own measurements (test kits, Secchi disk, lab results), joined to weather, river flow and
satellite passes on the same date. This is the module that turns AquaSense into a data-collection tool for a paper.

Pure functions live here (catalog, validation, derived values, context from a weather payload, CSV). Network calls are
in compute_context(); storage is in db/field_store.py.
"""
from __future__ import annotations

import csv
import io
import math
import re
from datetime import date, datetime, timedelta, timezone

from . import config

# ------------------------------------------------------------------ parameters
# name: (label, unit, group, min, max, note). Names match the facts the rules use, so a sample feeds the rules as-is.
PARAMS: dict[str, tuple] = {
    "water_temp_c": ("Water temperature", "°C", "Physical", -2, 45, "Thermometer, 10-30 cm below the surface"),
    "secchi_cm": ("Secchi depth", "cm", "Physical", 0, 3000, "Depth where the disk disappears (mean of down/up)"),
    "secchi_bottom": ("Secchi disk hit bottom", "0/1", "Physical", 0, 1, "1 if the disk was still visible on the bottom"),
    "turbidity_ntu": ("Turbidity", "NTU", "Physical", 0, 4000, "Turbidity tube or meter"),
    "forel_ule": ("Forel-Ule colour", "1-21", "Physical", 1, 21, "Colour scale index (1 blue ... 21 brown)"),
    "ph": ("pH", "", "Chemical", 0, 14, "Strip or meter"),
    "do_mg_l": ("Dissolved oxygen", "mg/L", "Chemical", 0, 25, "Drop-test kit or meter"),
    "ec_us_cm": ("Electrical conductivity", "µS/cm", "Chemical", 0, 100000, "Meter, at 25 °C"),
    "tds_mg_l": ("Total dissolved solids", "mg/L", "Chemical", 0, 100000, "TDS pen"),
    "nitrate_no3_mg_l": ("Nitrate", "mg/L as NO₃", "Chemical", 0, 500, "Strip/kit; note: as NO₃, not as N"),
    "phosphate_po4_mg_l": ("Phosphate", "mg/L as PO₄", "Chemical", 0, 100, "Kit; note: as PO₄, not as P"),
    "ammonia_n_mg_l": ("Ammonia (total)", "mg/L as N", "Chemical", 0, 200, "Kit; total ammonia as N"),
    "hardness_mg_l": ("Total hardness", "mg/L as CaCO₃", "Chemical", 0, 5000, "Strip/kit"),
    "bod_mg_l": ("BOD (5-day, 20 °C)", "mg/L", "Lab", 0, 1000, "Lab"),
    "cod_mg_l": ("COD", "mg/L", "Lab", 0, 5000, "Lab"),
    "total_coliform_mpn": ("Total coliform", "MPN/100 mL", "Lab", 0, 1e9, "Lab"),
    "fecal_coliform_mpn": ("Faecal coliform", "MPN/100 mL", "Lab", 0, 1e9, "Lab"),
    "sar": ("Sodium adsorption ratio", "", "Lab", 0, 200, "Lab"),
    "boron_mg_l": ("Boron", "mg/L", "Lab", 0, 100, "Lab"),
    "h2s_positive": ("H₂S strip test", "0/1", "Indicators", 0, 1, "1 = turned black within 24-48 h (faecal contamination)"),
    "odour": ("Odour", "0-3", "Indicators", 0, 3, "0 none, 1 faint, 2 clear, 3 strong (sewage/rotten)"),
    "floating_waste": ("Floating waste", "0-3", "Indicators", 0, 3, "0 none, 1 a little, 2 a lot, 3 covered"),
    "foam": ("Foam", "0/1", "Indicators", 0, 1, "1 if detergent-like foam is present"),
    "dead_fish": ("Dead fish", "0/1", "Indicators", 0, 1, "1 if dead fish were seen"),
}
DERIVED = {"free_ammonia_n_mg_l": ("Free (un-ionised) ammonia", "mg/L as N")}
METHODS = {"field_kit": "Field kit / strips", "meter": "Handheld meter", "lab": "Laboratory"}
WATER_BODIES = ["river", "lake", "reservoir", "pond", "canal", "estuary", "coastal", "other"]
FLOWING = {"river", "canal", "estuary"}  # get a modelled-flow cell from GloFAS
MAX_AGE_DAYS = 7          # samples older than this no longer feed the live rules (weekly sampling)
CONTEXT_WINDOW_DAYS = 30  # weather history pulled before each sample (enough for the dry-spell rule)
DEFAULT_TZ = timezone(timedelta(hours=5, minutes=30))  # IST: times without an offset are read as Indian time


def catalog() -> dict:
    return {
        "params": [{"name": k, "label": v[0], "unit": v[1], "group": v[2], "min": v[3], "max": v[4], "note": v[5]}
                   for k, v in PARAMS.items()],
        "derived": [{"name": k, "label": v[0], "unit": v[1]} for k, v in DERIVED.items()],
        "methods": METHODS, "water_bodies": WATER_BODIES, "max_age_days": MAX_AGE_DAYS,
    }


class FieldError(ValueError):
    """A sample or site that fails validation. The message is shown to the user."""


def clean_values(raw: dict) -> dict:
    """Numbers only, known parameters only, inside plausible ranges. Empty strings are dropped."""
    out = {}
    for k, v in (raw or {}).items():
        if v is None or (isinstance(v, str) and not v.strip()):
            continue
        if k not in PARAMS:
            raise FieldError(f"unknown parameter {k!r}")
        try:
            x = float(v)
        except (TypeError, ValueError):
            raise FieldError(f"{PARAMS[k][0]}: {v!r} is not a number")
        if math.isnan(x) or math.isinf(x):
            raise FieldError(f"{PARAMS[k][0]}: not a number")
        lo, hi = PARAMS[k][3], PARAMS[k][4]
        if not lo <= x <= hi:
            raise FieldError(f"{PARAMS[k][0]}: {x:g} is outside {lo:g}-{hi:g} {PARAMS[k][1]}".rstrip())
        out[k] = x
    return out


def derive(values: dict) -> dict:
    """Free (un-ionised) ammonia from total ammonia, pH and temperature (Emerson et al. 1975):
    pKa = 0.09018 + 2729.92 / T(K);  fraction NH3 = 1 / (1 + 10^(pKa - pH))."""
    out = {}
    n, ph, t = values.get("ammonia_n_mg_l"), values.get("ph"), values.get("water_temp_c")
    if n is not None and ph is not None and t is not None:
        pka = 0.09018 + 2729.92 / (t + 273.15)
        out["free_ammonia_n_mg_l"] = round(n / (1 + 10 ** (pka - ph)), 4)
    return out


def parse_time(s: str) -> datetime:
    """'2027-03-04T10:45', '2027-03-04 10:45', '2027-03-04T10:45+05:30' or a date. No offset = Indian time.
    Returned in Indian time whatever offset came in."""
    s = (s or "").strip().replace(" ", "T", 1)
    if not s:
        raise FieldError("sampled_at is required")
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", s):
        s += "T12:00"
    try:
        t = datetime.fromisoformat(s.replace("Z", "+00:00"))
    except ValueError:
        raise FieldError(f"sampled_at {s!r} is not a date/time like 2027-03-04 10:45")
    if t.tzinfo is None:
        t = t.replace(tzinfo=DEFAULT_TZ)
    if t > datetime.now(timezone.utc) + timedelta(hours=1):
        raise FieldError("sampled_at is in the future")
    if t.year < 1990:
        raise FieldError("sampled_at is before 1990")
    return t.astimezone(DEFAULT_TZ)  # one offset for every stored time, so text order = time order


def india_season(d: date) -> str:
    """IMD seasons: winter (Jan-Feb), pre-monsoon (Mar-May), monsoon (Jun-Sep), post-monsoon (Oct-Dec)."""
    m = d.month
    if m in (1, 2):
        return "winter"
    if m in (3, 4, 5):
        return "pre-monsoon"
    if m in (6, 7, 8, 9):
        return "monsoon"
    return "post-monsoon"


def slugify(name: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
    return s[:50] or "site"


# ------------------------------------------------------------------ context (weather, flow, satellite on the sample date)
def weather_context(weather: dict, sampled_at: datetime) -> dict:
    """Rain before the sample time, the dry spell before it, and that day's weather, from an Open-Meteo range payload."""
    from .service import dry_days_before

    offset = timedelta(seconds=weather.get("utc_offset_seconds", 0))
    t_local = (sampled_at.astimezone(timezone.utc) + offset).replace(tzinfo=None)
    hourly = weather.get("hourly") or {}

    def rain_since(hours: int) -> float | None:
        vals = [p for t, p in zip(hourly.get("time", []), hourly.get("precipitation", []))
                if t_local - timedelta(hours=hours) < datetime.fromisoformat(t) <= t_local]
        if not vals or any(v is None for v in vals):
            return None
        return round(sum(vals), 1)

    out = {"rain_24h_mm": rain_since(24), "rain_48h_mm": rain_since(48), "rain_7d_mm": rain_since(168)}
    daily = weather.get("daily") or {}
    day = t_local.date().isoformat()
    if day in daily.get("time", []):
        i = daily["time"].index(day)
        out["air_tmax_c"] = daily["temperature_2m_max"][i]
        out["wind_max_kmh"] = daily["wind_speed_10m_max"][i]
        out["dry_days_before"] = dry_days_before(daily["time"], daily["precipitation_sum"], i)
    return {k: v for k, v in out.items() if v is not None}


def compute_context(site: dict, sampled_at: datetime) -> dict:
    """Everything AquaSense knows about the conditions at the sample: weather, modelled flow, satellite passes.

    Each part is optional: a failing source is recorded under "errors" and the rest is kept.
    """
    from .fetchers import glofas, open_meteo, sentinel2
    from .service import flow_facts

    local_day = sampled_at.astimezone(DEFAULT_TZ).date()
    ctx: dict = {"computed_at": datetime.now(timezone.utc).isoformat(), "season": india_season(local_day),
                 "local_date": local_day.isoformat(), "errors": {}}
    try:
        w = open_meteo.fetch_range(site["lat"], site["lon"],
                                   (local_day - timedelta(days=CONTEXT_WINDOW_DAYS)).isoformat(), local_day.isoformat())
        ctx["weather"] = weather_context(w, sampled_at)
    except Exception as err:  # noqa: BLE001
        ctx["errors"]["weather"] = f"{type(err).__name__}: {err}"[:200]
    if site.get("model_lat") is not None:
        try:
            climate = glofas.fetch_climate(site["model_lat"], site["model_lon"])
            q = climate.get(local_day.isoformat())
            if q is None:  # today: the record ends yesterday
                recent = glofas.fetch_recent(site["model_lat"], site["model_lon"], past_days=7, forecast_days=1)
                q = next((r["m3s"] for r in recent if r["date"] == local_day.isoformat()), None)
            if q is not None:
                ctx["flow"] = {"discharge_m3s": q, **flow_facts(q, local_day.isoformat(), climate), "modelled": True}
        except Exception as err:  # noqa: BLE001
            ctx["errors"]["flow"] = f"{type(err).__name__}: {err}"[:200]
    try:
        ctx["sentinel2"] = sentinel2.matchup(site["lat"], site["lon"], sampled_at)
    except Exception as err:  # noqa: BLE001
        ctx["errors"]["sentinel2"] = f"{type(err).__name__}: {err}"[:200]
    return ctx


def context_facts(ctx: dict | None) -> dict:
    """The facts the rules can use from a sample's context (weather + flow only: what you'd know without measuring)."""
    if not ctx:
        return {}
    out = {k: v for k, v in (ctx.get("weather") or {}).items()
           if k in ("rain_48h_mm", "air_tmax_c", "wind_max_kmh", "dry_days_before")}
    flow = ctx.get("flow") or {}
    for k in ("flow_pct_all", "flow_pct_season"):
        if flow.get(k) is not None:
            out[k] = flow[k]
    return out


def merge_recent(samples: list[dict], now: datetime, max_age_days: float = MAX_AGE_DAYS) -> tuple[dict, dict]:
    """Facts from samples taken in the last max_age_days: the newest value per parameter, lab beating field kits on
    the same local day. Returns (facts, {param: sample_id}) so the UI can say where each value came from."""
    rank = {"lab": 2, "meter": 1, "field_kit": 0}
    recent = [s for s in samples
              if timedelta(0) <= now - datetime.fromisoformat(s["sampled_at"]) <= timedelta(days=max_age_days)]
    recent.sort(key=lambda s: (s["sampled_at"][:10], rank.get(s["method"], 0), s["sampled_at"]))
    facts, origin = {}, {}
    for s in recent:  # later (and, within a day, better-method) samples overwrite earlier ones
        for k, v in {**s["values"], **(s.get("derived") or {})}.items():
            facts[k] = v
            origin[k] = s["id"]
    return facts, origin


# ------------------------------------------------------------------ CSV
SITE_COLS = ["site_id", "site_name", "lat", "lon", "water_body"]
SAMPLE_COLS = ["sampled_at", "method", "kit", "observer"]


EXAMPLE_NOTE = "example row (ignored on import)"


def template_csv() -> str:
    """Header + one example row. The example row is skipped on import, so the template can be filled in place."""
    example = {"site_name": "Pashan Lake (north bank)", "lat": "18.5363", "lon": "73.7808", "water_body": "lake",
               "sampled_at": "2027-03-06 10:40", "method": "field_kit", "kit": "strips brand X, lot 123",
               "observer": "team A", "water_temp_c": "27.5", "secchi_cm": "45", "secchi_bottom": "0", "forel_ule": "16",
               "ph": "8.0", "do_mg_l": "5.5", "nitrate_no3_mg_l": "10", "phosphate_po4_mg_l": "0.5",
               "ammonia_n_mg_l": "0.5", "h2s_positive": "1", "odour": "1", "floating_waste": "1", "foam": "0",
               "dead_fish": "0", "notes": EXAMPLE_NOTE}
    cols = SITE_COLS + SAMPLE_COLS + list(PARAMS) + ["notes"]
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(cols)
    w.writerow([example.get(c, "") for c in cols])
    return buf.getvalue()


def parse_csv(text: str) -> list[dict]:
    """Rows as dicts with 'site' fields, 'sample' fields and 'values'. Raises FieldError with the row number."""
    reader = csv.DictReader(io.StringIO(text.lstrip("﻿")))
    if not reader.fieldnames or "sampled_at" not in reader.fieldnames:
        raise FieldError("CSV needs a header row with at least sampled_at (download the template)")
    unknown = [c for c in reader.fieldnames if c and c not in SITE_COLS + SAMPLE_COLS + list(PARAMS) + ["notes"]]
    if unknown:
        raise FieldError(f"unknown columns: {', '.join(unknown)}")
    rows = []
    for n, row in enumerate(reader, start=2):
        if not any((v or "").strip() for v in row.values()) or (row.get("notes") or "").strip() == EXAMPLE_NOTE:
            continue
        try:
            method = (row.get("method") or "field_kit").strip() or "field_kit"
            if method not in METHODS:
                raise FieldError(f"method must be one of {', '.join(METHODS)}")
            values = clean_values({k: row.get(k) for k in PARAMS})
            if not values:
                raise FieldError("no measurements in this row")
            site = {k: (row.get(k) or "").strip() for k in SITE_COLS}
            if not site["site_id"] and not site["site_name"]:
                raise FieldError("give site_id or site_name (plus lat and lon for a new site)")
            rows.append({"line": n, "site": site,
                         "sample": {"sampled_at": parse_time(row["sampled_at"]).isoformat(), "method": method,
                                    "kit": (row.get("kit") or "").strip(), "observer": (row.get("observer") or "").strip(),
                                    "notes": (row.get("notes") or "").strip()},
                         "values": values})
        except FieldError as err:
            raise FieldError(f"line {n}: {err}") from None
    if not rows:
        raise FieldError("the CSV has no data rows")
    return rows


def export_rows(samples: list[dict], sites: dict[str, dict]) -> tuple[list[str], list[list]]:
    """One wide row per sample: site, sample, measurements, derived values, context, CPCB class and rule levels.

    rule_<id> = the rule's level using everything measured; wx_<id> = the level from weather + flow alone (what
    AquaSense would have said without a sample). Comparing the two is the core evaluation for a paper.
    """
    from .rules import cpcb
    from .rules.engine import evaluate_all, load_rules

    rules = load_rules()
    rule_ids = [r["id"] for r in rules]
    header = (["sample_id", "site_id", "site_name", "water_body", "lat", "lon", "sampled_at", "local_date", "season",
               "method", "kit", "observer"] + list(PARAMS) + list(DERIVED)
              + ["rain_24h_mm", "rain_48h_mm", "rain_7d_mm", "dry_days_before", "air_tmax_c", "wind_max_kmh",
                 "discharge_m3s_model", "flow_pct_season_model", "s2_scene_id", "s2_datetime", "s2_cloud_pct",
                 "s2_hours_from_sample", "cpcb_best_class", "cpcb_bathing"]
              + [f"rule_{i}" for i in rule_ids] + [f"wx_{i}" for i in rule_ids] + ["notes", "photo"])
    out = []
    for s in samples:
        site = sites.get(s["site_id"], {})
        ctx = s.get("context") or {}
        w, fl = ctx.get("weather") or {}, ctx.get("flow") or {}
        s2 = (ctx.get("sentinel2") or {}).get("closest") or {}
        measured = {**s["values"], **(s.get("derived") or {})}
        cls = cpcb.classify(measured)
        full = {r["id"]: r["level"] for r in evaluate_all({**context_facts(ctx), **measured}, rules)}
        wx = {r["id"]: r["level"] for r in evaluate_all(context_facts(ctx), rules)}
        local = datetime.fromisoformat(s["sampled_at"]).astimezone(DEFAULT_TZ).date()
        out.append([s["id"], s["site_id"], site.get("name"), site.get("water_body"), site.get("lat"), site.get("lon"),
                    s["sampled_at"], local.isoformat(), india_season(local), s["method"], s.get("kit"),
                    s.get("observer")]
                   + [s["values"].get(k) for k in PARAMS] + [(s.get("derived") or {}).get(k) for k in DERIVED]
                   + [w.get("rain_24h_mm"), w.get("rain_48h_mm"), w.get("rain_7d_mm"), w.get("dry_days_before"),
                      w.get("air_tmax_c"), w.get("wind_max_kmh"), fl.get("discharge_m3s"), fl.get("flow_pct_season"),
                      s2.get("id"), s2.get("datetime"), s2.get("cloud_pct"), s2.get("hours_from_sample"),
                      cls["best_class"] or "", cls["bathing"]["status"]]
                   + [full[i] for i in rule_ids] + [wx[i] for i in rule_ids] + [s.get("notes"), s.get("photo")])
    return header, out


def to_csv(header: list[str], rows: list[list]) -> str:
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(header)
    for r in rows:
        w.writerow(["" if v is None else v for v in r])
    return buf.getvalue()


PHOTO_DIR = config.DB_PATH.parent / "photos"  # next to the database (data/photos by default)
