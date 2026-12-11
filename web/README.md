# web/

The map page, served by the FastAPI app at `/`. Plain HTML, CSS and JS with no build step.

- `index.html`: the shell. It loads MapLibre GL 4.7 from unpkg. The basemap is OpenFreeMap Positron (no key).
- `app.js`: map, watchlist, site panel and search. It talks only to `/api/*`. It repeats the activity-score formula from `aquasense/rules/scoring.py` so weights can be edited live (they're saved in localStorage); keep the two in step.
- `hydrograph.js`: the rain → river chart. Two panels share one time axis (no dual y-axis), with a crosshair tooltip.
- `style.css`: light and dark themes. Risk levels always pair a status color with a shape and a word (● Low, ▲ Elevated, ◆ High).
