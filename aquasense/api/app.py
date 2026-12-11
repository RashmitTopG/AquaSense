"""AquaSense JSON API + the static map page.

    .venv/bin/uvicorn aquasense.api.app:app --reload        # then open http://127.0.0.1:8000
    Interactive API docs: http://127.0.0.1:8000/docs
"""
from __future__ import annotations

import logging
import os
import re
import urllib.error
from contextlib import asynccontextmanager

import base64
import binascii
import threading

from fastapi import Body, FastAPI, HTTPException, Path, Query, Request
from fastapi.responses import FileResponse, PlainTextResponse, Response
from fastapi.staticfiles import StaticFiles

from .. import __version__, config, field, oxygen, service
from ..db import field_store, store
from ..fetchers import geocode, usgs
from ..rules.engine import load_config
from ..scheduler import runner

log = logging.getLogger("aquasense.api")

WEB_DIR = config.ROOT / "web"
SNAPSHOT_MAX_AGE_S = 600  # serve a stored snapshot if it's younger than this
# USGS-01646500 (US sensors), GEO-25.325_83.025 (global mode: a modelled river cell) or FIELD-pashan-lake (your samples)
SITE_ID = r"^(USGS-\d{4,20}|GEO-(-?\d{1,2}\.\d{1,3})_(-?\d{1,3}\.\d{1,3})|FIELD-[a-z0-9-]{1,60})$"
FIELD_ID = r"^FIELD-[a-z0-9-]{1,60}$"
CSV_MAX_BYTES = 5 * 1024 * 1024


@asynccontextmanager
async def lifespan(_app: FastAPI):
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")
    store.init()
    stop = None
    if os.environ.get("AQUASENSE_SCHEDULER", "1") != "0":
        runner.seed_defaults()
        stop = runner.start_background()
    yield
    if stop:
        stop.set()


app = FastAPI(title="AquaSense API", version=__version__, lifespan=lifespan,
              description="Water-quality context from free public APIs and transparent rules. No ML. "
                          "Thresholds are placeholders, not health guidance.")


def _upstream(err: Exception, what: str) -> HTTPException:
    if isinstance(err, LookupError) or (isinstance(err, urllib.error.HTTPError) and err.code == 404):
        return HTTPException(404, f"{what} not found")
    log.warning("upstream error for %s: %s", what, err)
    return HTTPException(502, f"upstream data source failed for {what}: {type(err).__name__}: {err}")


@app.get("/api/health")
def health():
    return {"ok": True, "version": __version__, "db": store.counts()}


@app.get("/api/rules", summary="The rules, the facts they use, and the activity weights")
def rules():
    return load_config()


@app.get("/api/sites", summary="USGS sites with recent continuous data in a bounding box (GeoJSON)")
def sites(bbox: str = Query(..., description="west,south,east,north in degrees", examples=["-77.5,38.7,-76.8,39.1"])):
    try:
        w, s, e, n = (float(x) for x in bbox.split(","))
    except ValueError:
        raise HTTPException(422, "bbox must be four numbers: west,south,east,north")
    if not (w < e and s < n):
        raise HTTPException(422, "bbox must have west < east and south < north")
    try:
        found = service.sites_in_bbox(w, s, e, n)
    except ValueError as err:
        raise HTTPException(422, str(err))
    except Exception as err:  # noqa: BLE001
        raise _upstream(err, "site search")
    watched = set(store.watched_ids())
    return {"type": "FeatureCollection", "features": [
        {"type": "Feature", "id": x["id"], "geometry": {"type": "Point", "coordinates": [x["lon"], x["lat"]]},
         "properties": {"id": x["id"], "name": x["name"], "params": x["params"], "quality": x["quality"],
                        "last": x["last"], "watched": x["id"] in watched}}
        for x in found]}


@app.get("/api/sites/{site_id}", summary="Full snapshot: readings, facts, risk now, outlook, activity scores, sources")
def site(site_id: str = Path(..., pattern=SITE_ID), refresh: bool = False):
    snap = None if refresh else store.get_snapshot(site_id, SNAPSHOT_MAX_AGE_S)
    if snap is None:
        try:
            snap = service.build_snapshot(site_id)
        except Exception as err:  # noqa: BLE001
            raise _upstream(err, f"site {site_id}")
        store.save_snapshot(snap)
    snap["watched"] = site_id in store.watched_ids()
    return snap


