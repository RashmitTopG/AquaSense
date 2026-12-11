/* Rain -> river view: two small panels sharing one time axis (never a dual y-axis).
   Top: rain bins (observed solid, forecast faded). Bottom: one river series (observed solid line, forecast dashed,
   optional spread band). One crosshair + tooltip across both panels.

   Hydrograph.render(el, {
     start, end, now,                 // ms since epoch
     rain: [{t, mm}], binHours,       // hourly or daily rain; binned to binHours
     series: [{t, v}], forecast: [{t, v}], band: [{t, lo, hi}],
     label, unit, tz, tickDays,       // tickDays: label every N days (1 for a week, 7 for a month)
     dateOnly,                         // tooltips show the date only (daily data)
     markers, maxGapHours              // dots on each point; join points up to this far apart (sparse samples)
   })
*/
(function () {
  "use strict";
  const NS = "http://www.w3.org/2000/svg";

  function svgEl(tag, attrs, parent) {
    const e = document.createElementNS(NS, tag);
    for (const [k, v] of Object.entries(attrs || {})) e.setAttribute(k, v);
    if (parent) parent.appendChild(e);
    return e;
  }

  function niceTicks(min, max, count) {
    const span = max - min || 1;
    const raw = span / count;
    const mag = Math.pow(10, Math.floor(Math.log10(raw)));
    const step = [1, 2, 2.5, 5, 10].map((m) => m * mag).find((s) => span / s <= count) || 10 * mag;
    const out = [];
    for (let v = Math.ceil(min / step) * step; v <= max + 1e-9; v += step) out.push(+v.toFixed(10));
    return out;
  }

  function fmtNum(v) {
    if (v == null || Number.isNaN(v)) return "–";
    const a = Math.abs(v);
    return v.toLocaleString(undefined, { maximumFractionDigits: a >= 100 ? 0 : a >= 10 ? 1 : 2 });
  }

  function render(container, o) {
    const tooltip = document.getElementById("tooltip");
    container.innerHTML = "";
    const W = Math.max(300, container.clientWidth || 420);
    const padL = 48, padR = 10;
    const rainTop = 24, rainH = 52, gap = 36, lineH = 150, axisH = 22;
    const lineTop = rainTop + rainH + gap;
    const H = lineTop + lineH + axisH;
    const { start, end } = o;
    const now = o.now ?? Date.now();
    const binMs = (o.binHours || 3) * 36e5;
    const x = (t) => padL + ((t - start) / (end - start)) * (W - padL - padR);

    const svg = svgEl("svg", { viewBox: `0 0 ${W} ${H}`, height: H, role: "img",
      "aria-label": `Rain and ${o.label} from ${new Date(start).toDateString()} to ${new Date(end).toDateString()}` }, container);

    // ---------- rain panel ----------
    const bins = new Map();
    for (const p of o.rain || []) {
      if (p.t < start || p.t >= end) continue;
      const b = Math.floor(p.t / binMs) * binMs;
      bins.set(b, (bins.get(b) || 0) + (p.mm || 0));
    }
    const rainMax = Math.max(1, ...bins.values());
    svgEl("text", { class: "ptitle", x: 0, y: rainTop - 12 }, svg).textContent =
      `Rain (mm per ${o.binHours === 24 ? "day" : `${o.binHours} h`})`;
    svgEl("line", { class: "gridline", x1: padL, x2: W - padR, y1: rainTop + rainH, y2: rainTop + rainH }, svg);
    svgEl("text", { x: padL - 6, y: rainTop + 4, "text-anchor": "end" }, svg).textContent = fmtNum(rainMax);
    svgEl("text", { x: padL - 6, y: rainTop + rainH, "text-anchor": "end" }, svg).textContent = "0";
    const bw = Math.max(1, x(start + binMs) - x(start) - 2); // 2px surface gap between bars
    for (const [b, v] of bins) {
      if (v <= 0) continue;
      const h = Math.max(1.5, (v / rainMax) * rainH);
      svgEl("rect", { class: b >= now ? "bar fc" : "bar", x: x(b) + 1, y: rainTop + rainH - h, width: bw, height: h,
        rx: Math.min(3, bw / 2) }, svg);
    }

    // ---------- river panel ----------
    const series = (o.series || []).filter((p) => p.t >= start && p.t <= end);
    const forecast = (o.forecast || []).filter((p) => p.t >= start && p.t <= end);
    const band = (o.band || []).filter((p) => p.t >= start && p.t <= end && p.lo != null && p.hi != null);
    svgEl("text", { class: "ptitle", x: 0, y: lineTop - 14 }, svg).textContent = `${o.label}${o.unit ? ` (${o.unit})` : ""}`;
    const all = [...series, ...forecast].map((p) => p.v).concat(band.flatMap((b) => [b.lo, b.hi]));
    let y = null;
    if (!all.length) {
      svgEl("text", { x: W / 2, y: lineTop + lineH / 2, "text-anchor": "middle" }, svg).textContent = "No data in this window";
    } else {
      let lo = Math.min(...all), hi = Math.max(...all);
      if (lo === hi) { lo -= Math.abs(lo) * 0.1 || 1; hi += Math.abs(hi) * 0.1 || 1; }
      const pad = (hi - lo) * 0.08;
      lo = Math.max(lo - pad, Math.min(...all) >= 0 ? 0 : -Infinity); hi += pad;
      const ticks = niceTicks(lo, hi, 4);
      y = (v) => lineTop + lineH - ((v - lo) / (hi - lo)) * lineH;
      for (const tv of ticks) {
        svgEl("line", { class: "gridline", x1: padL, x2: W - padR, y1: y(tv), y2: y(tv) }, svg);
        svgEl("text", { x: padL - 6, y: y(tv) + 3, "text-anchor": "end" }, svg).textContent = fmtNum(tv);
      }
      if (band.length > 1) {
        const top = band.map((b) => `${x(b.t).toFixed(1)},${y(b.hi).toFixed(1)}`);
        const bot = band.slice().reverse().map((b) => `${x(b.t).toFixed(1)},${y(b.lo).toFixed(1)}`);
        svgEl("path", { class: "band", d: `M${top.join("L")}L${bot.join("L")}Z` }, svg);
      }
      const path = (pts, maxGap) => {
        let d = "";
        pts.forEach((p, i) => {
          const brk = i === 0 || p.t - pts[i - 1].t > maxGap; // don't bridge gaps in the record
          d += `${brk ? "M" : "L"}${x(p.t).toFixed(1)},${y(p.v).toFixed(1)}`;
        });
        return d;
      };
      const maxGap = o.maxGapHours ? o.maxGapHours * 36e5 : Math.max(3 * 36e5, 1.5 * (o.binHours || 1) * 36e5);
      if (series.length) svgEl("path", { class: "line", d: path(series, maxGap) }, svg);
      if (o.markers) for (const p of series) svgEl("circle", { class: "pt", cx: x(p.t), cy: y(p.v), r: 4 }, svg);
      if (forecast.length) {
        const joined = series.length ? [series[series.length - 1], ...forecast] : forecast;
        svgEl("path", { class: "line fc", d: path(joined, maxGap) }, svg);
      }
    }

    // ---------- shared time axis (local midnights in the site's time zone) ----------
    const hourFmt = new Intl.DateTimeFormat("en-US", { hour: "numeric", hourCycle: "h23", timeZone: o.tz || undefined });
    const dayFmt = new Intl.DateTimeFormat(undefined, o.tickDays > 1
      ? { day: "numeric", month: "short", timeZone: o.tz || undefined }
      : { weekday: "short", day: "numeric", timeZone: o.tz || undefined });
    let k = 0;
    for (let t = Math.ceil(start / 36e5) * 36e5; t <= end; t += 36e5) {
      if (+hourFmt.format(new Date(t)) % 24 !== 0) continue;
      if (k++ % (o.tickDays || 1) !== 0) continue;
      svgEl("line", { class: "gridline", x1: x(t), x2: x(t), y1: rainTop, y2: lineTop + lineH }, svg);
      svgEl("text", { x: x(t) + 3, y: lineTop + lineH + 14 }, svg).textContent = dayFmt.format(new Date(t));
    }
    if (now > start && now < end) {
      svgEl("line", { class: "nowline", x1: x(now), x2: x(now), y1: rainTop - 4, y2: lineTop + lineH }, svg);
      svgEl("text", { x: x(now) + 3, y: rainTop - 2, style: "font-weight:600" }, svg).textContent = "now";
    }

    // ---------- hover ----------
    const xhair = svgEl("line", { class: "xhair", y1: rainTop, y2: lineTop + lineH, visibility: "hidden" }, svg);
    const dot = svgEl("circle", { class: "hoverdot", r: 4, visibility: "hidden" }, svg);
    const hit = svgEl("rect", { x: padL, y: 0, width: W - padL - padR, height: lineTop + lineH, fill: "transparent" }, svg);
    const fullFmt = new Intl.DateTimeFormat(undefined, o.dateOnly
      ? { weekday: "short", month: "short", day: "numeric", timeZone: o.tz || undefined }
      : { weekday: "short", month: "short", day: "numeric", hour: "numeric", minute: "2-digit", timeZone: o.tz || undefined });
    const pts = [...series.map((p) => ({ ...p, fc: false })), ...forecast.map((p) => ({ ...p, fc: true }))];
    const bandAt = new Map(band.map((b) => [b.t, b]));
    function hide() { xhair.setAttribute("visibility", "hidden"); dot.setAttribute("visibility", "hidden"); tooltip.hidden = true; }
    hit.addEventListener("mouseleave", hide);
    hit.addEventListener("mousemove", (ev) => {
      const r = svg.getBoundingClientRect();
      const px = ((ev.clientX - r.left) / r.width) * W;
      const t = start + ((px - padL) / (W - padL - padR)) * (end - start);
      let best = null;
      for (const p of pts) if (!best || Math.abs(p.t - t) < Math.abs(best.t - t)) best = p;
      const near = best && Math.abs(best.t - t) < Math.max(o.markers ? 36 * 36e5 : 3 * 36e5, binMs);
      const tt = near ? best.t : t;
      xhair.setAttribute("x1", x(tt)); xhair.setAttribute("x2", x(tt)); xhair.setAttribute("visibility", "visible");
      const rain = bins.get(Math.floor(tt / binMs) * binMs) || 0;
      let html = `<strong>${fullFmt.format(new Date(tt))}</strong>${near && best.fc ? " · forecast" : ""}<br>`;
      if (near && y) {
        dot.setAttribute("cx", x(best.t)); dot.setAttribute("cy", y(best.v)); dot.setAttribute("visibility", "visible");
        html += `${o.label}: <strong>${fmtNum(best.v)}</strong> ${o.unit || ""}<br>`;
        const b = bandAt.get(best.t);
        if (b && b.hi > b.lo) html += `Forecast spread: ${fmtNum(b.lo)}–${fmtNum(b.hi)}<br>`;
      } else {
        dot.setAttribute("visibility", "hidden");
        html += `${o.label}: no value<br>`;
      }
      html += `Rain: ${fmtNum(rain)} mm`;
      tooltip.innerHTML = html;
      tooltip.hidden = false;
      tooltip.style.left = `${Math.min(ev.clientX + 14, window.innerWidth - 300)}px`;
      tooltip.style.top = `${ev.clientY + 14}px`;
    });
  }

  window.Hydrograph = { render, fmtNum };
})();
