"""Offline tests: rules engine, scoring, flood levels and fact building. No network.

    python3 -m unittest discover -s tests -v
"""
import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from aquasense import service  # noqa: E402
from unittest import mock  # noqa: E402

from aquasense.fetchers import glofas, nwps, nws  # noqa: E402
from aquasense.rules.engine import evaluate, evaluate_all, load_activities, load_rules  # noqa: E402
from aquasense.rules.scoring import score_activity  # noqa: E402

RULES = {r["id"]: r for r in load_rules()}


def level(rule_id, **facts):
    return evaluate(RULES[rule_id], facts)


class EngineTests(unittest.TestCase):
    def test_thresholds_top_down(self):
        self.assertEqual(level("runoff", rain_48h_mm=60)["level"], "high")
        self.assertEqual(level("runoff", rain_48h_mm=30)["level"], "elevated")
        self.assertEqual(level("runoff", rain_48h_mm=5)["level"], "low")

    def test_because_names_the_condition(self):
        r = level("runoff", rain_48h_mm=30, turbidity_fnu=10)
        self.assertEqual(r["because"], ["rain_48h_mm = 30 >= 25"])

    def test_all_needs_every_condition(self):
        self.assertEqual(level("algal_bloom", water_temp_c=28, wind_max_kmh=5)["level"], "high")
        # warm but windy: the 'all' for high fails, the 'any' for elevated fires on water temp
        self.assertEqual(level("algal_bloom", water_temp_c=28, wind_max_kmh=30)["level"], "elevated")

    def test_missing_facts_are_reported_and_unknown_when_all_missing(self):
        r = level("low_oxygen")
        self.assertEqual(r["level"], "unknown")
        self.assertEqual(r["missing"], ["do_mg_l", "free_ammonia_n_mg_l"])
        r = level("runoff", rain_48h_mm=0)
        self.assertEqual(r["level"], "low")
        self.assertIn("turbidity_fnu", r["missing"])

    def test_flood_from_gauge_or_alert(self):
        self.assertEqual(level("flood", flood_stage_level=0, nws_flood_alert=0)["level"], "low")
        self.assertEqual(level("flood", flood_stage_level=1)["level"], "elevated")
        self.assertEqual(level("flood", nws_flood_alert=2)["level"], "high")
        self.assertEqual(level("flood", flood_forecast_level=2)["level"], "elevated")

    def test_empty_rule_list_is_respected(self):
        self.assertEqual(evaluate_all({"rain_48h_mm": 100}, []), [])


class ScoringTests(unittest.TestCase):
    def setUp(self):
        self.swim = load_activities()["swim"]

    def results(self, **levels):
        return [{"id": rid, "title": RULES[rid]["title"], "level": levels.get(rid, "low")} for rid in RULES]

    def test_all_low_is_perfect(self):
        a = score_activity(self.swim, self.results())
        self.assertEqual((a["score"], a["verdict"]), (100, "good"))

    def test_elevated_costs_half_the_weight(self):
        w = self.swim["weights"]["runoff"]
        a = score_activity(self.swim, self.results(runoff="elevated"))
        self.assertEqual(a["score"], round(100 - w / 2))

    def test_hard_stop_rule_forces_avoid(self):
        a = score_activity(self.swim, self.results(flood="high"))
        self.assertEqual(a["verdict"], "avoid")
        self.assertEqual(a["avoid_because"], ["flood"])

    def test_unknown_is_not_penalised_but_listed(self):
        a = score_activity(self.swim, self.results(low_oxygen="unknown", cold_water="unknown"))
        self.assertEqual(a["score"], 100)
        self.assertIn("cold_water", a["unknown"])

    def test_worst_level_skips_rules_not_in_overall(self):
        res = self.results(cold_water="high")
        self.assertEqual(service.worst_level(res), "low")
        res = self.results(cold_water="high", runoff="elevated")
        self.assertEqual(service.worst_level(res), "elevated")