@app.get("/api/point", summary="Global mode: snap a point to the nearest modelled river and return its site id")
def point(lat: float = Query(..., ge=-90, le=90), lon: float = Query(..., ge=-180, le=180)):
    try:
        found = service.point_site(lat, lon)
    except Exception as err:  # noqa: BLE001
        raise _upstream(err, "river model")
    if not found:
        raise HTTPException(404, "No modelled river within about 10 km of this point. Try clicking closer to a river.")
    return found


@app.get("/api/presets", summary="Featured river points outside the US (global mode), with their last known level")
def get_presets():
    ids = [p["id"] for p in service.presets()]
    levels = store.latest_levels(ids)
    summaries = store.latest_summaries(ids)
    return {"sites": [{**p, **levels.get(p["id"], {}), "summary": summaries.get(p["id"])} for p in service.presets()]}


@app.get("/api/sites/{site_id}/history", summary="Hourly values for one parameter over recent days")
def history(site_id: str = Path(..., pattern=SITE_ID),
            parameter: str = Query("discharge_cfs", description="e.g. discharge_cfs, turbidity_fnu, water_temp_c"),
            days: int = Query(7, ge=1, le=30)):
    if not site_id.startswith("USGS-"):
        raise HTTPException(422, "history is only for USGS sensor sites; model sites carry their series in the snapshot")
    code = usgs.CODE_BY_NAME.get(parameter, parameter)
    if not re.fullmatch(r"\d{5}", code):
        raise HTTPException(422, f"unknown parameter {parameter!r}")
    try:
        points = usgs.fetch_history(site_id, code, days=days)
    except Exception as err:  # noqa: BLE001
        raise _upstream(err, f"history for {site_id}")
    return {"site_id": site_id, "parameter": parameter, "parameter_code": code, "days": days, "points": points}


@app.get("/api/search", summary="Find a place, lake or river (OpenStreetMap Nominatim, US only)")
def search(q: str = Query(..., min_length=2, max_length=120)):
    try:
        return {"results": geocode.search(q)}
    except Exception as err:  # noqa: BLE001
        raise _upstream(err, "search")


@app.get("/api/watchlist", summary="Watched sites with their latest risk levels")
def get_watchlist():
    return {"sites": store.watchlist()}


@app.post("/api/watchlist/{site_id}")
def add_watch(site_id: str = Path(..., pattern=SITE_ID)):
    try:
        store.watch(service.resolve_site(site_id))
    except Exception as err:  # noqa: BLE001
        raise _upstream(err, f"site {site_id}")
    return {"sites": store.watchlist()}


@app.delete("/api/watchlist/{site_id}")
def remove_watch(site_id: str = Path(..., pattern=SITE_ID)):
    store.unwatch(site_id)
    return {"sites": store.watchlist()}


# ------------------------------------------------------------------ field data (your own measurements)
def _field_error(err: Exception) -> HTTPException:
    if isinstance(err, field.FieldError):
        return HTTPException(422, str(err))
    if isinstance(err, LookupError):
        return HTTPException(404, str(err))
    return _upstream(err, "field data")


@app.get("/api/oxygen/model", summary="The dissolved-oxygen ML model: what it predicts, how it tested, and whether it's loaded")
def oxygen_model():
    return oxygen.info()


@app.post("/api/oxygen/estimate", summary="Estimate the yearly minimum dissolved oxygen from lab values (ML model)")
def oxygen_estimate(data: dict = Body(..., examples=[{
        "river": "Yamuna", "state": "Delhi", "year": 2024,
        "values": {"bod_mg_l": [8, 30], "temp_c": [15, 32], "ph": [7.2, 8.1], "cond_us_cm": [600, 1400],
                   "nitrate_n_mg_l": [0.5, 3], "fecal_coliform_mpn": 500000, "total_coliform_mpn": 2000000}}])):
    """Each value is a number (one reading) or [min, max] over a year. BOD, water temperature and pH are required.
    Nitrate is as N. The answer is an estimate, never a substitute for measuring DO."""
    try:
        year = data.get("year")
        return oxygen.estimate(data.get("values") or {}, river=data.get("river"), state=data.get("state"),
                               year=int(year) if year not in (None, "") else None)
    except oxygen.OxygenUnavailable as err:
        raise HTTPException(503, str(err))
    except (oxygen.OxygenInputError, ValueError, TypeError) as err:
        raise HTTPException(422, str(err))


@app.get("/api/field/params", summary="Field parameters, methods, water body types and the CPCB criteria")
def field_params():
    from ..rules import cpcb
    return {**field.catalog(), "cpcb": cpcb.load_criteria()}


@app.get("/api/field/sites", summary="Your field sites with sample counts")
def field_sites():
    return {"sites": field_store.list_sites()}


