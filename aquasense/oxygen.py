"""Dissolved-oxygen (DO) estimate from the ML model trained on CPCB river data (colab_oxygen_model/).

The model predicts a station's *yearly minimum* DO (mg/L) from the other lab values of the same visits:
water temperature, pH, conductivity, BOD, nitrate, coliform, plus river, state and year. A second model
flags "likely below 4 mg/L" (the CPCB minimum for classes C and D).

This module is optional. If scikit-learn/pandas are not installed or the model file is missing, `info()`
says why and `estimate()` raises OxygenUnavailable; the rest of AquaSense works as before.

Training data were yearly min/max ranges. A single sample (min == max) is outside what the model saw,
so estimates from one sample are marked `basis: "single"` and shown as rough.
"""
from __future__ import annotations

import json
import math
import os
import re
import threading
import warnings
from datetime import datetime, timedelta

from . import config

MODEL_DIR = config.ROOT / "colab_oxygen_model"
MODEL_PATH = config.ROOT / (os.environ.get("AQUASENSE_DO_MODEL") or "colab_oxygen_model/do_model.joblib")
METRICS_PATH = MODEL_PATH.with_name("metrics.json")
NO3_TO_N = 14.007 / 62.004  # field kits report nitrate as NO3; the model was trained on nitrate as N
WINDOW_DAYS = 365           # field samples from the last year form the yearly ranges

# model parameter -> (label, unit, plausible range). Same ranges the CPCB table builder used.
PARAMS = {
    "temp_c": ("Water temperature", "°C", 0, 45),
    "ph": ("pH", "", 4, 11),
    "cond_us_cm": ("Conductivity", "µS/cm", 5, 100000),
    "bod_mg_l": ("BOD", "mg/L", 0, 500),
    "nitrate_n_mg_l": ("Nitrate (as N)", "mg/L", 0, 200),
    "fecal_coliform_mpn": ("Faecal coliform", "MPN/100 mL", 0, 1e9),
    "total_coliform_mpn": ("Total coliform", "MPN/100 mL", 0, 1e9),
}
REQUIRED = ("bod_mg_l", "temp_c", "ph")  # without these the estimate is mostly guesswork
# field-sample parameter -> (model parameter, factor)
FIELD_MAP = {
    "water_temp_c": ("temp_c", 1.0), "ph": ("ph", 1.0), "ec_us_cm": ("cond_us_cm", 1.0),
    "bod_mg_l": ("bod_mg_l", 1.0), "nitrate_no3_mg_l": ("nitrate_n_mg_l", NO3_TO_N),
    "fecal_coliform_mpn": ("fecal_coliform_mpn", 1.0), "total_coliform_mpn": ("total_coliform_mpn", 1.0),
}
RIVER_ALIASES = {"CAUVERY": "Kaveri", "GANGES": "Ganga", "HOOGHLY": "Ganga", "HUGLI": "Ganga", "TAPTI": "Tapi",
                 "TISTA": "Teesta", "BRAHMAPUTRA": "Brahmaputra"}


class OxygenUnavailable(RuntimeError):
    """The model can't be used here (missing packages or file). The message says why."""


class OxygenInputError(ValueError):
    """Bad or insufficient inputs. The message is shown to the user."""


_lock = threading.Lock()
_state: dict = {}


def _load() -> dict:
    """Load the model once. Never raises: problems are kept in _state['reason']."""
    with _lock:
        if _state:
            return _state
        try:
            import joblib  # noqa: F401
            import numpy  # noqa: F401
            import pandas  # noqa: F401
            import sklearn
        except ImportError as err:
            _state.update(model=None, reason=f"ML packages not installed ({err.name}); see requirements.txt")
            return _state
        if not MODEL_PATH.exists():
            _state.update(model=None, reason=f"model file not found: {MODEL_PATH.relative_to(config.ROOT)}")
            return _state
        try:
            with warnings.catch_warnings(record=True) as caught:
                warnings.simplefilter("always")
                model = joblib.load(MODEL_PATH)
            mismatch = [str(w.message) for w in caught if "version" in str(w.message).lower()]
            reg = model["regressor"]
            enc = reg[0].named_transformers_["cat"]
            cats = dict(zip(["river", "state"], ([str(c) for c in cs] for cs in enc.categories_)))
            metrics = json.loads(METRICS_PATH.read_text()) if METRICS_PATH.exists() else {}
            _state.update(model=model, reason=None, sklearn=sklearn.__version__, version_warning=mismatch[:1] or None,
                          rivers=cats["river"], states=cats["state"], metrics=metrics)
        except Exception as err:  # noqa: BLE001 - a broken model file must not take the app down
            _state.update(model=None, reason=f"could not load the model: {type(err).__name__}: {err}"[:300])
        return _state


