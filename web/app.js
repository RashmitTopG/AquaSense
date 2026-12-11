/* AquaSense web UI: plain JS + MapLibre. Talks only to our own /api. */
(function () {
  "use strict";

  // ---------------------------------------------------------------- constants
  const LEVELS = {
    low: { label: "Low", shape: "●" },
    elevated: { label: "Elevated", shape: "▲" },
    high: { label: "High", shape: "◆" },
    unknown: { label: "No data", shape: "○" },
  };
  const LEVEL_ORDER = ["unknown", "low", "elevated", "high"];
  const STATUS = {
    low: { word: "Looks normal", color: "#0aac23" },
    elevated: { word: "Some things to watch", color: "#fbb315" },
    high: { word: "High risk", color: "#dc3c3d" },
    unknown: { word: "Not enough data", color: "#9aa8b6" },
  };
  const VERDICT = { good: "Good", caution: "Caution", poor: "Poor", avoid: "Avoid", limited: "Not enough data" };
  const VERDICT_COLOR = { good: "#0aac23", caution: "#fbb315", poor: "#dc3c3d", avoid: "#dc3c3d", limited: "#9aa8b6" };
  const PENALTY = { low: 0, elevated: 0.5, high: 1, unknown: 0 }; // keep in step with aquasense/rules/scoring.py
  const RULE_ICON = { runoff: "🌧️", first_flush: "💧", sewage: "🧫", algal_bloom: "🦠", low_oxygen: "🐟", flood: "🌊", low_flow: "🏜️", cold_water: "🥶" };
  const FIELD_COLOR = "#7b3fe4";
  const CPCB_STATUS = { meets: { word: "Meets", icon: "✓" }, fails: { word: "Fails", icon: "✕" }, incomplete: { word: "Not enough data", icon: "?" } };
  const FIELD_CHART_PREF = ["secchi_cm", "turbidity_ntu", "do_mg_l", "ph", "water_temp_c", "fecal_coliform_mpn", "bod_mg_l"];
  const ACT_ICON = { swim: "🏊", paddle: "🛶", fish: "🎣" };

  const NAMES = {
    discharge_cfs: "Discharge", gage_height_ft: "Gage height", water_temp_c: "Water temperature",
    do_mg_l: "Dissolved oxygen", ph: "pH", spec_cond_us_cm: "Specific conductance", turbidity_fnu: "Turbidity",
    nitrate_mg_l: "Nitrate", stream_level_navd88_ft: "Water level (NAVD88)", chlorophyll_ug_l: "Chlorophyll",
    chlorophyll_rfu: "Chlorophyll (RFU)", phycocyanin_ug_l: "Phycocyanin", phycocyanin_rfu: "Phycocyanin (RFU)",
    rain_48h_mm: "Rain, 48 h", air_tmax_c: "Max air temp", wind_max_kmh: "Max wind",
    flood_stage_level: "Flood stage level", flood_forecast_level: "Forecast flood level",
    nws_flood_alert: "NWS flood alert level", cyan_cells_ml: "Satellite cyanobacteria",
    flow_pct_all: "Flow percentile (all days)", flow_pct_season: "Flow percentile (this time of year)",
    dry_days_before: "Dry days before the rain", free_ammonia_n_mg_l: "Free ammonia (as N)",
  };
  const FACT_UNITS = { rain_48h_mm: "mm", air_tmax_c: "°C", wind_max_kmh: "km/h", cyan_cells_ml: "cells/mL",
    water_temp_c: "°C", do_mg_l: "mg/L", turbidity_fnu: "FNU", flow_pct_all: "th pct", flow_pct_season: "th pct",
    dry_days_before: "days", turbidity_ntu: "NTU", secchi_cm: "cm", fecal_coliform_mpn: "MPN/100 mL",
    total_coliform_mpn: "MPN/100 mL", bod_mg_l: "mg/L", phosphate_po4_mg_l: "mg/L", free_ammonia_n_mg_l: "mg/L" };
  const CHART_PREF = ["discharge_cfs", "gage_height_ft", "turbidity_fnu", "water_temp_c", "do_mg_l", "spec_cond_us_cm"];
  const US_STATES = new Set("AL AK AZ AR CA CO CT DE DC FL GA HI ID IL IN IA KS KY LA ME MD MA MI MN MS MO MT NE NV NH NJ NM NY NC ND OH OK OR PA RI SC SD TN TX UT VT VA WA WV WI WY PR".split(" "));
  const US_BOXES = [[-125, 24, -66, 50], [-170, 51, -129, 72], [-161, 18.5, -154, 22.5], [-68, 17.5, -65, 18.6]];
  const REGIONS = {
    india: { bounds: [[68.0, 7.5], [97.5, 35.5]], label: "India" },
    us: { center: [-77.1, 38.95], zoom: 9.5, label: "USA" },
  };
  const SENSOR_ZOOM = 9;

  const state = {
    config: null, weights: null, watch: [], presets: [], current: null, chartParam: null,
    sitesCtl: null, lastBbox: null, mapReady: false, region: localStorage.getItem("aquasense.region") || "india",
    fieldCat: null, fieldSites: [], pick: null, fieldParam: null, sampleFormOpen: false,
    view: "home", levelFilter: null, stateFilter: null, nearMe: null, dayPick: 0, dayPickFor: null, expertOpen: false,
  };

  // ---------------------------------------------------------------- helpers
  const $ = (sel) => document.querySelector(sel);
  const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const fieldParam = (name) => state.fieldCat && state.fieldCat.params.find((p) => p.name === name);
  const pretty = (name) => NAMES[name] || (fieldParam(name) || {}).label || (/^\d{5}$/.test(name) ? `Parameter ${name}` : name.replace(/_/g, " "));
  const cleanUnit = (u) => (u || "").replace(/^_/, "").replace("ft^3/s", "ft³/s").replace("degC", "°C").replace("uS/cm", "µS/cm").replace("mg/l", "mg/L").replace("pH Units", "");
  const fmt = (v) => (typeof v === "number" ? Hydrograph.fmtNum(v) : esc(v));
  const ruleById = (id) => state.config.rules.find((r) => r.id === id);
  const shortTitle = (t) => t.split(" /")[0];
  const inUS = (lat, lon) => US_BOXES.some(([w, s, e, n]) => lon >= w && lon <= e && lat >= s && lat <= n);
  const boxOverlapsUS = (w, s, e, n) => US_BOXES.some(([bw, bs, be, bn]) => w <= be && e >= bw && s <= bn && n >= bs);

  function titleCase(name) {
    // USGS names come in CAPITALS: "POTOMAC RIVER NEAR WASH, DC LITTLE FALLS PUMP STA" -> "Potomac River Near Wash, DC Little Falls Pump Sta"
    if (!name || name !== name.toUpperCase()) return name;
    return name.toLowerCase().replace(/[a-z][a-z.']*/g, (w) => {
      const up = w.toUpperCase().replace(/\.$/, "");
      if (US_STATES.has(up) && w.length <= 3) return up;
      if (w === "nr") return "near";
      return w[0].toUpperCase() + w.slice(1);
    });
  }

  function ago(hours) {
    if (hours == null) return "";
    if (hours < 1) return `${Math.max(1, Math.round(hours * 60))} min ago`;
    if (hours < 48) return `${Math.round(hours)} h ago`;
    if (hours < 24 * 365) return `${Math.round(hours / 24)} d ago`;
    return `${(hours / 24 / 365).toFixed(1)} yr ago`;
  }
  const hoursSince = (iso) => (Date.now() - Date.parse(iso)) / 36e5;

  function pill(level, text) {
    const L = LEVELS[level] || LEVELS.unknown;
    return `<span class="pill lv-${esc(level)}"><span class="shape" aria-hidden="true">${L.shape}</span>${esc(text || L.label)}</span>`;
  }

  function describeCond(text) {
    // "rain_48h_mm = 34.2 >= 25"  ->  "Rain, 48 h 34.2 mm ≥ 25"
    const m = /^(\w+) = (\S+) (\S+) (\S+)$/.exec(text);
    if (!m) return esc(text);
    const op = { ">=": "≥", "<=": "≤", "<": "<", ">": ">", "==": "=" }[m[3]] || m[3];
    const u = FACT_UNITS[m[1]] ? ` ${FACT_UNITS[m[1]]}` : "";
    return `<code>${esc(pretty(m[1]))} ${esc(fmt(+m[2]))}${u} ${op} ${esc(m[4])}</code>`;
  }

  function overallLevel(results) {
    const skip = new Set(state.config.rules.filter((r) => r.in_overall === false).map((r) => r.id));
    return results.filter((r) => !skip.has(r.id)).reduce((w, r) => (LEVEL_ORDER.indexOf(r.level) > LEVEL_ORDER.indexOf(w) ? r.level : w), "unknown");
  }

  const ordinal = (n) => { const r = Math.round(n); const s = ["th", "st", "nd", "rd"]; const v = r % 100; return r + (s[(v - 20) % 10] || s[v] || s[0]); };

  async function api(path, opts) {
    const res = await fetch(path, opts);
    if (!res.ok) {
      let msg = `${res.status} ${res.statusText}`;
      try { const j = await res.json(); if (j.detail) msg = typeof j.detail === "string" ? j.detail : JSON.stringify(j.detail); } catch (_) { /* not json */ }
      const err = new Error(msg); err.status = res.status; throw err;
    }
    return res.json();
  }

  // ---------------------------------------------------------------- activity scores (mirror of scoring.py)
  function loadWeights() {
    const defaults = {};
    for (const [k, a] of Object.entries(state.config.activities)) if (!k.startsWith("_")) defaults[k] = { ...a.weights };
    try {
      const saved = JSON.parse(localStorage.getItem("aquasense.weights") || "null");
      if (saved) for (const k of Object.keys(defaults)) Object.assign(defaults[k], saved[k] || {});
    } catch (_) { /* ignore */ }
    state.weights = defaults;
  }

  function scoreActivity(key, results, facts) {
    const act = state.config.activities[key];
    const byId = Object.fromEntries(results.map((r) => [r.id, r]));
    let score = 100;
    const reasons = [];
    for (const [rid, weight] of Object.entries(state.weights[key])) {
      const r = byId[rid];
      if (!r || !weight || r.level === "unknown") continue;
      const pen = weight * PENALTY[r.level];
      if (pen) { score -= pen; reasons.push(`${shortTitle(r.title)}: ${r.level}`); }
    }
    score = Math.max(0, Math.min(100, score));
    const avoid = (act.avoid_if_high || []).filter((rid) => byId[rid] && byId[rid].level === "high");
    const needs = act.requires_any_fact || [];
    const limited = needs.length && facts && !needs.some((f) => facts[f] != null);
    const verdict = avoid.length ? "avoid" : limited ? "limited" : score >= 75 ? "good" : score >= 50 ? "caution" : "poor";
    return { title: act.title, score: verdict === "limited" ? null : Math.round(score), verdict, reasons,
      avoid: avoid.map((id) => shortTitle(byId[id].title)) };
  }

  // ---------------------------------------------------------------- map
  // Only pass the view options that apply: MapLibre treats an explicit `undefined` zoom as a value and fails.
  const mapOpts = { container: "map", style: "https://tiles.openfreemap.org/styles/liberty", attributionControl: { compact: true } };
  if (state.region === "us") Object.assign(mapOpts, { center: REGIONS.us.center, zoom: REGIONS.us.zoom });
  else mapOpts.bounds = REGIONS.india.bounds;
  let map;
  try {
    map = new maplibregl.Map(mapOpts);
    map.addControl(new maplibregl.NavigationControl({ showCompass: false }), "top-right");
    map.addControl(new maplibregl.GeolocateControl({ fitBoundsOptions: { maxZoom: 10 } }), "top-right");
  } catch (err) {
    // No WebGL, blocked CDN, etc.: the panel must still work, so stand in a map that does nothing.
    console.error("map failed to start", err);
    const noop = () => stub;
    const stub = { on: noop, addControl: noop, flyTo: noop, fitBounds: noop, getSource: () => null, getZoom: () => 0,
      getCanvas: () => ({ style: {} }), getBounds: () => ({ contains: () => true, getWest: () => 0, getSouth: () => 0, getEast: () => 0, getNorth: () => 0 }) };
    map = stub;
    setTimeout(() => showHint("The map couldn't start in this browser (WebGL unavailable). Search and the river list still work."), 0);
  }
  const hoverPopup = new maplibregl.Popup({ closeButton: false, closeOnClick: false, offset: 12 });
  const clickPopup = new maplibregl.Popup({ closeButton: true, closeOnClick: true, offset: 6, maxWidth: "260px" });
  const fc = (features) => ({ type: "FeatureCollection", features });

  map.on("load", () => {
    for (const id of ["sites", "presets", "watched", "field", "selected"]) map.addSource(id, { type: "geojson", data: fc([]) });
    map.addLayer({ id: "sites", type: "circle", source: "sites", paint: {
      "circle-radius": ["interpolate", ["linear"], ["zoom"], 8, 4, 12, 7],
      "circle-color": ["case", ["get", "quality"], "#1f74d6", "#8a96a3"],
      "circle-stroke-color": "#ffffff", "circle-stroke-width": 1.5 } });
    map.addLayer({ id: "presets", type: "circle", source: "presets", paint: {
      "circle-radius": ["interpolate", ["linear"], ["zoom"], 3, 5, 10, 9],
      "circle-color": ["match", ["get", "level"], "high", STATUS.high.color, "elevated", STATUS.elevated.color, "low", STATUS.low.color, "#9aa8b6"],
      "circle-stroke-color": "#ffffff", "circle-stroke-width": 2 } });
    map.addLayer({ id: "preset-labels", type: "symbol", source: "presets", minzoom: 4.2, layout: {
      "text-field": ["get", "label"], "text-font": ["Noto Sans Bold"], "text-size": 11.5,
      "text-offset": [0, 1.1], "text-anchor": "top", "text-optional": true },
      paint: { "text-color": "#0e5c66", "text-halo-color": "#ffffff", "text-halo-width": 1.6 } });
    map.addLayer({ id: "field", type: "circle", source: "field", paint: {
      "circle-radius": ["interpolate", ["linear"], ["zoom"], 3, 5, 12, 9],
      "circle-color": ["match", ["get", "level"], "high", STATUS.high.color, "elevated", STATUS.elevated.color, "#ffffff"],
      "circle-stroke-color": FIELD_COLOR, "circle-stroke-width": 2.5 } });
    map.addLayer({ id: "selected", type: "circle", source: "selected", paint: {
      "circle-radius": 15, "circle-color": "rgba(11,107,203,0.12)", "circle-stroke-color": "#0b6bcb", "circle-stroke-width": 2.5 } });
    map.addLayer({ id: "watched", type: "circle", source: "watched", paint: {
      "circle-radius": ["interpolate", ["linear"], ["zoom"], 3, 6, 12, 9],
      "circle-color": ["match", ["get", "level"], "high", STATUS.high.color, "elevated", STATUS.elevated.color, "low", STATUS.low.color, STATUS.unknown.color],
      "circle-stroke-color": "#ffffff", "circle-stroke-width": 2.5 } });

    for (const layer of ["sites", "presets", "watched", "field"]) {
      map.on("click", layer, (e) => { e.originalEvent._handled = true; openSite(e.features[0].properties.id); });
      map.on("mouseenter", layer, (e) => {
        map.getCanvas().style.cursor = "pointer";
        const p = e.features[0].properties;
        const sub = layer === "field" ? `Your sampling site · ${p.n} sample${p.n === 1 ? "" : "s"}` : layer === "presets" ? (LEVEL_WORD[p.level] || "Open to check") : layer === "watched" ? `Watched · ${STATUS[p.level || "unknown"].word}` : (p.quality ? "Live water-quality sensors" : "Live flow / level sensor");
        hoverPopup.setLngLat(e.features[0].geometry.coordinates).setHTML(`<strong>${esc(titleCase(p.name))}</strong><br><span style="color:#5b6b7c">${esc(sub)}</span>`).addTo(map);
      });
      map.on("mouseleave", layer, () => { map.getCanvas().style.cursor = ""; hoverPopup.remove(); });
    }
    map.on("click", (e) => {
      if (state.pick) { state.pick(e.lngLat); return; }
      if (!e.originalEvent._handled) offerPoint(e.lngLat);
    });

    state.mapReady = true;
    updateWatchedLayer();
    updatePresetLayer();
    updateFieldLayer();
    if (state.current) setSelected(state.current.site);
    loadSites();
  });
  map.on("moveend", () => loadSites());
  map.on("error", (e) => {
    if (state.mapReady) return;
    showHint(`Map couldn't load (${(e.error && e.error.message) || "basemap unavailable"}). The panel still works.`);
  });

  let hintTimer = null;
  function showHint(text, ms) {
    const hint = $("#map-hint");
    hint.innerHTML = text;
    hint.hidden = false;
    clearTimeout(hintTimer);
    if (ms) hintTimer = setTimeout(() => { hint.hidden = true; }, ms);
  }

  async function loadSites() {
    if (!map.getSource("sites")) return;
    const b = map.getBounds();
    const [w, s, e, n] = [b.getWest(), b.getSouth(), b.getEast(), b.getNorth()];
    if (!boxOverlapsUS(w, s, e, n)) {
      if (!localStorage.getItem("aquasense.hinted")) {
        localStorage.setItem("aquasense.hinted", "1");
        showHint("Tip: tap any river on the map to check it", 5000);
      }
      return;
    }
    if (map.getZoom() < SENSOR_ZOOM) { showHint("Zoom in to see live USGS sensors · or click any river"); return; }
    const bbox = [w, s, e, n].map((v) => v.toFixed(3)).join(",");
    if (bbox === state.lastBbox) return;
    state.lastBbox = bbox;
    if (state.sitesCtl) state.sitesCtl.abort();
    state.sitesCtl = new AbortController();
    showHint('<span class="spinner"></span>Loading live sensors in view…');
    try {
      const res = await api(`/api/sites?bbox=${bbox}`, { signal: state.sitesCtl.signal });
      map.getSource("sites").setData(res);
      const k = res.features.length;
      showHint(k ? `${k} live sensor site${k === 1 ? "" : "s"} in view` : "No live USGS sensors in view · click any river instead", 2500);
    } catch (err) {
      if (err.name === "AbortError") return;
      state.lastBbox = null;
      showHint(err.status === 422 ? "Zoom in a little to load live sensors" : `Couldn't load sensors: ${esc(err.message)}`);
    }
  }

  function offerPoint(lngLat) {
    const { lat, lng } = lngLat;
    const where = inUS(lat, lng) ? "Modelled flow + weather here (live sensors are the dots)" : "Modelled river flow + weather";
    clickPopup.setLngLat(lngLat).setHTML(`<strong>Check this river?</strong><br><span style="color:#5b6b7c">${where}</span>
      <button class="popup-btn" id="point-go">Check conditions</button>`).addTo(map);
    const btn = document.getElementById("point-go");
    btn.addEventListener("click", async () => {
      btn.disabled = true; btn.textContent = "Finding the nearest river…";
      try {
        const p = await api(`/api/point?lat=${lat.toFixed(4)}&lon=${lng.toFixed(4)}`);
        clickPopup.remove();
        openSite(p.id);
      } catch (err) {
        btn.disabled = false;
        btn.outerHTML = `<div style="margin-top:8px;color:#b4262a">${esc(err.message)}</div>`;
      }
    });
  }

  function updateWatchedLayer() {
    if (!map.getSource("watched")) return;
    map.getSource("watched").setData(fc(state.watch.map((w) => ({
      type: "Feature", geometry: { type: "Point", coordinates: [w.lon, w.lat] },
      properties: { id: w.id, name: w.name, level: w.worst_level || "unknown" } }))));
  }

  function updatePresetLayer() {
    if (!map.getSource("presets")) return;
    const watched = new Set(state.watch.map((w) => w.id));
    map.getSource("presets").setData(fc(state.presets.filter((p) => !watched.has(p.id)).map((p) => ({
      type: "Feature", geometry: { type: "Point", coordinates: [p.lon, p.lat] },
      properties: { id: p.id, name: p.name, label: p.name.replace(" at ", " · "), level: p.worst_level || "none" } }))));
  }

  function updateFieldLayer() {
    if (!map.getSource("field")) return;
    map.getSource("field").setData(fc(state.fieldSites.map((f) => ({
      type: "Feature", geometry: { type: "Point", coordinates: [f.lon, f.lat] },
      properties: { id: f.id, name: f.name, n: f.n_samples, level: f.worst_level || "none" } }))));
  }

  function setSelected(site) {
    if (!map.getSource("selected")) return;
    map.getSource("selected").setData(fc(site ? [{ type: "Feature", geometry: { type: "Point", coordinates: [site.lon, site.lat] }, properties: {} }] : []));
  }

  function setRegion(region, fly = true) {
    state.region = region;
    localStorage.setItem("aquasense.region", region);
    document.querySelectorAll(".region").forEach((b) => b.classList.toggle("active", b.dataset.region === region));
    renderLegend();
    if (!fly) return;
    const R = REGIONS[region];
    if (R.bounds) map.fitBounds(R.bounds, { padding: 30, duration: 1200 });
    else map.flyTo({ center: R.center, zoom: R.zoom, duration: 1400 });
  }
  document.querySelectorAll(".region").forEach((b) => b.addEventListener("click", () => {
    setRegion(b.dataset.region);
    state.stateFilter = null; state.levelFilter = null; state.nearMe = null;
    goHome();
  }));

  // ---------------------------------------------------------------- routing
  function route() {
    const m = /site=((?:USGS-\d+)|(?:GEO--?[\d.]+_-?[\d.]+)|(?:FIELD-[a-z0-9-]+))/.exec(location.hash);
    if (m) openSite(m[1], { fromRoute: true });
    else if (location.hash === "#sampling") renderSampling();
    else renderHome();
  }
  window.addEventListener("hashchange", route);
  $("#home-link").addEventListener("click", (e) => { e.preventDefault(); goHome(); });
  function goHome() { history.pushState(null, "", location.pathname); route(); }
  function goSampling() { history.pushState(null, "", "#sampling"); route(); }
  document.querySelectorAll(".nav-tab").forEach((t) => t.addEventListener("click", (e) => {
    e.preventDefault();
    if (t.dataset.view === "sampling") goSampling(); else goHome();
  }));
  function setNav(view) {
    document.querySelectorAll(".nav-tab").forEach((t) => t.classList.toggle("active", t.dataset.view === view));
  }

  // ---------------------------------------------------------------- phone layout: the panel is a bottom sheet
  const sheetEl = $("#sheet");
  function sheet(pos) {
    sheetEl.dataset.pos = pos;
    sheetEl.scrollTop = 0;
  }
  (function wireSheet() {
    const handle = $("#sheet-handle");
    const order = ["peek", "half", "full"];
    handle.addEventListener("click", () => {
      const i = order.indexOf(sheetEl.dataset.pos || "half");
      sheetEl.dataset.pos = order[(i + 1) % order.length];
    });
    let y0 = null;
    handle.addEventListener("touchstart", (e) => { y0 = e.touches[0].clientY; }, { passive: true });
    handle.addEventListener("touchend", (e) => {
      if (y0 == null) return;
      const dy = e.changedTouches[0].clientY - y0;
      y0 = null;
      if (Math.abs(dy) < 25) return;
      const i = order.indexOf(sheetEl.dataset.pos || "half");
      sheetEl.dataset.pos = order[Math.max(0, Math.min(2, i + (dy < 0 ? 1 : -1)))];
      e.preventDefault();
    });
  })();

  // ---------------------------------------------------------------- map key (built for the region, folded by default)
  function renderLegend() {
    const india = state.region === "india";
    const rows = [
      ["dot dot-low", "Normal"], ["dot dot-elevated", "Watch"], ["dot dot-high", "Take care"],
      ...(india ? [] : [["dot dot-quality", "Live water-quality sensor"], ["dot dot-flow", "Live flow / level sensor"]]),
      ...(state.fieldSites.length ? [["dot dot-field", "Your sampling site"]] : []),
    ];
    $("#legend").innerHTML = `<button class="legend-btn" id="legend-btn" type="button" aria-expanded="false">ⓘ Map key</button>
      <div class="legend-body" hidden>${rows.map(([c, t]) => `<div><span class="${c}"></span>${esc(t)}</div>`).join("")}
      <div class="legend-tip">Tap any river to check it</div></div>`;
    $("#legend-btn").addEventListener("click", (e) => {
      const body = $("#legend .legend-body");
      body.hidden = !body.hidden;
      e.currentTarget.setAttribute("aria-expanded", String(!body.hidden));
    });
    $("#search-input").placeholder = india ? "Search a river or town in India" : "Search a river, lake or town in the US";
  }

  // ---------------------------------------------------------------- home
  async function loadWatchlist() {
    state.watch = (await api("/api/watchlist")).sites;
    updateWatchedLayer();
    updatePresetLayer();
  }
  async function loadFieldSites() {
    state.fieldSites = (await api("/api/field/sites")).sites;
    updateFieldLayer();
    renderLegend();
  }
  async function loadPresets() {
    state.presets = (await api("/api/presets")).sites;
    updatePresetLayer();
  }

  // ---------------------------------------------------------------- home: live list, built from server summaries
  const LEVEL_WORD = { low: "Normal", elevated: "Watch", high: "Take care", unknown: "No data", none: "Checking…" };
  const TREND = { rising: { arrow: "↗", word: "rising" }, falling: { arrow: "↘", word: "falling" }, steady: { arrow: "→", word: "steady" } };
  const dayName = (d, style = "long") => new Intl.DateTimeFormat(undefined, { weekday: style, timeZone: "UTC" }).format(new Date(`${d}T12:00:00Z`));

  function distanceKm(a, b) {
    const R = 6371, rad = Math.PI / 180;
    const dLat = (b.lat - a.lat) * rad, dLon = (b.lon - a.lon) * rad;
    const h = Math.sin(dLat / 2) ** 2 + Math.cos(a.lat * rad) * Math.cos(b.lat * rad) * Math.sin(dLon / 2) ** 2;
    return 2 * R * Math.asin(Math.sqrt(h));
  }

  function sparkline(spark, todayIdx, level) {
    if (!spark || spark.length < 2) return "";
    const w = 84, h = 30, pad = 2;
    const lo = Math.min(...spark), hi = Math.max(...spark);
    const x = (i) => pad + (i / (spark.length - 1)) * (w - 2 * pad);
    const y = (v) => (hi === lo ? h / 2 : h - pad - ((v - lo) / (hi - lo)) * (h - 2 * pad));
    const pts = spark.map((v, i) => `${x(i).toFixed(1)},${y(v).toFixed(1)}`);
    const t = Math.max(0, Math.min(todayIdx, spark.length - 1));
    const past = pts.slice(0, t + 1).join(" "), fut = pts.slice(t).join(" ");
    return `<svg class="spark lvl-${esc(level)}" viewBox="0 0 ${w} ${h}" aria-hidden="true">
      <polyline class="p" points="${past}"/>${t < spark.length - 1 ? `<polyline class="f" points="${fut}"/>` : ""}
      <circle cx="${x(t).toFixed(1)}" cy="${y(spark[t]).toFixed(1)}" r="2.6"/></svg>`;
  }

  function riverLine(sum) {
    // One plain line under a river's name: what's happening, in words.
    if (!sum) return "Checking today's conditions…";
    const issue = sum.now_issues.slice().sort((a, b) => LEVEL_ORDER.indexOf(b.level) - LEVEL_ORDER.indexOf(a.level))[0];
    if (issue) return `${PLAIN[issue.rule] ? PLAIN[issue.rule][issue.level] : issue.title}`;
    const f = sum.flow;
    const bits = [];
    if (f && f.words) bits.push(`${f.words}${f.trend && f.trend !== "steady" ? `, ${TREND[f.trend].word}` : ""}`);
    if (sum.ahead[0]) bits.push(`${PLAIN[sum.ahead[0].rule] ? PLAIN[sum.ahead[0].rule].short : sum.ahead[0].title} from ${dayName(sum.ahead[0].date, "short")}`);
    else if (sum.rain_next_7d_mm >= 10) bits.push(`${fmt(Math.round(sum.rain_next_7d_mm))} mm rain this week`);
    return bits.join(" · ") || "Nothing unusual";
  }

  function riverRow(item, { distance } = {}) {
    const sum = item.summary;
    const level = sum ? sum.level : item.worst_level || "none";
    const f = sum && sum.flow;
    const place = [item.region || item.state, distance != null ? `${fmt(Math.round(distance))} km away` : null].filter(Boolean).join(" · ");
    return `<button class="river-row lvl-${esc(level)}" data-id="${esc(item.id)}" type="button">
      <span class="bar" aria-hidden="true"></span>
      <span class="rr-main">
        <span class="rr-name">${esc(titleCase(item.name))}</span>
        <span class="rr-place">${esc(place)}</span>
        <span class="rr-line">${f && f.trend ? `<span class="trend t-${esc(f.trend)}" title="Flow ${esc(TREND[f.trend].word)}">${TREND[f.trend].arrow}</span>` : ""}${esc(riverLine(sum))}</span>
      </span>
      <span class="rr-side">
        <span class="status-chip lvl-${esc(level)}"><span class="shape" aria-hidden="true">${(LEVELS[level] || LEVELS.unknown).shape}</span>${esc(LEVEL_WORD[level] || level)}</span>
        ${f ? sparkline(f.spark, f.spark_today, level) : ""}
      </span>
    </button>`;
  }

  function regionItems() {
    if (state.region === "india") return state.presets;
    return state.watch.filter((w) => inUS(w.lat, w.lon));
  }

  function todayCard(items) {
    const ready = items.filter((x) => x.summary);
    const n = items.length;
    const dateStr = new Intl.DateTimeFormat(undefined, { weekday: "long", day: "numeric", month: "long" }).format(new Date());
    if (!n) return "";
    if (ready.length < n) {
      return `<section class="today checking">
        <div class="eyebrow"><span class="live-dot"></span>${esc(dateStr)}</div>
        <h1>Checking ${n} rivers…</h1>
        <p>Fetching today's river flow and weather for each one. This takes about a minute the first time.</p>
        <div class="progress"><span style="width:${Math.round((ready.length / n) * 100)}%"></span></div>
        <div class="tiny">${ready.length} of ${n} ready</div></section>`;
    }
    const count = { low: 0, elevated: 0, high: 0, unknown: 0 };
    for (const x of ready) count[x.summary.level] = (count[x.summary.level] || 0) + 1;
    const attention = count.high + count.elevated;
    const title = count.high ? `${count.high} river${count.high === 1 ? " needs" : "s need"} care today`
      : count.elevated ? `${count.elevated} river${count.elevated === 1 ? "" : "s"} to watch today`
      : `All ${n} rivers look normal today`;
    // The most notable facts, in words: extreme flow, rain on the way.
    const notes = [];
    const extreme = ready.filter((x) => x.summary.flow && x.summary.flow.pct_season != null)
      .sort((a, b) => Math.abs(b.summary.flow.pct_season - 50) - Math.abs(a.summary.flow.pct_season - 50))[0];
    if (extreme && (extreme.summary.flow.pct_season > 90 || extreme.summary.flow.pct_season < 10)) {
      notes.push(`${shortName(extreme.name)} is running ${extreme.summary.flow.words.toLowerCase()}.`);
    }
    const wet = ready.filter((x) => (x.summary.rain_next_7d_mm || 0) >= 20).sort((a, b) => b.summary.rain_next_7d_mm - a.summary.rain_next_7d_mm);
    if (wet.length) notes.push(`Rain on the way at ${wet.slice(0, 3).map((x) => shortName(x.name)).join(", ")}${wet.length > 3 ? ` and ${wet.length - 3} more` : ""}.`);
    else notes.push("Little or no rain expected anywhere this week.");
    const newest = Math.min(...ready.map((x) => hoursSince(x.summary.fetched_at)));
    const chip = (lvl, label) => `<button class="count-chip lvl-${lvl} ${state.levelFilter === lvl ? "on" : ""}" data-level="${lvl}" type="button" ${count[lvl] ? "" : "disabled"}>
      <span class="shape" aria-hidden="true">${LEVELS[lvl].shape}</span><b>${count[lvl]}</b> ${label}</button>`;
    return `<section class="today ${count.high ? "st-high" : attention ? "st-elevated" : "st-low"}">
      <div class="eyebrow"><span class="live-dot"></span>${esc(dateStr)} · updated ${esc(ago(newest))}</div>
      <h1>${esc(title)}</h1>
      <p>${esc(notes.join(" "))}</p>
      <div class="counts">${chip("low", "normal")}${chip("elevated", "watch")}${chip("high", "take care")}</div>
    </section>`;
  }
  const shortName = (name) => titleCase(name).replace(/ at .*/, "").replace(/ River.*/i, "");

  function renderHome() {
    state.current = null;
    state.view = "home";
    setSelected(null);
    setNav("home");
    sheet("half");
    const india = state.region === "india";
    const items = regionItems();
    const watchedIds = new Set(state.watch.map((w) => w.id));
    let list = items.slice();
    const regions = india ? [...new Set(state.presets.map((p) => p.region))].sort() : [];
    if (state.stateFilter && !regions.includes(state.stateFilter)) state.stateFilter = null;
    if (state.stateFilter) list = list.filter((x) => x.region === state.stateFilter);
    if (state.levelFilter) list = list.filter((x) => (x.summary ? x.summary.level : "none") === state.levelFilter);
    const rank = (x) => LEVEL_ORDER.indexOf(x.summary ? x.summary.week_level : "unknown") * 10 + LEVEL_ORDER.indexOf(x.summary ? x.summary.level : "unknown") * 100;
    const near = state.nearMe;
    if (near) list.sort((a, b) => distanceKm(near, a) - distanceKm(near, b));
    else list.sort((a, b) => rank(b) - rank(a) || a.name.localeCompare(b.name));
    const rows = list.map((x) => riverRow(x, { distance: near ? distanceKm(near, x) : null })).join("");
    const watchedHere = india ? state.watch.filter((w) => !inUS(w.lat, w.lon)) : [];

    $("#panel").innerHTML = `
      ${todayCard(items)}
      <div class="toolbar">
        <button class="tool-btn ${near ? "on" : ""}" id="near-btn" type="button">📍 ${near ? "Sorted by distance" : "Near me"}</button>
        ${india ? `<div class="state-chips" role="group" aria-label="Filter by state">
          <button class="schip ${state.stateFilter ? "" : "on"}" data-state="" type="button">All states</button>
          ${regions.map((r) => `<button class="schip ${state.stateFilter === r ? "on" : ""}" data-state="${esc(r)}" type="button">${esc(r)}</button>`).join("")}
        </div>` : ""}
      </div>
      ${state.levelFilter ? `<div class="filter-note">Showing ${esc(LEVEL_WORD[state.levelFilter].toLowerCase())} only · <button class="linkish" id="clear-level" type="button">show all</button></div>` : ""}
      ${watchedHere.length ? `<div class="section-title">Your watchlist</div>${watchedHere.map((w) => riverRow(w)).join("")}` : ""}
      <div class="section-title">${india ? "Major rivers" : "Watched sensor sites"} <span class="count">${list.length}</span></div>
      ${rows || `<div class="empty">${india ? "No rivers match this filter." : "Nothing watched in the US yet. Zoom in on the map to see live sensors, open one and press ☆ Watch."}</div>`}
      <div class="more-card">
        <div><strong>Not on the list?</strong> Tap any river on the map, or search a town above. We'll find the nearest river and check it.</div>
      </div>
      <details class="how card"><summary>How AquaSense works</summary>
        <ul>
          <li><strong>Live public data, simple rules.</strong> River flow comes from the GloFAS river model, weather from Open-Meteo${india ? "" : ", and US readings from USGS sensors, NOAA gauges and NWS alerts"}. Rules turn it into Normal / Watch / Take care, and every river page shows which rule fired and why.</li>
          <li><strong>Flow is compared with the river's own past.</strong> "Higher than usual" means higher than most of the same dates over the last 10 years.</li>
          <li><strong>What it can't tell you:</strong> whether the water is clean enough to swim in or drink. That needs a water test; see <a href="#sampling">My sampling</a>.</li>
        </ul>
      </details>
      <p class="disclaimer">Guidance only, not a health ruling. Always follow official advisories (CWC flood warnings, pollution control boards, local authorities). · <a href="/docs" target="_blank" rel="noopener">API</a></p>`;

    const panel = $("#panel");
    panel.querySelectorAll(".river-row").forEach((b) => b.addEventListener("click", () => openSite(b.dataset.id)));
    panel.querySelectorAll(".count-chip").forEach((b) => b.addEventListener("click", () => {
      state.levelFilter = state.levelFilter === b.dataset.level ? null : b.dataset.level; renderHome();
    }));
    panel.querySelectorAll(".schip").forEach((b) => b.addEventListener("click", () => {
      state.stateFilter = b.dataset.state || null; renderHome();
      if (state.stateFilter) {
        const pts = state.presets.filter((p) => p.region === state.stateFilter);
        if (pts.length) fitTo(pts);
      }
    }));
    $("#clear-level")?.addEventListener("click", () => { state.levelFilter = null; renderHome(); });
    $("#near-btn").addEventListener("click", nearMe);
    if (items.length && items.some((x) => !x.summary)) schedulePresetPoll();
  }

  function fitTo(points) {
    if (points.length === 1) { map.flyTo({ center: [points[0].lon, points[0].lat], zoom: 8 }); return; }
    const lons = points.map((p) => p.lon), lats = points.map((p) => p.lat);
    map.fitBounds([[Math.min(...lons), Math.min(...lats)], [Math.max(...lons), Math.max(...lats)]], { padding: 80, maxZoom: 8, duration: 900 });
  }

  let presetPoll = null;
  function schedulePresetPoll() {
    if (presetPoll) return;
    presetPoll = setTimeout(async () => {
      presetPoll = null;
      try { await Promise.all([loadPresets(), loadWatchlist()]); } catch (_) { /* offline */ }
      if (state.view === "home") renderHome();
    }, 15000);
  }

  function nearMe() {
    if (state.nearMe) { state.nearMe = null; renderHome(); return; }
    const btn = $("#near-btn");
    if (!navigator.geolocation) { btn.textContent = "📍 Location not available"; return; }
    btn.textContent = "📍 Finding you…";
    navigator.geolocation.getCurrentPosition((pos) => {
      state.nearMe = { lat: pos.coords.latitude, lon: pos.coords.longitude };
      if (state.region === "india" && inUS(state.nearMe.lat, state.nearMe.lon)) setRegion("us");
      map.flyTo({ center: [state.nearMe.lon, state.nearMe.lat], zoom: 7, duration: 1200 });
      renderHome();
    }, (err) => {
      btn.textContent = err.code === 1 ? "📍 Location blocked: allow it in the browser" : "📍 Couldn't find you";
    }, { timeout: 10000, maximumAge: 600000 });
  }

  // ---------------------------------------------------------------- My sampling (researcher area)
  function renderSampling() {
    state.current = null;
    state.view = "sampling";
    setSelected(null);
    setNav("sampling");
    sheet("half");
    const rows = state.fieldSites.map((f) => `<button class="river-row lvl-${esc(f.worst_level || "none")}" data-id="${esc(f.id)}" type="button">
      <span class="bar" aria-hidden="true"></span>
      <span class="rr-main"><span class="rr-name">${esc(f.name)}</span>
        <span class="rr-place">${esc(f.water_body[0].toUpperCase() + f.water_body.slice(1))}</span>
        <span class="rr-line">${f.n_samples ? `${f.n_samples} sample${f.n_samples === 1 ? "" : "s"} · last ${esc(f.last_sampled.slice(0, 10))}` : "No samples yet"}</span></span>
      <span class="rr-side"><span class="status-chip lvl-${esc(f.worst_level || "none")}">${esc(LEVEL_WORD[f.worst_level || "none"] === "Checking…" ? "Open" : LEVEL_WORD[f.worst_level])}</span></span>
    </button>`).join("");
    const nSamples = state.fieldSites.reduce((a, f) => a + f.n_samples, 0);
    $("#panel").innerHTML = `
      <section class="today st-field">
        <div class="eyebrow">🧪 My sampling</div>
        <h1>${state.fieldSites.length ? `${state.fieldSites.length} site${state.fieldSites.length === 1 ? "" : "s"} · ${nSamples} sample${nSamples === 1 ? "" : "s"}` : "Measure the water yourself"}</h1>
        <p>Weather and river models can't tell if water is clean. Your test-kit and lab results can. Each sample is checked against the CPCB water classes and joined to that day's rain, river flow and satellite pass.</p>
      </section>
      <div class="field-tools">
        <button class="btn primary" id="add-field-site" type="button">＋ Add a sampling site</button>
        <label class="btn" for="csv-file" tabindex="0">⬆ Import CSV</label><input type="file" id="csv-file" accept=".csv,text/csv" hidden>
        <a class="btn" href="/api/field/template.csv">CSV template</a>
        ${nSamples ? '<a class="btn" href="/api/field/export.csv">⬇ Export dataset</a>' : ""}
      </div>
      <div id="field-site-form"></div>
      <div class="section-title">Your sites <span class="count">${state.fieldSites.length}</span></div>
      ${rows || `<div class="empty steps"><strong>Getting started</strong><ol>
        <li>Add the spot where you take samples: a ghat, a bridge, a lake shore.</li>
        <li>Visit it weekly. Use a Secchi disk, test strips and a thermometer; send some samples to a lab.</li>
        <li>Enter the results here (works on a phone at the river) or import a CSV later.</li></ol></div>`}
      <p class="disclaimer">Kit results are screening values; CPCB classes formally need laboratory methods. Full protocol: docs/FIELD_PROTOCOL.md in the project.</p>`;
    $("#panel").querySelectorAll(".river-row").forEach((b) => b.addEventListener("click", () => openSite(b.dataset.id)));
    $("#add-field-site").addEventListener("click", renderFieldSiteForm);
    $("#csv-file").addEventListener("change", (e) => { if (e.target.files[0]) importCsv(e.target.files[0]); });
    if (state.fieldSites.length) fitTo(state.fieldSites);
  }

  // ---------------------------------------------------------------- field sites (your own measurements)
  function stopPick() { state.pick = null; map.getCanvas().style.cursor = ""; $("#map-hint").hidden = true; }

  function renderFieldSiteForm() {
    const box = $("#field-site-form");
    const wb = state.fieldCat.water_bodies.map((w) => `<option value="${esc(w)}">${esc(w[0].toUpperCase() + w.slice(1))}</option>`).join("");
    box.innerHTML = `<form class="card field-form" id="fs-form" novalidate>
      <h2>New field site</h2>
      <label>Name <input name="name" required maxlength="120" placeholder="e.g. Pashan Lake (north bank)"></label>
      <label>Water body <select name="water_body">${wb}</select></label>
      <div class="row2">
        <label>Latitude <input name="lat" type="number" step="any" min="-90" max="90" required placeholder="18.5363"></label>
        <label>Longitude <input name="lon" type="number" step="any" min="-180" max="180" required placeholder="73.7808"></label>
      </div>
      <button type="button" class="btn" id="fs-pick">📍 Pick on map</button>
      <label>Notes <textarea name="notes" rows="2" maxlength="2000" placeholder="Access point, which bank, landmarks"></textarea></label>
      <p class="tiny">Rivers, canals and estuaries are linked to the nearest modelled river cell (GloFAS) so each sample also gets the day's river flow.</p>
      <div class="form-error" id="fs-err" hidden></div>
      <div class="actions"><button class="btn primary" type="submit">Create site</button><button class="btn" type="button" id="fs-cancel">Cancel</button></div>
    </form>`;
    const form = $("#fs-form");
    form.name.focus();
    $("#fs-cancel").addEventListener("click", () => { stopPick(); box.innerHTML = ""; });
    $("#fs-pick").addEventListener("click", () => {
      showHint("Click the map where you take samples");
      map.getCanvas().style.cursor = "crosshair";
      state.pick = (ll) => {
        form.lat.value = ll.lat.toFixed(5); form.lon.value = ll.lng.toFixed(5);
        setSelected({ lat: ll.lat, lon: ll.lng });
        stopPick();
      };
    });
    form.addEventListener("submit", async (e) => {
      e.preventDefault();
      const err = $("#fs-err");
      const btn = form.querySelector("button[type=submit]");
      btn.disabled = true; btn.textContent = "Creating…"; err.hidden = true;
      try {
        const body = Object.fromEntries(new FormData(form).entries());
        const site = await api("/api/field/sites", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
        stopPick();
        await loadFieldSites();
        openSite(site.id);
      } catch (ex) {
        err.textContent = ex.message; err.hidden = false;
        btn.disabled = false; btn.textContent = "Create site";
      }
    });
  }

  async function importCsv(file) {
    showHint('<span class="spinner"></span>Importing samples…');
    try {
      const text = await file.text();
      const res = await api("/api/field/import", { method: "POST", headers: { "Content-Type": "text/csv" }, body: text });
      await loadFieldSites();
      renderSampling();
      showHint(`Imported ${res.imported} sample${res.imported === 1 ? "" : "s"}${res.sites_created.length ? `, created ${res.sites_created.length} site${res.sites_created.length === 1 ? "" : "s"}` : ""}. Weather, flow and satellite context is being added in the background.`, 9000);
    } catch (err) {
      showHint(`Import failed: ${esc(err.message)}`, 12000);
    }
  }

  // ---------------------------------------------------------------- site
  async function openSite(id, { fromRoute = false, refresh = false } = {}) {
    if (!fromRoute && !location.hash.includes(`site=${id}`)) history.pushState(null, "", `#site=${id}`);
    if (!refresh && state.current && state.current.site.id !== id) state.sampleFormOpen = false;
    const panel = $("#panel");
    state.view = "site";
    setNav(id.startsWith("FIELD-") ? "sampling" : "home");
    if (!refresh) {
      sheet("half");
      panel.innerHTML = `<button class="back" id="back">← ${id.startsWith("FIELD-") ? "My sampling" : "All rivers"}</button>
        <div class="skeleton" style="height:210px;margin-bottom:14px"></div>
        <div class="loading"><span class="spinner"></span>Fetching ${id.startsWith("FIELD-") ? "your samples, weather and river model" : id.startsWith("GEO-") ? "river model and weather" : "live sensors, flood gauge, alerts and weather"}…</div>
        <div class="skeleton" style="height:150px;margin-bottom:14px"></div>`;
      $("#back").addEventListener("click", goHome);
    }
    try {
      const snap = await api(`/api/sites/${encodeURIComponent(id)}${refresh ? "?refresh=true" : ""}`);
      if (!location.hash.includes(`site=${id}`)) return; // user navigated away meanwhile
      state.current = snap;
      const s = snap.site;
      const usSite = snap.kind === "sensors" || inUS(s.lat, s.lon);
      setRegion(usSite ? "us" : "india", false);
      setSelected(s);
      const phone = innerWidth <= 820; // keep the river visible above the bottom sheet
      if (phone || !map.getBounds().contains([s.lon, s.lat]) || map.getZoom() < 7) {
        map.flyTo({ center: [s.lon, s.lat], zoom: snap.kind === "model" ? 9 : snap.kind === "field" ? 12 : 10.5, duration: 1400,
          padding: phone ? { top: 0, bottom: sheetEl.offsetHeight, left: 0, right: 0 } : { top: 0, bottom: 0, left: 0, right: 0 } });
      }
      const avail = snap.readings.filter((r) => r.fresh).map((r) => r.name);
      if (!state.chartParam || !avail.includes(state.chartParam)) state.chartParam = CHART_PREF.find((p) => avail.includes(p)) || avail[0] || null;
      renderSite(snap);
      if (snap.kind === "model" && state.presets.some((p) => p.id === s.id)) loadPresets().catch(() => {});
    } catch (err) {
      panel.innerHTML = `<button class="back" id="back">← All rivers</button>
        <div class="error"><strong>Couldn't load this site.</strong><br>${esc(err.message)}<br><br>
        <button class="btn" id="retry">Try again</button></div>`;
      $("#back").addEventListener("click", goHome);
      $("#retry").addEventListener("click", () => openSite(id, { fromRoute: true }));
    }
  }

  // ---------------------------------------------------------------- plain language for each rule
  const PLAIN = {
    runoff: { name: "Rain run-off", short: "run-off", low: "No heavy rain in the last 2 days", elevated: "Recent rain may be washing dirt and waste in", high: "Heavy rain is washing dirt and waste in", unknown: "No rain data" },
    first_flush: { name: "First rain after a dry spell", short: "first-flush rain", low: "No first heavy rain after a dry spell", elevated: "First rain after a dry spell: expect dirtier water", high: "Heavy first rain after a long dry spell: expect very dirty water", unknown: "Not enough rain history" },
    sewage: { name: "Sewage", short: "sewage", low: "Sewage tests within the CPCB bathing limits", elevated: "Signs of sewage in the water", high: "Sewage above the CPCB bathing limit", unknown: "Needs a water test" },
    algal_bloom: { name: "Algae", short: "algae", low: "Conditions don't favour algae blooms", elevated: "Warm, calm water that favours algae", high: "Algae bloom likely", unknown: "No data" },
    low_oxygen: { name: "Oxygen for fish", short: "low oxygen", low: "Enough oxygen for fish", elevated: "Oxygen is low for fish", high: "Oxygen dangerously low for fish", unknown: "Needs a water test" },
    flood: { name: "Flooding", short: "high water", low: "No sign of flooding", elevated: "River running high: stay back from the banks", high: "Flood-level flow: stay away from the water", unknown: "No flow data" },
    low_flow: { name: "Low water", short: "low water", low: "Enough water in the river", elevated: "Low flow, so pollution is less diluted", high: "Very low flow: pollution is concentrated", unknown: "No flow data" },
    cold_water: { name: "Cold water", short: "cold water", low: "Water isn't dangerously cold", elevated: "Cold water: take care getting in", high: "Cold-shock risk: don't get in", unknown: "Needs a water temperature" },
  };
  const HEADLINE = { low: "Normal today", elevated: "Worth watching today", high: "Take care today", unknown: "Not enough data" };
  const ACT_NAME = { swim: "Swimming", paddle: "Boating", fish: "Fishing" };
  const ACT_WORD = { good: "OK", caution: "Take care", poor: "Not advised", avoid: "Avoid", limited: "Unknown" };

  const hot = (r) => r.level === "elevated" || r.level === "high";
  const notOverall = () => new Set(state.config.rules.filter((r) => r.in_overall === false).map((r) => r.id));

  function siteToday(snap) {
    // The forecast ("outlook") starts tomorrow, so today is the day before its first date.
    if (snap.model && snap.model.today) return snap.model.today.date;
    if (!snap.outlook[0]) return null;
    const d = new Date(`${snap.outlook[0].date}T12:00:00Z`);
    d.setUTCDate(d.getUTCDate() - 1);
    return d.toISOString().slice(0, 10);
  }
  function relDay(snap, date) {
    const t = siteToday(snap);
    if (date === t) return "today";
    const n = new Date(`${t}T12:00:00Z`); n.setUTCDate(n.getUTCDate() + 1);
    return date === n.toISOString().slice(0, 10) ? "tomorrow" : dayName(date);
  }
  function dayCols(snap) {
    const t = siteToday(snap);
    return [...(t ? [{ date: t, results: snap.now, label: "Today" }] : []),
      ...snap.outlook.map((d) => ({ date: d.date, results: d.results, label: dayName(d.date, "short") }))];
  }

  function rainWeek(snap) {
    const days = snap.weather.days || [];
    const todayStr = siteToday(snap);
    const ahead = days.filter((d) => todayStr && d.date >= todayStr).slice(0, 7);
    const total = ahead.reduce((a, d) => a + (d.precip_mm || 0), 0);
    const wettest = ahead.reduce((a, d) => ((d.precip_mm || 0) > (a ? a.precip_mm || 0 : -1) ? d : a), null);
    return { total, wettest, days: ahead };
  }

  function plainSummary(snap) {
    const skip = notOverall();
    const parts = [];
    const issues = snap.now.filter((r) => hot(r) && !skip.has(r.id));
    if (issues.length) parts.push(`${issues.map((r) => (PLAIN[r.id] || {})[r.level] || r.title).join(". ")}.`);
    const m = snap.model;
    if (m && m.pct_season != null) {
      const month = new Intl.DateTimeFormat(undefined, { month: "long" }).format(new Date());
      const words = flowWords(m.pct_season);
      const tr = flowTrend(m);
      parts.push(`Flow is ${words.toLowerCase()} for ${month}${tr && tr !== "steady" ? ` and ${tr}` : ""}.`);
    }
    const seen = new Set(issues.map((r) => r.id));
    for (const d of snap.outlook) {
      const r = d.results.find((x) => hot(x) && !skip.has(x.id) && !seen.has(x.id));
      if (r) { parts.push(`Watch for ${(PLAIN[r.id] || { short: r.title }).short} from ${relDay(snap, d.date)}.`); break; }
    }
    const rw = rainWeek(snap);
    if (rw.days.length) {
      const when = relDay(snap, rw.wettest.date);
      parts.push(rw.total < 2 ? "No real rain expected this week."
        : `Rain expected this week, heaviest ${when === "today" || when === "tomorrow" ? when : `on ${when}`} (${fmt(Math.round(rw.wettest.precip_mm))} mm).`);
    }
    const swimNote = snap.now.filter((r) => hot(r) && skip.has(r.id));
    if (swimNote.length) parts.push(`For swimmers: ${swimNote.map((r) => (PLAIN[r.id] || {})[r.level] || r.title).join("; ").toLowerCase()}.`);
    return parts.join(" ");
  }

  function flowWords(p) {
    if (p == null) return "unknown";
    return p < 10 ? "Much lower than usual" : p < 25 ? "Lower than usual" : p <= 75 ? "Usual" : p <= 90 ? "Higher than usual" : "Much higher than usual";
  }
  function flowTrend(m) {
    const past = (m.series || []).filter((r) => m.today && r.date <= m.today.date);
    if (past.length < 4 || !past[past.length - 4].m3s) return null;
    const c = (past[past.length - 1].m3s - past[past.length - 4].m3s) / past[past.length - 4].m3s;
    return c > 0.15 ? "rising" : c < -0.15 ? "falling" : "steady";
  }

  function activityChips(snap) {
    return Object.keys(state.weights).map((k) => {
      const a = scoreActivity(k, snap.now, snap.facts);
      let word = ACT_WORD[a.verdict], sub = "";
      if (a.verdict === "limited") sub = "needs a water test";
      else if (a.verdict === "avoid") sub = a.avoid.join(", ").toLowerCase();
      else if (a.verdict === "good" && snap.kind === "model") { word = "Likely OK"; sub = "from flow and weather only"; }
      else if (a.reasons.length) sub = a.reasons.map((x) => x.split(":")[0].toLowerCase()).join(", ");
      return `<div class="act-chip v-${esc(a.verdict)}"><span class="ai" aria-hidden="true">${ACT_ICON[k] || ""}</span>
        <span><span class="an">${esc(ACT_NAME[k] || a.title)}</span><span class="aw">${esc(word)}</span>${sub ? `<span class="as">${esc(sub)}</span>` : ""}</span></div>`;
    }).join("");
  }

  function dayStrip(snap) {
    const skip = notOverall();
    const rain = Object.fromEntries((snap.weather.days || []).map((d) => [d.date, d]));
    const cols = dayCols(snap);
    if (!cols.length) return "";
    return `<div class="days" role="list" style="grid-template-columns: repeat(${cols.length}, 1fr)">${cols.map((c, i) => {
      const lvl = c.results.filter((r) => !skip.has(r.id)).reduce((w, r) => (LEVEL_ORDER.indexOf(r.level) > LEVEL_ORDER.indexOf(w) ? r.level : w), "unknown");
      const w = rain[c.date] || {};
      const mm = w.precip_mm;
      const icon = mm == null ? "·" : mm >= 10 ? "🌧️" : mm >= 2 ? "🌦️" : (w.tmax_c ?? 0) >= 35 ? "🔆" : "☀️";
      return `<button class="day lvl-${lvl} ${i === state.dayPick ? "on" : ""}" data-i="${i}" role="listitem" type="button" aria-label="${esc(c.label)}: ${esc(LEVEL_WORD[lvl])}, ${mm == null ? "no rain data" : `${fmt(mm)} mm rain`}">
        <span class="dn">${esc(c.label)}</span><span class="di" aria-hidden="true">${icon}</span>
        <span class="dm">${mm == null ? "–" : `${fmt(Math.round(mm))} mm`}</span>
        <span class="dl"><span class="shape" aria-hidden="true">${LEVELS[lvl].shape}</span></span></button>`;
    }).join("")}</div><div class="day-detail" id="day-detail">${dayDetail(snap, state.dayPick)}</div>`;
  }

  function dayDetail(snap, i) {
    const skip = notOverall();
    const d = dayCols(snap)[i];
    if (!d) return "";
    const issues = d.results.filter((r) => hot(r) && !skip.has(r.id));
    const label = i === 0 ? "Today" : dayName(d.date);
    const w = (snap.weather.days || []).find((x) => x.date === d.date) || {};
    const wx = [w.tmax_c != null ? `up to ${fmt(Math.round(w.tmax_c))}°C` : null, w.wind_max_kmh != null ? `wind ${fmt(Math.round(w.wind_max_kmh))} km/h` : null].filter(Boolean).join(", ");
    return `<strong>${esc(label)}:</strong> ${issues.length ? esc(issues.map((r) => (PLAIN[r.id] || {})[r.level] || r.title).join(". ")) : "nothing to watch"}${wx ? ` <span class="muted">· ${esc(wx)}</span>` : ""}`;
  }

  function checksCard(snap) {
    const known = snap.now.filter((r) => r.level !== "unknown");
    const unknown = snap.now.filter((r) => r.level === "unknown");
    const rows = known.sort((a, b) => LEVEL_ORDER.indexOf(b.level) - LEVEL_ORDER.indexOf(a.level)).map((r) => {
      const P = PLAIN[r.id] || { name: r.title };
      return `<div class="check lvl-${esc(r.level)}"><span class="ic" aria-hidden="true">${RULE_ICON[r.id] || "•"}</span>
        <span class="cm"><span class="cn">${esc(P.name)}</span><span class="cw">${esc(P[r.level] || r.level)}</span></span>
        <span class="status-chip lvl-${esc(r.level)}"><span class="shape" aria-hidden="true">${LEVELS[r.level].shape}</span>${esc(LEVEL_WORD[r.level])}</span></div>`;
    }).join("");
    const unk = unknown.map((r) => (PLAIN[r.id] || { name: r.title }).name.toLowerCase());
    const canSample = snap.kind === "field";
    return `<div class="card"><h2>What we checked</h2>${rows || '<p class="muted small">No rule could be checked here.</p>'}
      ${unk.length ? `<div class="not-checked">Not checked here: ${esc(unk.join(", "))}. ${canSample ? "Add a sample with these measurements." : `These need a water test. <a href="#sampling">Measure it yourself →</a>`}</div>` : ""}</div>`;
  }

  function flowCard(snap) {
    const m = snap.model;
    if (!m || !m.today) return "";
    const sq = m.season_quantiles || {};
    const today = m.today.m3s;
    let bar = "";
    if (sq.p10 != null) {
      const lo = Math.min(sq.p10, today) * 0.8, hi = Math.max(sq.p90, today) * 1.15;
      const pos = (v) => `${(((v - lo) / (hi - lo)) * 100).toFixed(1)}%`;
      bar = `<div class="flowbar" role="img" aria-label="Today ${fmt(today)} cubic metres per second; usual for this date ${fmt(sq.p10)} to ${fmt(sq.p90)}">
          <div class="track"></div><div class="normal" style="left:${pos(sq.p10)};width:calc(${pos(sq.p90)} - ${pos(sq.p10)})"></div>
          <div class="marker" style="left:${pos(today)}"></div><div class="lbl" style="left:${pos(today)}">Today</div></div>
        <div class="flow-legend"><span>lower</span><span>▬ usual range for this date</span><span>higher</span></div>`;
    }
    const tr = flowTrend(m);
    const peak = m.forecast_peak;
    const month = new Intl.DateTimeFormat(undefined, { month: "long" }).format(new Date());
    return `<div class="card"><h2>River flow</h2>
      <div class="big-line">${esc(flowWords(m.pct_season))} for ${esc(month)}${tr ? ` · <span class="trend t-${esc(tr)}">${TREND[tr].arrow} ${esc(TREND[tr].word)}</span>` : ""}</div>
      ${bar}
      <div class="kv">
        <span class="k">Flow today</span><span class="v">${fmt(Math.round(today))} m³/s</span>
        <span class="k">Usual for this date</span><span class="v">${sq.p10 != null ? `${fmt(Math.round(sq.p10))}–${fmt(Math.round(sq.p90))} m³/s` : "–"}</span>
        ${peak ? `<span class="k">Highest in the next 7 days</span><span class="v">${fmt(Math.round(peak.m3s))} m³/s · ${esc(dayName(peak.date))}</span>` : ""}
      </div>
      <p class="tiny" style="margin:10px 0 0">From the GloFAS river model (about 5 km grid), compared with the same dates over ${esc(m.record_years)} years. Dams and canals may not be fully captured: trust official CWC flood warnings over this.</p></div>`;
  }

  function renderSite(snap) {
    const s = snap.site;
    const panel = $("#panel");
    const lvl = overallLevel(snap.now);
    const fresh = snap.readings.filter((r) => r.fresh);
    const stale = snap.readings.filter((r) => !r.fresh);
    const where = snap.kind === "model" ? [s.state, s.country].filter(Boolean).join(", ")
      : snap.kind === "field" ? `Your sampling site · ${s.water_body}` : [s.site_type, s.state].filter(Boolean).join(" · ");
    const basis = { model: "Based on the river model and weather", field: "Based on your samples and weather", sensors: "Based on live sensors and weather" }[snap.kind];
    if (state.dayPick == null || state.dayPickFor !== s.id) { state.dayPick = 0; state.dayPickFor = s.id; }

    panel.innerHTML = `
      <button class="back" id="back">← ${snap.kind === "field" ? "My sampling" : "All rivers"}</button>
      <section class="answer st-${lvl}">
        <div class="a-top">
          <div>
            <h1>${esc(titleCase(s.name))}</h1>
            <div class="where">${esc(where)}</div>
          </div>
          <button class="icon-btn ${snap.watched ? "on" : ""}" id="watch-btn" type="button" aria-pressed="${snap.watched}" title="${snap.watched ? "Remove from watchlist" : "Add to watchlist"}">${snap.watched ? "★" : "☆"}</button>
        </div>
        <div class="verdict"><span class="vs" aria-hidden="true">${LEVELS[lvl].shape}</span>${esc(HEADLINE[lvl])}</div>
        <p class="a-sum">${esc(plainSummary(snap))}</p>
        <div class="acts-row">${activityChips(snap)}</div>
        <div class="a-foot">
          <span>${esc(basis)} · updated ${esc(ago(hoursSince(snap.fetched_at)))}</span>
          <span class="a-actions">
            <button class="linkish" id="refresh-btn" type="button">↻ Refresh</button>
            <button class="linkish" id="share-btn" type="button">Share</button>
          </span>
        </div>
      </section>

      <div class="card"><h2>This week</h2>${dayStrip(snap)}</div>
      ${snap.kind === "field" ? renderFieldCards(snap) : ""}
      ${renderAlerts(snap)}
      ${checksCard(snap)}
      ${flowCard(snap)}
      <div class="card chart"><h2>${{ model: "Rain and river flow", field: "Rain and your samples", sensors: "Rain and the river" }[snap.kind]} <span class="aside">${{ model: "last 30 days + next 7", field: "last 90 days + next 7", sensors: "last 7 days" }[snap.kind]}</span></h2>
        ${snap.kind === "field" ? fieldParamSelect(snap) : ""}
        ${snap.kind === "sensors" && fresh.length ? `<div class="chart-controls"><label class="small muted" for="param-sel">Show</label>
          <select id="param-sel">${[...new Set(fresh.map((r) => r.name))].filter((n) => /^[a-z]/.test(n))
            .map((n) => `<option value="${esc(n)}" ${n === state.chartParam ? "selected" : ""}>${esc(pretty(n))}</option>`).join("")}</select></div>` : ""}
        <div id="chart"></div>
        <div class="chart-legend" id="chart-legend"></div>
        <details class="tbl"><summary>Show as a table</summary><div id="chart-table"></div></details>
      </div>
      ${snap.kind === "sensors" ? `<div class="card"><h2>Latest readings <span class="aside">older than ${esc(snap.max_age_hours)} h are ignored</span></h2>
        ${renderReadings(fresh, stale)}</div>` : ""}
      ${renderGauge(snap)}
      ${renderCyan(snap)}

      <details class="expert card" ${state.expertOpen ? "open" : ""}><summary>Details for experts <span class="tiny">rules, scores, sources</span></summary>
        <div class="expert-body">
          <h3>Every rule, with the numbers it used</h3>${renderRiskNow(snap)}
          <h3>Rules on the 7-day forecast</h3>${renderOutlook(snap)}
          <div id="acts-card"></div>
          <h3>Data sources</h3>${renderSources(snap)}
          <p class="tiny">Site id <code>${esc(s.id)}</code>${snap.sources.usgs ? ` · <a href="${esc(snap.sources.usgs.url)}" target="_blank" rel="noopener">USGS page ↗</a>` : ""}</p>
        </div>
      </details>
      <p class="disclaimer">Guidance only, not a health ruling. Check official advisories
      (${snap.kind === "sensors" ? "state beach programs, health departments, NWS" : "CWC flood forecasts, CPCB and state pollution control boards, local authorities"}) before swimming or eating fish.
      ${snap.kind === "field" ? "Field-kit results are screening values; CPCB classes formally need laboratory methods." : ""}</p>`;

    $("#back").addEventListener("click", () => (snap.kind === "field" ? goSampling() : goHome()));
    $("#refresh-btn").addEventListener("click", (e) => { e.target.disabled = true; e.target.textContent = "Refreshing…"; openSite(s.id, { refresh: true }); });
    $("#watch-btn").addEventListener("click", toggleWatch);
    $("#share-btn").addEventListener("click", async (e) => {
      const text = `${titleCase(s.name)}: ${HEADLINE[lvl]}. ${plainSummary(snap)}`;
      try {
        if (navigator.share) { await navigator.share({ title: "AquaSense", text, url: location.href }); return; }
        await navigator.clipboard.writeText(`${text} ${location.href}`); e.target.textContent = "✓ Copied";
      } catch (_) { /* cancelled */ }
    });
    panel.querySelectorAll(".day").forEach((b) => b.addEventListener("click", () => {
      state.dayPick = +b.dataset.i;
      panel.querySelectorAll(".day").forEach((x) => x.classList.toggle("on", x === b));
      $("#day-detail").innerHTML = dayDetail(snap, state.dayPick);
    }));
    panel.querySelector(".expert").addEventListener("toggle", (e) => { state.expertOpen = e.target.open; });
    $("#param-sel")?.addEventListener("change", (e) => { state.chartParam = e.target.value; loadChart(); });
    $("#field-param-sel")?.addEventListener("change", (e) => { state.fieldParam = e.target.value; loadChart(); });
    if (snap.kind === "field") wireFieldCards(snap);
    $("#toggle-stale")?.addEventListener("click", (e) => {
      const rows = panel.querySelectorAll(".stale-row");
      const show = rows[0]?.hidden;
      rows.forEach((r) => { r.hidden = !show; });
      e.target.textContent = show ? "Hide stale readings" : `Show ${rows.length} stale reading${rows.length === 1 ? "" : "s"}`;
    });
    panel.querySelectorAll("[data-tip]").forEach(attachTip);
    renderActivities();
    loadChart();
  }

  async function toggleWatch() {
    const snap = state.current;
    const btn = $("#watch-btn");
    btn.disabled = true;
    try {
      const res = await api(`/api/watchlist/${encodeURIComponent(snap.site.id)}`, { method: snap.watched ? "DELETE" : "POST" });
      state.watch = res.sites;
      snap.watched = !snap.watched;
      updateWatchedLayer(); updatePresetLayer();
      btn.textContent = snap.watched ? "★" : "☆";
      btn.classList.toggle("on", snap.watched);
      btn.setAttribute("aria-pressed", snap.watched);
      btn.title = snap.watched ? "Remove from watchlist" : "Add to watchlist";
    } catch (err) {
      alert(`Couldn't update the watchlist: ${err.message}`);
    } finally { btn.disabled = false; }
  }

  function ring(score, verdict) {
    const r = 34, c = 2 * Math.PI * r;
    const frac = score == null ? 0 : score / 100;
    return `<svg class="ring" viewBox="0 0 86 86" aria-hidden="true">
      <circle class="track" cx="43" cy="43" r="${r}" fill="none" stroke-width="8"/>
      <circle class="val" cx="43" cy="43" r="${r}" fill="none" stroke-width="8" stroke-linecap="round"
        stroke="${VERDICT_COLOR[verdict]}" stroke-dasharray="${c.toFixed(1)}" stroke-dashoffset="${(c * (1 - frac)).toFixed(1)}"
        transform="rotate(-90 43 43)"/>
      <text x="43" y="${score == null ? 51 : 48}" text-anchor="middle">${score == null ? "?" : score}</text>
      ${score == null ? "" : '<text class="of" x="43" y="61" text-anchor="middle">/ 100</text>'}
    </svg>`;
  }

  function renderActivities() {
    const snap = state.current;
    const keys = Object.keys(state.weights);
    const tiles = keys.map((k) => {
      const a = scoreActivity(k, snap.now, snap.facts);
      const why = a.avoid.length ? `High: ${a.avoid.join(", ")}`
        : a.verdict === "limited" ? "No water-quality data here"
        : a.reasons.length ? a.reasons.join(" · ") : "No penalties";
      return `<div class="act">${ring(a.score, a.verdict)}
        <div class="name">${ACT_ICON[k] || ""} ${esc(a.title)}</div>
        <div class="verdict v-${a.verdict}">${a.verdict === "avoid" ? "⛔ " : ""}${VERDICT[a.verdict]}</div>
        <div class="why">${esc(why)}</div></div>`;
    }).join("");
    const sliders = state.config.rules.map((r) => `<div>${RULE_ICON[r.id] || ""} ${esc(shortTitle(r.title))}</div>${keys.map((k) => `
      <div class="cell"><input type="range" min="0" max="100" step="5" value="${state.weights[k][r.id] ?? 0}"
        data-act="${esc(k)}" data-rule="${esc(r.id)}" aria-label="${esc(state.config.activities[k].title)} weight for ${esc(r.title)}">
        <span class="tiny">${state.weights[k][r.id] ?? 0}</span></div>`).join("")}`).join("");
    const card = $("#acts-card");
    const wasOpen = card.querySelector("details")?.open;
    card.innerHTML = `<h3>Activity scores <span class="tiny">score = 100 − Σ weight × level</span></h3>
      <div class="acts">${tiles}</div>
      <details class="weights" ${wasOpen ? "open" : ""}><summary>Adjust how much each risk matters</summary>
        <p class="tiny">A rule costs its full weight when High and half when Elevated. Some rules are hard stops: High means Avoid.
        Saved in this browser only.</p>
        <div class="wgrid"><div></div>${keys.map((k) => `<div class="h">${esc(state.config.activities[k].title)}</div>`).join("")}${sliders}</div>
        <button class="linkish" id="reset-w" style="margin-top:10px">Reset to defaults</button>
      </details>`;
    card.querySelectorAll("input[type=range]").forEach((inp) => inp.addEventListener("input", (e) => {
      state.weights[e.target.dataset.act][e.target.dataset.rule] = +e.target.value;
      localStorage.setItem("aquasense.weights", JSON.stringify(state.weights));
      renderActivities();
      card.querySelector(`input[data-act="${e.target.dataset.act}"][data-rule="${e.target.dataset.rule}"]`)?.focus();
    }));
    $("#reset-w").addEventListener("click", () => { localStorage.removeItem("aquasense.weights"); loadWeights(); renderActivities(); });
  }

  function renderAlerts(snap) {
    if (!snap.alerts.length) return "";
    return `<div class="card"><h2>Active weather alerts <span class="aside">NWS</span></h2>${snap.alerts.map((a) => `
      <div class="alert sev-${esc(a.severity)}"><strong>${esc(a.event)}</strong> · ${esc(a.severity)}<br>
      <span class="small">${esc(a.headline)}</span></div>`).join("")}</div>`;
  }

  function renderRiskNow(snap) {
    return snap.now.map((r) => {
      let because;
      if (r.because.length) because = `Because ${r.because.map(describeCond).join(" and ")}`;
      else if (r.level === "unknown") because = snap.kind === "field" ? `No measurement for this rule in the last ${snap.field.max_age_days} days`
        : snap.kind === "model" && ["low_oxygen", "cold_water", "sewage"].includes(r.id) ? "Needs a water measurement; none here" : "No data for this rule here";
      else because = "No threshold crossed";
      // On a field site, only list what a sample could supply (not US-only sensors or gauges).
      const miss = [...new Set(r.missing.filter((m) => snap.kind !== "field" || fieldParam(m) || m === "free_ammonia_n_mg_l").map(pretty))];
      const missing = miss.length && r.level !== "unknown" && snap.kind !== "model"
        ? ` <span class="tiny">· no data: ${miss.map(esc).join(", ")}</span>` : "";
      return `<div class="risk"><span class="ic" aria-hidden="true">${RULE_ICON[r.id] || "•"}</span>
        <span class="title">${esc(r.title)}</span>${pill(r.level)}
        <div class="because">${because}${missing}</div></div>`;
    }).join("");
  }

  function renderOutlook(snap) {
    const dayFmt = new Intl.DateTimeFormat(undefined, { weekday: "short", timeZone: "UTC" });
    const cols = [{ label: "Now", sub: "", results: snap.now, rain: snap.facts.rain_48h_mm, now: true }].concat(snap.outlook.map((d) => ({
      label: dayFmt.format(new Date(`${d.date}T12:00:00Z`)), sub: String(+d.date.slice(8)), results: d.results, rain: d.facts.rain_48h_mm })));
    const ruleIds = state.config.rules.map((r) => r.id).filter((id) => cols.some((c) => c.results.some((r) => r.id === id && r.level !== "unknown")));
    let html = `<div class="outlook" style="grid-template-columns: auto repeat(${cols.length}, minmax(36px, 1fr))"><div></div>`;
    html += cols.map((c) => `<div class="dh">${esc(c.label)}<small>${esc(c.sub) || "&nbsp;"}</small></div>`).join("");
    html += `<div class="rl">🌧️ Rain, 48 h (mm)</div>` + cols.map((c) => `<div class="num">${c.rain == null ? "–" : fmt(c.rain)}</div>`).join("");
    for (const id of ruleIds) {
      const rule = ruleById(id);
      html += `<div class="rl">${RULE_ICON[id] || ""} ${esc(shortTitle(rule.title))}</div>`;
      for (const c of cols) {
        const r = c.results.find((x) => x.id === id);
        if (!r || r.level === "unknown") { html += `<div class="c none" data-tip="No data for this day">–</div>`; continue; }
        const tip = `${rule.title}: ${LEVELS[r.level].label}. ${r.because.length ? r.because.join("; ") : "No threshold crossed"}`;
        html += `<div class="c lv-${esc(r.level)}${c.now ? " now" : ""}" data-tip="${esc(tip)}" aria-label="${esc(tip)}">${LEVELS[r.level].shape}</div>`;
      }
    }
    html += "</div>";
    html += `<p class="tiny" style="margin:10px 0 0">Forecast days use rain over that day and the day before, max air temperature and wind${
      snap.model ? ", plus the river model's flow forecast" : snap.kind === "sensors" ? ", plus the NOAA river stage forecast where one exists" : ""}. Rules that need a water sensor can't be forecast, so they show “–”.</p>`;
    return html;
  }

  function renderReadings(fresh, stale) {
    const row = (r, cls) => `<tr class="${cls}" ${cls ? "hidden" : ""}>
      <td>${esc(pretty(r.name))}${r.used ? "" : r.fresh ? ' <span class="used">(second sensor)</span>' : ""}</td>
      <td class="v">${fmt(r.value)} ${esc(cleanUnit(r.unit))}</td>
      <td class="a"><span class="badge ${r.fresh ? "" : "stale"}" title="${esc(r.time)}">${r.fresh ? esc(ago(r.age_hours)) : `stale · ${esc(r.time.slice(0, 10))}`}</span></td></tr>`;
    if (!fresh.length && !stale.length) return '<p class="muted small">This site reports no continuous sensor data.</p>';
    return `<table class="readings">${fresh.map((r) => row(r, "")).join("")}${stale.map((r) => row(r, "stale-row")).join("")}</table>
      ${stale.length ? `<button class="linkish" id="toggle-stale" style="margin-top:8px">Show ${stale.length} stale reading${stale.length === 1 ? "" : "s"}</button>` : ""}`;
  }

  function renderGauge(snap) {
    const g = snap.gauge;
    if (!g) return "";
    const stages = Object.entries(g.flood_stages).sort((a, b) => a[1] - b[1])
      .map(([k, v]) => `<span class="chip">${esc(k[0].toUpperCase() + k.slice(1))} ${fmt(v)} ${esc(g.stage_unit)}</span>`).join("");
    const peak = g.forecast.length ? g.forecast.reduce((a, b) => (b.stage > a.stage ? b : a)) : null;
    const when = peak ? new Intl.DateTimeFormat(undefined, { weekday: "short", hour: "numeric", minute: "2-digit", timeZone: snap.weather.timezone || undefined }).format(new Date(peak.time)) : "";
    const cat = (g.observed.category || "").replace(/_/g, " ");
    return `<div class="card"><h2>Flood gauge <span class="aside">NOAA ${esc(g.lid)}</span></h2>
      <div class="kv" style="margin-top:0">
        <span class="k">Stage now</span><span class="v">${g.observed.stage != null ? `${fmt(g.observed.stage)} ${esc(g.stage_unit)}` : "n/a"} · ${esc(cat || "unknown")}</span>
        ${peak ? `<span class="k">Forecast peak</span><span class="v">${fmt(peak.stage)} ${esc(g.stage_unit)} · ${esc(when)}</span>` : ""}
      </div>
      <div class="chips">${stages || '<span class="tiny">No flood stages defined for this gauge</span>'}</div></div>`;
  }

  function renderCyan(snap) {
    const c = snap.cyan;
    if (!c) return "";
    return `<div class="card"><h2>Satellite bloom estimate <span class="aside">EPA CyAN</span></h2>
      <div><strong>${fmt(Math.round(c.cells_ml))}</strong> cells/mL cyanobacteria · image ${esc(c.time.slice(0, 10))} (${esc(fmt(c.age_days))} days old)</div>
      <div class="note">${c.used ? "Used by the algal-bloom rule (elevated ≥ 20,000, high ≥ 100,000 cells/mL)." : esc(c.note || "Not used.")}</div></div>`;
  }

  function renderSources(snap) {
    const label = { ok: "ok", none: "no data here", error: "unavailable" };
    const factsBy = {};
    for (const [f, src] of Object.entries(snap.fact_sources)) (factsBy[src] = factsBy[src] || []).push(pretty(f));
    return `<ul class="sources">${Object.entries(snap.sources).map(([k, s]) => `
      <li><span class="${s.status === "ok" ? "ok" : s.status === "error" ? "err" : "na"}">${s.status === "ok" ? "✓" : s.status === "error" ? "✕" : "–"}</span>
      <span>${s.url ? `<a href="${esc(s.url)}" target="_blank" rel="noopener">${esc(s.title)}</a>` : esc(s.title)}
      ${factsBy[k] ? `<br><span class="tiny">feeds: ${esc(factsBy[k].join(", "))}</span>` : ""}
      ${s.error ? `<br><span class="tiny">${esc(s.error)}</span>` : ""}</span>
      <span class="st">${esc(label[s.status] || s.status)}</span></li>`).join("")}</ul>`;
  }

  // ---------------------------------------------------------------- field site page
  const opSym = (op) => ({ ">=": "≥", "<=": "≤", "<": "<", ">": ">" }[op] || op);
  const localDT = (iso) => new Intl.DateTimeFormat(undefined, { day: "numeric", month: "short", year: "numeric", hour: "numeric", minute: "2-digit" }).format(new Date(iso));

  function fieldParamSelect(snap) {
    const names = [...new Set(snap.field.samples.flatMap((x) => Object.keys(x.values)))]
      .filter((n) => { const p = fieldParam(n); return p && !["0/1", "0-3"].includes(p.unit); });
    if (!names.length) return "";
    if (!state.fieldParam || !names.includes(state.fieldParam)) state.fieldParam = FIELD_CHART_PREF.find((n) => names.includes(n)) || names[0];
    return `<div class="chart-controls"><label class="small muted" for="field-param-sel">Show</label>
      <select id="field-param-sel">${names.map((n) => `<option value="${esc(n)}" ${n === state.fieldParam ? "selected" : ""}>${esc(pretty(n))}</option>`).join("")}</select></div>`;
  }

  function cpcbCard(f) {
    if (!f.cpcb) {
      return `<div class="card"><h2>CPCB water quality class</h2><p class="muted small">No sample in the last ${f.max_age_days} days.
        Add one to check the water against the CPCB use classes (A–E) and the bathing-water criteria.</p></div>`;
    }
    const c = f.cpcb;
    const checks = (list) => list.map((k) => `<span class="chip ${k.ok === false ? "bad" : k.ok ? "good" : ""}" title="${esc(pretty(k.param))}">${esc(pretty(k.param))}
      ${k.value == null ? "– " : fmt(k.value)} ${opSym(k.op)} ${fmt(k.limit)}</span>`).join("");
    const row = (title, use, x) => `<details class="cls-row st-${x.status}"><summary>
        <span class="cls">${esc(title)}</span><span class="use">${esc(use)}</span>
        <span class="cls-st">${CPCB_STATUS[x.status].icon} ${CPCB_STATUS[x.status].word}</span></summary>
        <div class="chips">${checks(x.checks)}</div>
        ${x.missing.length ? `<div class="tiny">Missing: ${esc(x.missing.map(pretty).join(", "))}</div>` : ""}</details>`;
    const bath = c.bathing;
    return `<div class="card"><h2>CPCB water quality class <span class="aside">samples from the last ${f.max_age_days} days</span></h2>
      <div class="cls-label">${esc(c.label)}</div>
      ${c.classes.map((x) => row(`Class ${x.class}`, x.use, x)).join("")}
      ${row("Bathing", bath.title + (bath.desirable === "meets" ? " (desirable level met)" : ""), bath)}
      <p class="tiny" style="margin:10px 0 0">Each class is met only if every one of its parameters was measured and passes. Criteria copied
      from CPCB publications: check them against the current CPCB text before citing.</p></div>`;
  }

  // Estimated oxygen from the ML model (colab_oxygen_model/), from the yearly ranges of this site's samples.
  function oxygenCard(f) {
    const o = f.oxygen;
    if (!o || o.status === "unavailable" || !f.n_samples) return "";
    const head = `<h2>Oxygen estimate <span class="aside">ML model · last ${o.window_days} days of samples</span></h2>`;
    if (o.status === "needs") {
      return `<div class="card" id="o2-card">${head}<p class="muted small">Add ${esc(o.missing.join(", "))} to estimate the lowest
        dissolved oxygen this year. The model was trained on CPCB lab results and needs BOD, water temperature and pH.</p></div>`;
    }
    if (o.status !== "ok") return `<div class="card" id="o2-card">${head}<p class="muted small">Can't estimate: ${esc(o.reason || "unknown error")}</p></div>`;
    const low = o.low_do_likely;
    const measured = o.measured_do_min != null
      ? `<span class="k">You measured (lowest of ${o.n_do_measured})</span><span class="v">${fmt(o.measured_do_min)} mg/L</span>` : "";
    const ctx = [o.river ? `river ${esc(o.river)}` : "river not recognised", o.state ? `state ${esc(o.state)}` : "state not recognised"].join(" · ");
    const acc = o.accuracy || {};
    return `<div class="card" id="o2-card">${head}
      <div class="stat" style="padding:0 0 6px"><div class="k">Lowest dissolved oxygen this year (estimated)</div>
        <div class="v">≈ ${fmt(o.do_min_mg_l)}<small>mg/L</small></div></div>
      <div class="chips"><span class="chip ${low ? "bad" : ""}">${low
        ? `▲ Likely below ${fmt(o.threshold_mg_l)} mg/L: measure DO`
        : `○ Probably above ${fmt(o.threshold_mg_l)} mg/L (not a guarantee)`}</span>
        ${o.basis === "single" ? '<span class="chip">From one sample: rough</span>' : ""}</div>
      <div class="kv">
        <span class="k">Samples used</span><span class="v">${o.n_samples}</span>
        ${measured}
        <span class="k">Matched to</span><span class="v">${ctx}</span>
      </div>
      <p class="tiny" style="margin:10px 0 0">A machine-learning estimate from BOD, temperature, pH${o.optional_missing.length < 4 ? ", conductivity, nitrate and coliform where given" : ""},
        trained on 1,945 CPCB station-years (2016–2023). On stations it never saw it was off by about ${acc.mae_mg_l != null ? fmt(acc.mae_mg_l) : "0.6"} mg/L
        and caught ${acc.low_do_recall != null ? Math.round(acc.low_do_recall * 100) : 57}% of low-oxygen years, so treat “probably above” as a hint, not a clear.
        ${o.basis === "single" ? "It learned from yearly ranges; several samples across the year give a better estimate." : ""}
        ${!o.river || !o.state ? "Unrecognised river or state makes it less accurate." : ""}</p></div>`;
  }

  function sampleSummary(x) {
    const pref = ["secchi_cm", "turbidity_ntu", "ph", "do_mg_l", "bod_mg_l", "fecal_coliform_mpn", "water_temp_c"];
    const keys = Object.keys(x.values).sort((a, b) => (pref.indexOf(a) + 1 || 99) - (pref.indexOf(b) + 1 || 99)).slice(0, 4);
    return keys.map((k) => `<span class="chip">${esc(pretty(k))} ${fmt(x.values[k])}</span>`).join("");
  }

  function sampleDetail(x) {
    const ctx = x.context;
    const vals = Object.entries({ ...x.values, ...x.derived }).map(([k, v]) => {
      const meta = fieldParam(k) || {};
      const shown = meta.unit === "0/1" ? (v ? "Yes" : "No") : meta.unit === "0-3" ? `${fmt(v)} of 3`
        : `${fmt(v)} ${esc(meta.unit || (k === "free_ammonia_n_mg_l" ? "mg/L as N" : ""))}`;
      return `<span class="k">${esc(pretty(k))}</span><span class="v">${shown}</span>`;
    }).join("");
    let c = '<p class="tiny">Weather, flow and satellite context is still being added.</p>';
    if (ctx) {
      const w = ctx.weather || {}, fl = ctx.flow || {}, s2 = (ctx.sentinel2 || {}).closest;
      c = `<div class="kv">
        <span class="k">Season</span><span class="v">${esc(ctx.season)}</span>
        <span class="k">Rain, 48 h before</span><span class="v">${w.rain_48h_mm != null ? `${fmt(w.rain_48h_mm)} mm` : "–"}</span>
        <span class="k">Rain, 7 days before</span><span class="v">${w.rain_7d_mm != null ? `${fmt(w.rain_7d_mm)} mm` : "–"}</span>
        <span class="k">Dry days before</span><span class="v">${w.dry_days_before != null ? fmt(w.dry_days_before) : "–"}</span>
        ${fl.discharge_m3s != null ? `<span class="k">River flow (model)</span><span class="v">${fmt(fl.discharge_m3s)} m³/s${fl.flow_pct_season != null ? ` · ${ordinal(fl.flow_pct_season)} pct for the date` : ""}</span>` : ""}
        <span class="k">Sentinel-2 match</span><span class="v">${s2 ? `${esc(s2.platform)} · ${fmt(s2.hours_from_sample)} h · ${fmt(s2.cloud_pct)}% cloud` : "no pass within ±3 days"}</span>
      </div>${Object.keys(ctx.errors || {}).length ? `<p class="tiny">Unavailable: ${esc(Object.keys(ctx.errors).join(", "))}</p>` : ""}`;
    }
    return `<div class="sample-detail"><div class="kv" style="margin-top:0">${vals}</div>${c}
      ${x.notes ? `<p class="small">${esc(x.notes)}</p>` : ""}
      ${x.photo ? `<a href="/api/field/photos/${esc(x.photo)}" target="_blank" rel="noopener"><img class="sample-photo" src="/api/field/photos/${esc(x.photo)}" alt="Photo of the water at this sample"></a>` : ""}
      <div class="tiny">${esc(METHOD_LABEL(x.method))}${x.kit ? ` · ${esc(x.kit)}` : ""}${x.observer ? ` · ${esc(x.observer)}` : ""} · sample #${x.id}
        <button class="linkish danger" data-del="${x.id}" type="button">Delete sample</button></div></div>`;
  }
  const METHOD_LABEL = (m) => (state.fieldCat && state.fieldCat.methods[m]) || m;

  function sampleForm() {
    const cat = state.fieldCat;
    const now = new Date(Date.now() - new Date().getTimezoneOffset() * 6e4).toISOString().slice(0, 16);
    const groups = [...new Set(cat.params.map((p) => p.group))];
    const input = (p) => {
      const aria = `aria-label="${esc(p.label)}${p.unit && !["0/1", "0-3"].includes(p.unit) ? ` (${esc(p.unit)})` : ""}"`;
      if (p.unit === "0/1") return `<select name="v_${esc(p.name)}" ${aria}><option value="">–</option><option value="0">No</option><option value="1">Yes</option></select>`;
      if (p.unit === "0-3") return `<select name="v_${esc(p.name)}" ${aria}><option value="">–</option>${[0, 1, 2, 3].map((v) => `<option>${v}</option>`).join("")}</select>`;
      return `<input name="v_${esc(p.name)}" type="number" step="any" min="${p.min}" max="${p.max}" inputmode="decimal" ${aria}>`;
    };
    return `<form class="field-form" id="sample-form" novalidate>
      <div class="row2">
        <label>Date and time <input type="datetime-local" name="sampled_at" value="${now}" required></label>
        <label>Method <select name="method">${Object.entries(cat.methods).map(([k, v]) => `<option value="${esc(k)}">${esc(v)}</option>`).join("")}</select></label>
      </div>
      <div class="row2">
        <label>Kit / lab / instrument <input name="kit" maxlength="200" placeholder="brand, lot number"></label>
        <label>Observer <input name="observer" maxlength="120"></label>
      </div>
      ${groups.map((g) => `<fieldset><legend>${esc(g)}</legend><div class="pgrid">${cat.params.filter((p) => p.group === g).map((p) => `
        <label title="${esc(p.note)}">${esc(p.label)}${p.unit && !["0/1", "0-3"].includes(p.unit) ? ` <span class="unit">${esc(p.unit)}</span>` : ""}${input(p)}</label>`).join("")}</div></fieldset>`).join("")}
      <label>Notes <textarea name="notes" rows="2" maxlength="2000" placeholder="Weather, colour, smell, anything unusual"></textarea></label>
      <label>Photo of the water <input type="file" name="photo" accept="image/*" capture="environment"></label>
      <p class="tiny">Leave blank what you didn't measure. On saving, the rain before the sample, the modelled river flow and the
        nearest Sentinel-2 satellite pass are attached (takes a few seconds).</p>
      <div class="form-error" id="sf-err" hidden></div>
      <div class="actions"><button class="btn primary" type="submit">Save sample</button><button class="btn" type="button" id="sf-cancel">Cancel</button></div>
    </form>`;
  }

  function renderFieldCards(snap) {
    const f = snap.field;
    const rows = f.samples.slice().reverse().map((x) => `
      <tr class="srow" data-sid="${x.id}" tabindex="0"><td>${esc(localDT(x.sampled_at))}<div class="tiny">${esc(x.season)}</div></td>
        <td>${esc(METHOD_LABEL(x.method))}</td><td>${sampleSummary(x)}</td>
        <td>${x.cpcb_best ? `<span class="chip">Class ${esc(x.cpcb_best)}</span>` : '<span class="tiny">–</span>'}${x.photo ? " 📷" : ""}</td></tr>
      <tr class="sdetail" data-for="${x.id}" hidden><td colspan="4">${sampleDetail(x)}</td></tr>`).join("");
    return `${cpcbCard(f)}${oxygenCard(f)}
      <div class="card" id="samples-card"><h2>Field samples <span class="aside">${f.n_samples} total</span></h2>
        <div class="actions" style="margin:0 0 10px">
          <button class="btn primary" id="add-sample" type="button">＋ Add sample</button>
          ${f.n_samples ? `<a class="btn" href="/api/field/export.csv?site_id=${encodeURIComponent(snap.site.id)}">⬇ CSV for this site</a>` : ""}
        </div>
        <div id="sample-form-box" ${state.sampleFormOpen ? "" : "hidden"}>${sampleForm()}</div>
        ${rows ? `<table class="sample-table"><tr><th>When</th><th>Method</th><th>Measured</th><th>CPCB</th></tr>${rows}</table>
          <p class="tiny">Click a row for every value, the weather and flow at that time, and the satellite match.</p>`
          : '<p class="muted small">No samples yet.</p>'}
      </div>
      <div class="card" id="s2-card"><h2>Plan sampling days <span class="aside">Sentinel-2 passes</span></h2>
        <div class="loading small"><span class="spinner"></span>Checking recent satellite passes…</div></div>`;
  }

  function wireFieldCards(snap) {
    const box = $("#sample-form-box");
    $("#add-sample").addEventListener("click", () => { state.sampleFormOpen = true; box.hidden = false; box.querySelector("input").focus(); });
    $("#sf-cancel").addEventListener("click", () => { state.sampleFormOpen = false; box.hidden = true; });
    document.querySelectorAll(".srow").forEach((r) => {
      const toggle = () => { const d = document.querySelector(`.sdetail[data-for="${r.dataset.sid}"]`); d.hidden = !d.hidden; r.classList.toggle("open", !d.hidden); };
      r.addEventListener("click", toggle);
      r.addEventListener("keydown", (e) => { if (e.key === "Enter") toggle(); });
    });
    document.querySelectorAll("[data-del]").forEach((b) => b.addEventListener("click", async (e) => {
      e.stopPropagation();
      if (!confirm(`Delete sample #${b.dataset.del}? This can't be undone.`)) return;
      try {
        await api(`/api/field/samples/${b.dataset.del}`, { method: "DELETE" });
        await loadFieldSites();
        openSite(snap.site.id, { refresh: true });
      } catch (err) { alert(`Couldn't delete: ${err.message}`); }
    }));
    $("#sample-form").addEventListener("submit", (e) => submitSample(e, snap));
    loadOverpasses(snap);
  }

  async function photoDataUrl(file) {
    // Shrink phone photos (often 3-8 MB) to at most 1600 px before upload.
    const img = await createImageBitmap(file);
    const k = Math.min(1, 1600 / Math.max(img.width, img.height));
    const c = document.createElement("canvas");
    c.width = Math.round(img.width * k); c.height = Math.round(img.height * k);
    c.getContext("2d").drawImage(img, 0, 0, c.width, c.height);
    return c.toDataURL("image/jpeg", 0.85);
  }

  async function submitSample(e, snap) {
    e.preventDefault();
    const form = e.target;
    const err = $("#sf-err");
    const btn = form.querySelector("button[type=submit]");
    err.hidden = true;
    const fd = new FormData(form);
    const values = {};
    for (const [k, v] of fd.entries()) if (k.startsWith("v_") && String(v).trim() !== "") values[k.slice(2)] = +v;
    if (!Object.keys(values).length) { err.textContent = "Enter at least one measurement."; err.hidden = false; return; }
    if (!fd.get("sampled_at")) { err.textContent = "Enter the date and time of the sample."; err.hidden = false; return; }
    btn.disabled = true; btn.textContent = "Saving and fetching weather, flow, satellite…";
    try {
      const body = { sampled_at: new Date(fd.get("sampled_at")).toISOString(), method: fd.get("method"), kit: fd.get("kit"),
        observer: fd.get("observer"), notes: fd.get("notes"), values };
      const file = fd.get("photo");
      if (file && file.size) body.photo = await photoDataUrl(file);
      await api(`/api/field/sites/${encodeURIComponent(snap.site.id)}/samples`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
      state.sampleFormOpen = false;
      await loadFieldSites();
      openSite(snap.site.id, { refresh: true });
    } catch (ex) {
      err.textContent = ex.message; err.hidden = false;
      btn.disabled = false; btn.textContent = "Save sample";
    }
  }

  async function loadOverpasses(snap) {
    const card = $("#s2-card");
    try {
      const o = await api(`/api/field/sites/${encodeURIComponent(snap.site.id)}/overpasses`);
      if (state.current !== snap) return;
      const day = new Intl.DateTimeFormat(undefined, { weekday: "short", day: "numeric", month: "short" });
      const time = new Intl.DateTimeFormat(undefined, { hour: "numeric", minute: "2-digit" });
      const up = o.upcoming.map((u) => `<span class="chip s2-up">${esc(day.format(new Date(`${u.date}T${u.utc_time}:00Z`)))} · ~${esc(time.format(new Date(`${u.date}T${u.utc_time}:00Z`)))}</span>`).join("");
      const recent = o.recent.slice().reverse().map((r) => `<span class="chip ${r.cloud_pct != null && r.cloud_pct < 20 ? "good" : r.cloud_pct > 60 ? "bad" : ""}">${esc(day.format(new Date(r.datetime)))} · ${fmt(Math.round(r.cloud_pct))}% cloud</span>`).join("");
      card.innerHTML = `<h2>Plan sampling days <span class="aside">Sentinel-2 passes</span></h2>
        <p class="small muted" style="margin-top:0">Sample on a pass day, close to the pass time, so each sample can be compared with a satellite image (a “match-up”).</p>
        <div class="small"><strong>Expected next passes</strong></div><div class="chips">${up || '<span class="tiny">None estimated</span>'}</div>
        <div class="small" style="margin-top:10px"><strong>Recent passes</strong> <span class="tiny">cloud cover over the tile</span></div><div class="chips">${recent || '<span class="tiny">None found</span>'}</div>
        <p class="tiny" style="margin:10px 0 0">${esc(o.note)} Times are in your time zone. During the monsoon most passes are cloudy, so keep sampling anyway: radar (Sentinel-1) can fill gaps later.</p>`;
    } catch (err) {
      card.innerHTML = `<h2>Plan sampling days <span class="aside">Sentinel-2 passes</span></h2><p class="error small">Couldn't reach the satellite catalogue: ${esc(err.message)}</p>`;
    }
  }

  // ---------------------------------------------------------------- charts
  async function loadChart() {
    const snap = state.current;
    const el = $("#chart");
    if (!el) return;
    const tz = snap.weather.timezone;
    if (snap.kind === "field") {
      const param = state.fieldParam;
      const pts = snap.field.samples.filter((x) => param && x.values[param] != null)
        .map((x) => ({ t: Date.parse(x.sampled_at), v: x.values[param] })).sort((a, b) => a.t - b.t);
      const t = (d) => Date.parse(`${d}T12:00:00Z`);
      const days = snap.weather.days;
      const now = Date.now();
      const meta = fieldParam(param) || {};
      Hydrograph.render(el, { start: t(days[0].date) - 864e5 / 2, end: t(days[days.length - 1].date) + 864e5 / 2, now,
        rain: days.map((d) => ({ t: t(d.date), mm: d.precip_mm })), binHours: 24, series: pts,
        label: param ? pretty(param) : "No samples yet", unit: meta.unit || "", tz, tickDays: 14, dateOnly: true, markers: true, maxGapHours: 24 * 45 });
      $("#chart-legend").innerHTML = `<span><i></i>${esc(param ? pretty(param) : "samples")} (your samples)</span><span><i class="rain"></i>rain per day (faded = forecast)</span>`;
      $("#chart-table").innerHTML = `<table class="chart-table"><tr><th>Sample</th><th>${esc(param ? pretty(param) : "")}</th><th>Rain 48 h before (mm)</th></tr>${
        snap.field.samples.filter((x) => param && x.values[param] != null).slice().reverse().map((x) => `<tr><td>${esc(localDT(x.sampled_at))}</td><td>${fmt(x.values[param])}</td>
        <td>${x.context && x.context.weather && x.context.weather.rain_48h_mm != null ? fmt(x.context.weather.rain_48h_mm) : "–"}</td></tr>`).join("")}</table>`;
      return;
    }
    if (snap.kind === "model") {
      const series = snap.model.series || [];
      const t = (d) => Date.parse(`${d}T12:00:00Z`);
      const todayStr = snap.model.today ? snap.model.today.date : "";
      const past = series.filter((r) => r.date <= todayStr).map((r) => ({ t: t(r.date), v: r.m3s }));
      const fut = series.filter((r) => r.date > todayStr).map((r) => ({ t: t(r.date), v: r.m3s }));
      const band = series.filter((r) => r.date >= todayStr).map((r) => ({ t: t(r.date), lo: r.p25, hi: r.p75 }));
      const rain = snap.weather.days.map((d) => ({ t: t(d.date), mm: d.precip_mm }));
      if (!series.length) { el.innerHTML = '<p class="muted small">No model data for this point.</p>'; return; }
      const opts = { start: t(series[0].date) - 864e5 / 2, end: t(series[series.length - 1].date) + 864e5 / 2, now: Date.now(),
        rain, binHours: 24, series: past, forecast: fut, band, label: "River flow (model)", unit: "m³/s", tz, tickDays: 7, dateOnly: true };
      Hydrograph.render(el, opts);
      $("#chart-legend").innerHTML = '<span><i></i>modelled flow</span><span><i class="fc"></i>forecast</span><span><i class="band"></i>forecast spread (25–75%)</span><span><i class="rain"></i>rain (faded = forecast)</span>';
      $("#chart-table").innerHTML = modelTable(series, snap.weather.days);
      return;
    }
    const param = state.chartParam;
    if (!param) { el.innerHTML = '<p class="muted small">No fresh sensor data to chart.</p>'; return; }
    el.innerHTML = '<div class="loading small"><span class="spinner"></span>Loading 7 days of readings…</div>';
    try {
      const h = await api(`/api/sites/${encodeURIComponent(snap.site.id)}/history?parameter=${encodeURIComponent(param)}&days=7`);
      if (state.current !== snap || state.chartParam !== param) return;
      const unit = cleanUnit((snap.readings.find((r) => r.name === param) || {}).unit);
      const end = Date.now();
      const opts = { start: end - 7 * 864e5, end, now: end, binHours: 3, tz, tickDays: 1,
        rain: snap.weather.precip.map((p) => ({ t: Date.parse(p.time), mm: p.mm })),
        series: h.points.map((p) => ({ t: Date.parse(p.time), v: p.value })), label: pretty(param), unit };
      Hydrograph.render(el, opts);
      $("#chart-legend").innerHTML = `<span><i></i>${esc(pretty(param))} (hourly mean)</span><span><i class="rain"></i>rain per 3 h</span>`;
      $("#chart-table").innerHTML = sensorTable(h.points, snap.weather.precip, pretty(param), unit, tz);
    } catch (err) {
      el.innerHTML = `<p class="error small">Couldn't load history: ${esc(err.message)}</p>`;
    }
  }

  function sensorTable(points, precip, label, unit, tz) {
    const dayKey = new Intl.DateTimeFormat("en-CA", { timeZone: tz || undefined, year: "numeric", month: "2-digit", day: "2-digit" });
    const days = new Map();
    const get = (k) => days.get(k) || days.set(k, { vals: [], rain: 0 }).get(k);
    for (const p of points) get(dayKey.format(new Date(p.time))).vals.push(p.value);
    for (const p of precip) get(dayKey.format(new Date(p.time))).rain += p.mm || 0;
    const rows = [...days.entries()].sort().slice(-8).map(([d, x]) => {
      const n = x.vals.length;
      const cell = (v) => (v == null ? "–" : fmt(v));
      return `<tr><td>${esc(d)}</td><td>${cell(n ? x.vals.reduce((a, b) => a + b, 0) / n : null)}</td><td>${cell(n ? Math.min(...x.vals) : null)}</td><td>${cell(n ? Math.max(...x.vals) : null)}</td><td>${fmt(+x.rain.toFixed(1))}</td></tr>`;
    }).join("");
    return `<table class="chart-table"><tr><th>Day</th><th>Mean ${esc(label)}${unit ? ` (${esc(unit)})` : ""}</th><th>Min</th><th>Max</th><th>Rain (mm)</th></tr>${rows}</table>`;
  }

  function modelTable(series, days) {
    const rain = Object.fromEntries(days.map((d) => [d.date, d.precip_mm]));
    const today = new Date().toISOString().slice(0, 10);
    const rows = series.slice(-14).map((r) => `<tr><td>${esc(r.date)}${r.date > today ? " (fc)" : ""}</td><td>${fmt(r.m3s)}</td>
      <td>${r.date > today && r.p25 != null ? `${fmt(r.p25)}–${fmt(r.p75)}` : "–"}</td><td>${rain[r.date] != null ? fmt(rain[r.date]) : "–"}</td></tr>`).join("");
    return `<table class="chart-table"><tr><th>Day</th><th>Flow (m³/s)</th><th>Forecast spread</th><th>Rain (mm)</th></tr>${rows}</table>`;
  }

  // ---------------------------------------------------------------- tooltips
  function attachTip(el) {
    const tip = $("#tooltip");
    el.addEventListener("mouseenter", () => { tip.textContent = el.dataset.tip; tip.hidden = false; });
    el.addEventListener("mousemove", (e) => { tip.style.left = `${Math.min(e.clientX + 12, innerWidth - 300)}px`; tip.style.top = `${e.clientY + 12}px`; });
    el.addEventListener("mouseleave", () => { tip.hidden = true; });
  }

  // ---------------------------------------------------------------- search
  const results = $("#search-results");
  $("#search-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const q = $("#search-input").value.trim();
    if (!q) return;
    const idMatch = /^(?:USGS-)?(\d{8,15})$/i.exec(q);
    if (idMatch) { results.hidden = true; openSite(`USGS-${idMatch[1]}`); return; }
    results.innerHTML = '<li class="r-sub"><span class="spinner"></span>Searching…</li>';
    results.hidden = false;
    try {
      const res = await api(`/api/search?q=${encodeURIComponent(q)}`);
      if (!res.results.length) { results.innerHTML = '<li class="r-sub">No matches. Try a town, river or lake name.</li>'; return; }
      results.innerHTML = res.results.map((r, i) => `<li tabindex="0" data-i="${i}">
        <span class="r-name">${esc(r.short)} <span class="tiny">${esc(r.kind || "")}</span></span>
        <span class="r-sub">${esc(r.name)}</span></li>`).join("");
      results.querySelectorAll("li[data-i]").forEach((li) => {
        const go = () => goToResult(res.results[+li.dataset.i]);
        li.addEventListener("click", go);
        li.addEventListener("keydown", (ev) => { if (ev.key === "Enter") go(); });
      });
    } catch (err) {
      results.innerHTML = `<li class="r-sub">Search failed: ${esc(err.message)}</li>`;
    }
  });
  document.addEventListener("click", (e) => { if (!e.target.closest(".search")) results.hidden = true; });

  async function goToResult(r) {
    results.hidden = true;
    const [w, s, e, n] = r.bbox || [];
    const wide = r.bbox && (e - w > 0.3 || n - s > 0.3);
    if (wide) map.fitBounds([[w, s], [e, n]], { padding: 40, maxZoom: 11 });
    else map.flyTo({ center: [r.lon, r.lat], zoom: 10.5 });
    if (r.country_code === "US" || wide) return; // US: live sensor dots appear; big areas: let the user pick a river
    showHint('<span class="spinner"></span>Finding the nearest river…');
    try {
      const p = await api(`/api/point?lat=${r.lat.toFixed(4)}&lon=${r.lon.toFixed(4)}`);
      $("#map-hint").hidden = true;
      openSite(p.id);
    } catch (err) {
      showHint(err.status === 404 ? "No modelled river right here: click on a river on the map" : `Couldn't check this place: ${esc(err.message)}`, 6000);
    }
  }

  // ---------------------------------------------------------------- boot
  (async function boot() {
    setRegion(state.region, false);
    $("#panel").innerHTML = '<div class="skeleton" style="height:180px;margin-bottom:14px"></div><div class="skeleton" style="height:300px"></div>';
    try {
      [state.config, state.fieldCat] = await Promise.all([api("/api/rules"), api("/api/field/params")]);
      loadWeights();
      await Promise.all([loadWatchlist(), loadPresets(), loadFieldSites()]);
    } catch (err) {
      $("#panel").innerHTML = `<div class="error">Couldn't reach the AquaSense API: ${esc(err.message)}</div>`;
      return;
    }
    route(); // the panel doesn't wait for the map; map layers catch up on 'load'
    setInterval(async () => { // keep levels current while the page is open
      try {
        await Promise.all([loadWatchlist(), loadPresets(), loadFieldSites()]);
        if (document.querySelector("#fs-form")) return; // never wipe a half-filled form
        if (state.view === "home") renderHome();
        else if (state.view === "sampling") renderSampling();
      } catch (_) { /* offline */ }
    }, 5 * 60 * 1000);
  })();
})();