@app.post("/api/field/sites", status_code=201, summary="Create a field site (name, lat, lon, water_body, notes)")
def create_field_site(data: dict = Body(..., examples=[{"name": "Pashan Lake (north bank)", "lat": 18.5363,
                                                        "lon": 73.7808, "water_body": "lake"}])):
    try:
        return service.create_field_site(data)
    except Exception as err:  # noqa: BLE001
        raise _field_error(err)


@app.post("/api/field/sites/{site_id}/samples", status_code=201,
          summary="Add a sample. Weather, modelled flow and Sentinel-2 passes for that date are attached automatically")
def add_field_sample(site_id: str = Path(..., pattern=FIELD_ID), data: dict = Body(..., examples=[{
        "sampled_at": "2027-03-06 10:40", "method": "field_kit", "kit": "strips brand X lot 123", "observer": "team A",
        "values": {"water_temp_c": 27.5, "ph": 8.0, "secchi_cm": 45, "do_mg_l": 5.5}, "notes": ""}])):
    photo = None
    if data.get("photo"):
        b64 = str(data["photo"]).split(",", 1)[-1]  # accept a data: URL or bare base64
        if len(b64) > service.PHOTO_MAX_BYTES * 4 // 3 + 16:
            raise HTTPException(413, "photo is larger than 6 MB")
        try:
            photo = base64.b64decode(b64, validate=True)
        except (binascii.Error, ValueError):
            raise HTTPException(422, "photo must be base64 (or a data: URL)")
    try:
        sample = service.add_field_sample(site_id, data, photo)
    except Exception as err:  # noqa: BLE001
        raise _field_error(err)
    store.drop_snapshot(site_id)  # the site page must show the new sample at once
    return sample


@app.delete("/api/field/samples/{sample_id}", summary="Delete one sample (and its photo)")
def delete_field_sample(sample_id: int):
    s = field_store.delete_sample(sample_id)
    if not s:
        raise HTTPException(404, "sample not found")
    if s.get("photo"):
        (field.PHOTO_DIR / s["photo"]).unlink(missing_ok=True)
    store.drop_snapshot(s["site_id"])
    return {"deleted": sample_id}


@app.post("/api/field/import", summary="Import samples from CSV (send the file as the request body, text/csv)")
async def import_field(request: Request):
    raw = await request.body()
    if len(raw) > CSV_MAX_BYTES:
        raise HTTPException(413, "CSV is larger than 5 MB")
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise HTTPException(422, "CSV must be UTF-8 text")
    try:
        result = service.import_field_csv(text)
    except Exception as err:  # noqa: BLE001
        raise _field_error(err)
    for sid in {s["site_id"] for s in map(field_store.get_sample, result["sample_ids"]) if s}:
        store.drop_snapshot(sid)
    threading.Thread(target=service.fill_missing_context, name="field-context", daemon=True).start()
    return {**result, "context": "being added in the background (weather, modelled flow, Sentinel-2 passes)"}


@app.get("/api/field/template.csv", summary="CSV template for importing samples")
def field_template():
    return PlainTextResponse(field.template_csv(), media_type="text/csv",
                             headers={"Content-Disposition": 'attachment; filename="aquasense-field-template.csv"'})


@app.get("/api/field/export.csv", summary="Every sample as one wide CSV: measurements, context, CPCB class, rule levels")
def field_export(site_id: str | None = Query(None, pattern=FIELD_ID)):
    sites = {s["id"]: s for s in field_store.list_sites()}
    header, rows = field.export_rows(field_store.samples(site_id), sites)
    name = f"aquasense-field-{site_id or 'all'}.csv"
    return Response(field.to_csv(header, rows), media_type="text/csv",
                    headers={"Content-Disposition": f'attachment; filename="{name}"'})


@app.get("/api/field/sites/{site_id}/overpasses", summary="Recent Sentinel-2 passes and estimated next ones (plan sampling days)")
def field_overpasses(site_id: str = Path(..., pattern=FIELD_ID)):
    try:
        return service.field_overpasses(site_id)
    except Exception as err:  # noqa: BLE001
        raise _field_error(err)


@app.get("/api/field/photos/{name}", include_in_schema=False)
def field_photo(name: str = Path(..., pattern=r"^sample-\d+-[0-9a-f]{8}\.(jpg|png|webp)$")):
    path = field.PHOTO_DIR / name
    if not path.is_file():
        raise HTTPException(404, "photo not found")
    return FileResponse(path)


@app.get("/", include_in_schema=False)
def index():
    return FileResponse(WEB_DIR / "index.html")


app.mount("/", StaticFiles(directory=WEB_DIR), name="web")