def reset() -> None:
    """Forget the loaded model (tests, or after replacing the file)."""
    with _lock:
        _state.clear()


def info() -> dict:
    """What the model is, how well it tested, and whether it's usable here."""
    s = _load()
    m = s.get("metrics") or {}
    us, uy = m.get("unseen_station") or {}, m.get("unseen_year") or {}
    return {
        "available": s.get("model") is not None, "reason": s.get("reason"),
        "target": "Yearly minimum dissolved oxygen (mg/L)", "low_do_threshold_mg_l": 4.0,
        "trained_on": "CPCB NWMP river tables 2016-2023 (colab_oxygen_model/cpcb_river_quality.csv)",
        "trained_rows": (s.get("model") or {}).get("trained_rows") if s.get("model") else m.get("rows"),
        "required": list(REQUIRED), "params": {k: {"label": v[0], "unit": v[1]} for k, v in PARAMS.items()},
        "rivers": s.get("rivers", []), "states": s.get("states", []),
        "sklearn": s.get("sklearn"), "version_warning": s.get("version_warning"),
        "scores": {
            "unseen_stations": us.get("model"), "low_do_flag_unseen_stations": us.get("low_do_classifier"),
            "unseen_years": uy.get("model"), "baseline_bod_only_unseen_stations": us.get("bod_linear"),
        } if m else None,
    }


def _range(v) -> tuple[float | None, float | None]:
    """A number, [min, max], {"min":, "max":} or None -> (min, max)."""
    if v is None:
        return None, None
    if isinstance(v, dict):
        lo, hi = v.get("min"), v.get("max")
    elif isinstance(v, (list, tuple)):
        if len(v) != 2:
            raise OxygenInputError("ranges must be [min, max]")
        lo, hi = v
    else:
        lo = hi = v
    try:
        lo = None if lo is None or lo == "" else float(lo)
        hi = None if hi is None or hi == "" else float(hi)
    except (TypeError, ValueError):
        raise OxygenInputError(f"{v!r} is not a number")
    if lo is None:
        lo = hi
    if hi is None:
        hi = lo
    return lo, hi


def clean_inputs(values: dict) -> dict:
    """{param: (min, max)} for known parameters, checked against plausible ranges."""
    out = {}
    for k, v in (values or {}).items():
        if k not in PARAMS:
            raise OxygenInputError(f"unknown parameter {k!r}; use one of {', '.join(PARAMS)}")
        lo, hi = _range(v)
        if lo is None:
            continue
        label, unit, a, b = PARAMS[k]
        for x in (lo, hi):
            if math.isnan(x) or math.isinf(x) or not a <= x <= b:
                raise OxygenInputError(f"{label}: {x:g} is outside {a:g}-{b:g} {unit}".rstrip())
        if lo > hi:
            raise OxygenInputError(f"{label}: min {lo:g} is above max {hi:g}")
        out[k] = (lo, hi)
    return out


def match_river(text: str | None, rivers: list[str]) -> str | None:
    up = (text or "").upper()
    for alias, name in RIVER_ALIASES.items():
        if re.search(rf"\b{alias}\b", up) and name in rivers:
            return name
    for name in rivers:
        if re.search(rf"\b{re.escape(name.upper())}\b", up):
            return name
    return None


def match_state(text: str | None, states: list[str]) -> str | None:
    up = re.sub(r"\s+", " ", (text or "").upper()).strip()
    if not up:
        return None
    if up in states:
        return up
    up = {"ORISSA": "ODISHA", "NCT OF DELHI": "DELHI", "NATIONAL CAPITAL TERRITORY OF DELHI": "DELHI"}.get(up, up)
    return up if up in states else next((s for s in states if re.search(rf"\b{re.escape(s)}\b", up)), None)


