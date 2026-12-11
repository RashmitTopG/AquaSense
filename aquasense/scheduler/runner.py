"""Keep watched sites fresh: rebuild and store each one's snapshot every few minutes.

The MVP runs this as a daemon thread inside the API process (no extra infrastructure). Run it on its own with
    python -m aquasense.scheduler            # loop forever
    python -m aquasense.scheduler --once     # one pass, e.g. from cron
"""
from __future__ import annotations

import logging
import os
import threading
import time

from .. import service
from ..db import store
from ..fetchers import usgs

log = logging.getLogger("aquasense.scheduler")

INTERVAL_S = int(os.environ.get("AQUASENSE_REFRESH_SECONDS") or 900)
PRESET_MAX_AGE_S = 3600  # featured rivers are rebuilt when their snapshot is older than this
# Seeded on first run so the map has something to show; the design doc suggests starting with one region.
CHART_PREF = ["discharge_cfs", "gage_height_ft", "turbidity_fnu", "water_temp_c"]  # same order as web/app.js
DEFAULT_WATCHLIST = ["USGS-01646500",  # Potomac River at Little Falls, DC
                     "USGS-04193500",  # Maumee River at Waterville, OH (Lake Erie bloom hotspot)
                     "USGS-01578310"]  # Susquehanna River at Conowingo, MD (Chesapeake Bay inflow)


def seed_defaults() -> None:
    if store.watched_ids():
        return
    for sid in DEFAULT_WATCHLIST:
        try:
            store.watch(usgs.fetch_site(sid))
        except Exception as err:  # noqa: BLE001
            log.warning("could not seed %s: %s", sid, err)


def refresh_all() -> dict:
    ok, failed = 0, {}
    for sid in store.watched_ids():
        try:
            snap = service.build_snapshot(sid)
            store.save_snapshot(snap)
            ok += 1
        except Exception as err:  # noqa: BLE001
            failed[sid] = f"{type(err).__name__}: {err}"
            log.warning("refresh %s failed: %s", sid, err)
            continue
        try:  # warm the history cache the site page's chart will ask for (USGS takes ~10 s cold)
            fresh = {r["name"] for r in snap["readings"] if r["fresh"]}
            param = next((p for p in CHART_PREF if p in fresh), None)
            if param:
                usgs.fetch_history(sid, usgs.CODE_BY_NAME[param], days=7)
        except Exception as err:  # noqa: BLE001 - the snapshot is saved; a cold chart is only slower
            log.info("history warm-up for %s failed: %s", sid, err)
    # Featured rivers: keep a recent snapshot of each so the home page and map can show live status without the
    # user opening every river. Model data changes slowly, so an hour is fresh enough.
    watched = set(store.watched_ids())
    for p in service.presets():
        if p["id"] in watched:
            continue
        age = store.snapshot_age_s(p["id"])
        if age is not None and age < PRESET_MAX_AGE_S:
            continue
        try:
            store.save_snapshot(service.build_snapshot(p["id"]))
            ok += 1
        except Exception as err:  # noqa: BLE001
            failed[p["id"]] = f"{type(err).__name__}: {err}"
            log.warning("refresh %s failed: %s", p["id"], err)
    log.info("refreshed %d site(s), %d failed", ok, len(failed))
    try:  # field samples imported from CSV get their weather/flow/satellite context here if the import's own pass failed
        filled = service.fill_missing_context()
        if filled:
            log.info("filled context for %d field sample(s)", filled)
    except Exception as err:  # noqa: BLE001
        log.warning("field context fill failed: %s", err)
    return {"ok": ok, "failed": failed}


def run_forever(stop: threading.Event, interval_s: int = INTERVAL_S) -> None:
    while not stop.is_set():
        started = time.monotonic()
        refresh_all()
        stop.wait(max(5.0, interval_s - (time.monotonic() - started)))


def start_background(interval_s: int = INTERVAL_S) -> threading.Event:
    stop = threading.Event()
    threading.Thread(target=run_forever, args=(stop, interval_s), name="aquasense-scheduler", daemon=True).start()
    return stop