class FloodTests(unittest.TestCase):
    STAGES = {"action": 5, "minor": 10, "moderate": 12, "major": 14}

    def test_stage_level(self):
        self.assertEqual(nwps.stage_level(4.2, self.STAGES), 0)
        self.assertEqual(nwps.stage_level(5, self.STAGES), 1)
        self.assertEqual(nwps.stage_level(12.5, self.STAGES), 3)
        self.assertIsNone(nwps.stage_level(None, self.STAGES))
        self.assertIsNone(nwps.stage_level(3, {}))

    def test_stage_level_with_missing_thresholds(self):
        # gauge defines minor/moderate but no action or major stage
        self.assertEqual(nwps.stage_level(11, {"minor": 10, "moderate": 12}), 2)

    def test_daily_peak_in_local_time(self):
        gauge = {"flood_stages": self.STAGES, "forecast": [
            {"time": "2026-12-11T03:00:00Z", "stage": 11},   # still Dec 10 at UTC-5
            {"time": "2026-12-11T18:00:00Z", "stage": 4},
            {"time": "2026-12-12T18:00:00Z", "stage": 6},
        ]}
        self.assertEqual(nwps.daily_forecast_levels(gauge, -5 * 3600),
                         {"2026-12-10": 2, "2026-12-11": 0, "2026-12-12": 1})

    def test_nws_flood_alert_level(self):
        self.assertEqual(nws.flood_alert_level([{"event": "Wind Advisory"}]), 0)
        self.assertEqual(nws.flood_alert_level([{"event": "Flood Watch"}]), 1)
        self.assertEqual(nws.flood_alert_level([{"event": "Flood Watch"}, {"event": "Flash Flood Warning"}]), 2)


def fake_weather(rain_past_hour=2.0):
    """Open-Meteo-shaped dict: 3 past days + 4 forecast days, UTC, 2 mm/h of rain in the last 10 hours."""
    now = datetime.now(timezone.utc).replace(tzinfo=None, minute=0, second=0, microsecond=0)
    start = (now - timedelta(days=3)).replace(hour=0)
    hours = [start + timedelta(hours=i) for i in range(7 * 24)]
    precip = [rain_past_hour if now - timedelta(hours=10) < t <= now else 0.0 for t in hours]
    days = [(start + timedelta(days=i)).date().isoformat() for i in range(7)]
    return {
        "utc_offset_seconds": 0, "timezone": "UTC",
        "hourly": {"time": [t.isoformat(timespec="minutes") for t in hours], "precipitation": precip},
        "daily": {"time": days, "precipitation_sum": [0, 0, 0, 0, 30, 0, 0],
                  "temperature_2m_max": [20] * 7, "wind_speed_10m_max": [10] * 7},
    }


class FactTests(unittest.TestCase):
    def test_build_facts_uses_fresh_primary_readings_only(self):
        latest = [
            {"name": "water_temp_c", "value": 24.0, "age_hours": 60000},
            {"name": "water_temp_c", "value": 8.0, "age_hours": 0.3},
            {"name": "do_mg_l", "value": 9.0, "age_hours": 60000},
            {"name": "99999", "value": 1.0, "age_hours": 0.1},  # unknown parameter code
        ]
        facts, stale = service.build_facts(latest, fake_weather())
        self.assertEqual(facts["water_temp_c"], 8.0)
        self.assertNotIn("do_mg_l", facts)
        self.assertNotIn("99999", facts)
        self.assertEqual(len(stale), 2)
        self.assertEqual(facts["rain_48h_mm"], 20.0)
        self.assertEqual(facts["air_tmax_c"], 20)

    def test_outlook_covers_future_days_and_flood_forecast(self):
        w = fake_weather()
        future = [d for d in w["daily"]["time"] if d > datetime.now(timezone.utc).date().isoformat()]
        out = service.build_outlook(w, {future[0]: {"flood_stage_level": 2}})
        self.assertEqual([d["date"] for d in out], future)
        first = {r["id"]: r["level"] for r in out[0]["results"]}
        self.assertEqual(first["flood"], "high")
        self.assertNotIn("low_oxygen", first)  # sensor-only rules can't be forecast
        # 30 mm falls on daily index 4, so days 4 and 5 both see >= 25 mm over 48 h
        rain_day = w["daily"]["time"][4]
        lv = {d["date"]: {r["id"]: r["level"] for r in d["results"]}["runoff"] for d in out}
        self.assertEqual(lv[rain_day], "elevated")