def _row(inputs: dict, river: str | None, state: str | None, year: int) -> dict:
    """The model's input columns, built exactly as train_do_model.features() builds them."""
    nan = float("nan")

    def lo(k):
        return inputs[k][0] if k in inputs else nan

    def hi(k):
        return inputs[k][1] if k in inputs else nan

    return {
        "temp_c_min": lo("temp_c"), "temp_c_max": hi("temp_c"), "ph_min": lo("ph"), "ph_max": hi("ph"),
        "nitrate_n_mg_l_min": lo("nitrate_n_mg_l"), "nitrate_n_mg_l_max": hi("nitrate_n_mg_l"),
        "log_cond_us_cm_min": math.log1p(lo("cond_us_cm")), "log_cond_us_cm_max": math.log1p(hi("cond_us_cm")),
        "log_bod_mg_l_min": math.log1p(lo("bod_mg_l")), "log_bod_mg_l_max": math.log1p(hi("bod_mg_l")),
        "log10_fecal_coliform_mpn_max": math.log10(max(hi("fecal_coliform_mpn"), 1)) if "fecal_coliform_mpn" in inputs else nan,
        "log10_total_coliform_mpn_max": math.log10(max(hi("total_coliform_mpn"), 1)) if "total_coliform_mpn" in inputs else nan,
        "temp_range": hi("temp_c") - lo("temp_c"), "year": float(year),
        "river": river or "unknown", "state": state or "unknown",
    }


def estimate(values: dict, *, river: str | None = None, state: str | None = None, year: int | None = None) -> dict:
    """Estimate the yearly minimum DO from lab values. `values`: {param: number | [min, max]} (see PARAMS)."""
    s = _load()
    if s.get("model") is None:
        raise OxygenUnavailable(s.get("reason") or "model unavailable")
    import pandas as pd

    inputs = clean_inputs(values)
    missing = [k for k in REQUIRED if k not in inputs]
    if missing:
        raise OxygenInputError("needs " + ", ".join(PARAMS[k][0] for k in missing) + " to estimate oxygen")
    river_used = match_river(river, s["rivers"]) if river else None
    state_used = match_state(state, s["states"]) if state else None
    year = int(year or datetime.now().year)
    model = s["model"]
    X = pd.DataFrame([_row(inputs, river_used, state_used, year)])[model["features"]]
    do_min = float(model["regressor"].predict(X)[0])
    clf = model["low_do_classifier"]
    prob = float(clf.predict_proba(X)[0][list(clf.classes_).index(True)]) if hasattr(clf, "predict_proba") else None
    single = all(lo == hi for lo, hi in inputs.values())
    return {
        "do_min_mg_l": round(max(do_min, 0.0), 1),
        "low_do_likely": bool(clf.predict(X)[0]), "low_do_probability": round(prob, 2) if prob is not None else None,
        "threshold_mg_l": model.get("low_do_threshold", 4.0),
        "basis": "single" if single else "range",
        "river": river_used, "state": state_used, "year": year,
        "river_known": river_used is not None, "state_known": state_used is not None,
        "inputs": {k: {"min": lo, "max": hi} for k, (lo, hi) in inputs.items()},
        "optional_missing": [k for k in PARAMS if k not in inputs and k not in REQUIRED],
    }


def from_field_samples(samples: list[dict], now: datetime, *, river_text: str | None = None,
                       state: str | None = None) -> dict:
    """The oxygen block for a field site: yearly ranges from samples in the last WINDOW_DAYS, then estimate().
    Always returns a dict with a `status`: ok | needs | unavailable | error."""
    s = _load()
    if s.get("model") is None:
        return {"status": "unavailable", "reason": s.get("reason")}
    recent = [x for x in samples if timedelta(0) <= now - datetime.fromisoformat(x["sampled_at"]) <= timedelta(days=WINDOW_DAYS)]
    ranges: dict[str, list[float]] = {}
    measured_do = []
    for x in recent:
        for k, v in x["values"].items():
            if k in FIELD_MAP:
                name, factor = FIELD_MAP[k]
                ranges.setdefault(name, []).append(v * factor)
            elif k == "do_mg_l":
                measured_do.append(v)
    values = {k: [min(v), max(v)] for k, v in ranges.items()}
    base = {"n_samples": len(recent), "window_days": WINDOW_DAYS,
            "measured_do_min": min(measured_do) if measured_do else None, "n_do_measured": len(measured_do)}
    missing = [PARAMS[k][0] for k in REQUIRED if k not in values]
    if missing:
        return {"status": "needs", "missing": missing, **base}
    try:
        year = max(datetime.fromisoformat(x["sampled_at"]).year for x in recent)
        us = (s.get("metrics") or {}).get("unseen_station") or {}
        accuracy = {"mae_mg_l": (us.get("model") or {}).get("mae_mg_l"),
                    "low_do_recall": (us.get("low_do_classifier") or {}).get("low_do_recall")}
        return {"status": "ok", **base, **estimate(values, river=river_text, state=state, year=year), "accuracy": accuracy}
    except (OxygenInputError, OxygenUnavailable) as err:
        return {"status": "error", "reason": str(err), **base}