class GlobalModeTests(unittest.TestCase):
    def test_percentile_of(self):
        sample = list(range(100))
        self.assertEqual(glofas.percentile_of(50, sample), 50.5)
        self.assertEqual(glofas.percentile_of(-1, sample), 0.0)
        self.assertEqual(glofas.percentile_of(1000, sample), 100.0)
        self.assertIsNone(glofas.percentile_of(5, []))

    def test_season_sample_wraps_new_year(self):
        climate = {"2020-01-05": 1.0, "2020-12-28": 2.0, "2020-07-01": 3.0, "2021-01-20": 4.0}
        self.assertEqual(sorted(glofas.season_sample(climate, "2026-01-01")), [1.0, 2.0])

    def test_flow_rules(self):
        self.assertEqual(level("flood", flow_pct_all=99.7)["level"], "high")
        self.assertEqual(level("flood", flow_pct_all=98.5)["level"], "elevated")
        self.assertEqual(level("flood", flow_pct_all=60)["level"], "low")
        self.assertEqual(level("low_flow", flow_pct_season=1)["level"], "high")
        self.assertEqual(level("low_flow", flow_pct_season=8)["level"], "elevated")
        self.assertEqual(level("low_flow")["level"], "unknown")  # US sensor sites have no model flow

    def test_flow_facts(self):
        climate = {f"2020-{m:02d}-15": float(m) for m in range(1, 13)}  # one value per month: 1..12
        f = service.flow_facts(12.5, "2026-12-15", climate)
        self.assertEqual(f["flow_pct_all"], 100.0)
        self.assertEqual(f["flow_pct_season"], 100.0)  # only the Dec value (12) is in season

    def test_snap_prefers_nearest_big_cell_over_wettest(self):
        # 3x3 window (radius 1). Centre cell is dry; west neighbour carries 600, a far corner carries 1000.
        def fake_get_json(url, params, **kw):
            lats = params["latitude"].split(","); lons = params["longitude"].split(",")
            out = []
            for a, b in zip(lats, lons):
                a, b = float(a), float(b)
                v = 0.1
                if (round(a, 3), round(b, 3)) == (25.325, 82.975):
                    v = 600.0
                if (round(a, 3), round(b, 3)) == (25.375, 83.075):
                    v = 1000.0
                out.append({"daily": {"river_discharge": [v, v]}})
            return out
        with mock.patch.object(glofas, "get_json", fake_get_json):
            s = glofas.snap(25.33, 83.02, radius_cells=1)
        self.assertEqual((s["lat"], s["lon"]), (25.325, 82.975))  # 600 >= 0.5 * 1000 and nearer

    def test_snap_none_when_no_river(self):
        with mock.patch.object(glofas, "get_json", lambda url, params, **kw: [
                {"daily": {"river_discharge": [0.2]}} for _ in params["latitude"].split(",")]):
            self.assertIsNone(glofas.snap(20.0, 75.0, radius_cells=1))

    def test_geo_ids_round_trip(self):
        sid = service.geo_id(25.325, 83.025)
        self.assertEqual(sid, "GEO-25.325_83.025")
        self.assertTrue(service.GEO_ID.match(sid))
        self.assertTrue(service.GEO_ID.match("GEO--33.875_-70.125"))
        self.assertFalse(service.GEO_ID.match("GEO-25.3_83.0;drop"))

    def test_presets_resolve_without_network(self):
        p = service.presets()[0]
        with mock.patch.object(service.geocode, "reverse", side_effect=AssertionError("no network")):
            site = service.resolve_site(p["id"])
        self.assertEqual((site["name"], site["kind"]), (p["name"], "model"))

    def test_in_us(self):
        self.assertTrue(service.in_us(38.95, -77.13))
        self.assertFalse(service.in_us(25.3, 83.0))


class LimitedDataTests(unittest.TestCase):
    def test_swim_without_quality_facts_is_limited(self):
        swim = load_activities()["swim"]
        results = [{"id": rid, "title": RULES[rid]["title"], "level": "low"} for rid in RULES]
        a = score_activity(swim, results, {"rain_48h_mm": 0, "flow_pct_all": 50})
        self.assertEqual((a["verdict"], a["score"]), ("limited", None))
        a = score_activity(swim, results, {"water_temp_c": 22})
        self.assertEqual(a["verdict"], "good")

    def test_paddle_needs_no_quality_facts(self):
        paddle = load_activities()["paddle"]
        results = [{"id": rid, "title": RULES[rid]["title"], "level": "low"} for rid in RULES]
        self.assertEqual(score_activity(paddle, results, {})["verdict"], "good")

    def test_avoid_beats_limited(self):
        swim = load_activities()["swim"]
        results = [{"id": rid, "title": RULES[rid]["title"], "level": "high" if rid == "flood" else "low"} for rid in RULES]
        self.assertEqual(score_activity(swim, results, {})["verdict"], "avoid")


class RoundingTests(unittest.TestCase):
    def test_half_rounds_up_like_javascript(self):
        act = {"title": "Fish", "weights": {"runoff": 15}, "avoid_if_high": []}
        a = score_activity(act, [{"id": "runoff", "title": "Runoff", "level": "elevated"}])  # 100 - 7.5
        self.assertEqual(a["score"], 93)


if __name__ == "__main__":
    unittest.main()
