"""Offline tests for India rules and field data: CPCB classes, free ammonia, dry spells, the new rules, sample
validation, CSV import/export and storage. No network (GloFAS snapping is patched out).

    python3 -m unittest discover -s tests -v
"""
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from aquasense import config, field, service  # noqa: E402
from aquasense.db import field_store, store  # noqa: E402
from aquasense.rules import cpcb  # noqa: E402
from aquasense.rules.engine import evaluate, load_rules  # noqa: E402

RULES = {r["id"]: r for r in load_rules()}
IST = field.DEFAULT_TZ


def level(rule_id, **facts):
    return evaluate(RULES[rule_id], facts)["level"]


class CpcbTests(unittest.TestCase):
    CLEAN = {"do_mg_l": 7.0, "bod_mg_l": 1.5, "total_coliform_mpn": 40, "ph": 7.4}

    def test_clean_water_meets_class_a(self):
        c = cpcb.classify(self.CLEAN)
        self.assertEqual(c["best_class"], "A")
        self.assertTrue(c["label"].startswith("Class A"))

    def test_one_failure_fails_the_class(self):
        c = cpcb.classify({**self.CLEAN, "bod_mg_l": 2.5})  # class A allows BOD <= 2
        a = next(x for x in c["classes"] if x["class"] == "A")
        self.assertEqual(a["status"], "fails")
        self.assertNotEqual(c["best_class"], "A")

    def test_missing_parameter_is_incomplete_not_a_pass(self):
        c = cpcb.classify({"ph": 7.4})
        self.assertIsNone(c["best_class"])
        self.assertTrue(all(x["status"] in ("incomplete", "fails") for x in c["classes"]))
        self.assertIn("Not enough measurements", c["label"])

    def test_bathing_criteria_and_desirable_level(self):
        ok = {"fecal_coliform_mpn": 300, "bod_mg_l": 2, "do_mg_l": 6, "ph": 7.5}
        b = cpcb.classify(ok)["bathing"]
        self.assertEqual(b["status"], "meets")
        self.assertEqual(b["desirable"], "meets")
        self.assertEqual(cpcb.classify({**ok, "fecal_coliform_mpn": 1500})["bathing"]["desirable"], "fails")
        self.assertEqual(cpcb.classify({**ok, "fecal_coliform_mpn": 3000})["bathing"]["status"], "fails")


class DeriveTests(unittest.TestCase):
    def test_free_ammonia_matches_emerson(self):
        # Emerson et al. 1975 table: 25 °C, pH 8.0 -> about 5.4 % un-ionised
        d = field.derive({"ammonia_n_mg_l": 1.0, "ph": 8.0, "water_temp_c": 25})
        self.assertAlmostEqual(d["free_ammonia_n_mg_l"], 0.054, delta=0.002)

    def test_rises_with_ph_and_temperature(self):
        f = lambda ph, t: field.derive({"ammonia_n_mg_l": 2, "ph": ph, "water_temp_c": t})["free_ammonia_n_mg_l"]  # noqa: E731
        self.assertGreater(f(9, 25), f(8, 25))
        self.assertGreater(f(8, 30), f(8, 20))

    def test_needs_all_three_inputs(self):
        self.assertEqual(field.derive({"ammonia_n_mg_l": 1, "ph": 8}), {})


class DryDaysTests(unittest.TestCase):
    DATES = [f"d{i}" for i in range(30)]

    def test_counts_dry_days_before_the_48h_window(self):
        precip = [5.0] + [0.0] * 20 + [30.0, 10.0]  # rain on day 0, dry days 1-20, storm on days 21-22
        self.assertEqual(service.dry_days_before(self.DATES, precip, 22), 20)

    def test_wet_day_ends_the_run(self):
        precip = [0.0] * 10 + [2.0, 0.0, 0.0, 0.0, 15.0, 0.0]
        self.assertEqual(service.dry_days_before(self.DATES, precip, 15), 3)

    def test_short_record_is_unknown_long_record_is_enough(self):
        self.assertIsNone(service.dry_days_before(self.DATES, [0.0] * 8, 7))
        self.assertEqual(service.dry_days_before(self.DATES, [0.0] * 20, 19), 18)

    def test_missing_day_is_unknown_unless_already_long(self):
        self.assertIsNone(service.dry_days_before(self.DATES, [None, 0.0, 0.0, 0.0, 9.0], 4))


class IndiaRuleTests(unittest.TestCase):
    def test_first_flush(self):
        self.assertEqual(level("first_flush", rain_48h_mm=30, dry_days_before=20), "high")
        self.assertEqual(level("first_flush", rain_48h_mm=30, dry_days_before=8), "elevated")
        self.assertEqual(level("first_flush", rain_48h_mm=30, dry_days_before=2), "low")
        self.assertEqual(level("first_flush", rain_48h_mm=0, dry_days_before=40), "low")

    def test_sewage_uses_cpcb_bathing_limits(self):
        self.assertEqual(level("sewage", fecal_coliform_mpn=3000), "high")
        self.assertEqual(level("sewage", fecal_coliform_mpn=800), "elevated")
        self.assertEqual(level("sewage", fecal_coliform_mpn=200, bod_mg_l=2), "low")
        self.assertEqual(level("sewage", bod_mg_l=5), "elevated")
        self.assertEqual(level("sewage", h2s_positive=1), "elevated")
        self.assertEqual(level("sewage", ph=9.1), "elevated")
        self.assertEqual(level("sewage"), "unknown")

    def test_field_turbidity_and_free_ammonia(self):
        self.assertEqual(level("runoff", turbidity_ntu=150), "high")
        self.assertEqual(level("low_oxygen", do_mg_l=7, free_ammonia_n_mg_l=1.5), "elevated")


class ValidationTests(unittest.TestCase):
    def test_clean_values(self):
        self.assertEqual(field.clean_values({"ph": "7.2", "secchi_cm": "", "do_mg_l": None}), {"ph": 7.2})
        for bad in ({"ph": 19}, {"ph": "abc"}, {"nonsense": 1}, {"ph": "nan"}):
            with self.assertRaises(field.FieldError):
                field.clean_values(bad)

    def test_parse_time_defaults_to_ist_and_normalises(self):
        t = field.parse_time("2026-08-12 10:30")
        self.assertEqual(t.utcoffset(), timedelta(hours=5, minutes=30))
        u = field.parse_time("2026-08-12T05:00:00Z")
        self.assertEqual(u.isoformat(), "2026-08-12T10:30:00+05:30")
        self.assertEqual(field.parse_time("2026-08-12").hour, 12)

    def test_parse_time_rejects(self):
        future = (datetime.now(timezone.utc) + timedelta(days=2)).strftime("%Y-%m-%d %H:%M")
        for bad in ("", "yesterday", "1985-01-01", future):
            with self.assertRaises(field.FieldError):
                field.parse_time(bad)

    def test_india_season(self):
        from datetime import date
        self.assertEqual([field.india_season(date(2026, m, 1)) for m in (1, 4, 7, 11)],
                         ["winter", "pre-monsoon", "monsoon", "post-monsoon"])


class CsvTests(unittest.TestCase):
    def test_template_example_row_is_skipped(self):
        with self.assertRaisesRegex(field.FieldError, "no data rows"):
            field.parse_csv(field.template_csv())

    def test_filled_template_parses(self):
        header = field.template_csv().splitlines()[0]
        cols = header.split(",")
        row = dict.fromkeys(cols, "")
        row.update({"site_name": "Pashan Lake", "sampled_at": "2026-11-01 09:15", "ph": "7.9", "secchi_cm": "40"})
        rows = field.parse_csv(header + "\n" + ",".join(row[c] for c in cols) + "\n")
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["values"], {"ph": 7.9, "secchi_cm": 40.0})
        self.assertEqual(rows[0]["sample"]["method"], "field_kit")
        self.assertEqual(rows[0]["line"], 2)

    def test_errors_name_the_line(self):
        with self.assertRaisesRegex(field.FieldError, "unknown columns: colour"):
            field.parse_csv("site_name,sampled_at,colour\nX,2026-11-01,blue\n")
        with self.assertRaisesRegex(field.FieldError, "line 3: pH"):
            field.parse_csv("site_name,sampled_at,ph\nX,2026-11-01,7\nX,2026-11-02,abc\n")
        with self.assertRaisesRegex(field.FieldError, "line 2: no measurements"):
            field.parse_csv("site_name,sampled_at,ph\nX,2026-11-01,\n")
        with self.assertRaisesRegex(field.FieldError, "site_id or site_name"):
            field.parse_csv("sampled_at,ph\n2026-11-01,7\n")


def sample(id_, when, method="field_kit", **values):
    return {"id": id_, "sampled_at": when.isoformat(), "method": method, "values": values, "derived": {}}


class MergeTests(unittest.TestCase):
    NOW = datetime(2026, 12, 11, 12, 0, tzinfo=IST)

    def test_newest_wins_and_old_samples_drop_out(self):
        s = [sample(1, self.NOW - timedelta(days=10), ph=6.0),
             sample(2, self.NOW - timedelta(days=3), ph=7.0, secchi_cm=30),
             sample(3, self.NOW - timedelta(days=1), ph=7.5)]
        facts, origin = field.merge_recent(s, self.NOW)
        self.assertEqual(facts, {"ph": 7.5, "secchi_cm": 30})
        self.assertEqual(origin, {"ph": 3, "secchi_cm": 2})

    def test_lab_beats_field_kit_on_the_same_day(self):
        morning = self.NOW.replace(hour=8)
        s = [sample(1, morning, "lab", ph=7.1), sample(2, morning + timedelta(hours=2), "field_kit", ph=8.0)]
        self.assertEqual(field.merge_recent(s, self.NOW)[0]["ph"], 7.1)

    def test_future_samples_are_ignored(self):
        self.assertEqual(field.merge_recent([sample(1, self.NOW + timedelta(hours=2), ph=7)], self.NOW)[0], {})


class StoreAndServiceTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = Path(self.tmp.name) / "t.sqlite"
        store.init(self.db)
        self.patches = [mock.patch.object(config, "DB_PATH", self.db),
                        mock.patch.object(service.glofas, "snap",
                                          return_value={"lat": 18.525, "lon": 73.875, "mean_m3s": 50, "moved_km": 1.2})]
        for p in self.patches:
            p.start()

    def tearDown(self):
        for p in self.patches:
            p.stop()
        self.tmp.cleanup()

    def test_create_site_snaps_rivers_and_keeps_ids_unique(self):
        river = service.create_field_site({"name": "Mula-Mutha at Sangam", "lat": 18.53, "lon": 73.87, "water_body": "river"})
        self.assertEqual(river["id"], "FIELD-mula-mutha-at-sangam")
        self.assertEqual((river["model_lat"], river["model_lon"]), (18.525, 73.875))
        lake = service.create_field_site({"name": "Pashan Lake", "lat": 18.53, "lon": 73.78, "water_body": "lake"})
        self.assertIsNone(lake["model_lat"])  # lakes aren't put on the river model
        with self.assertRaisesRegex(field.FieldError, "already exists"):
            service.create_field_site({"name": "Pashan Lake", "lat": 18.5, "lon": 73.7})
        self.assertEqual(field_store.unique_id("FIELD-pashan-lake"), "FIELD-pashan-lake-2")
        for bad in ({"name": "x", "lat": 1, "lon": 1}, {"name": "Okay", "lat": 99, "lon": 1},
                    {"name": "Okay", "lat": 1, "lon": 1, "water_body": "puddle"}):
            with self.assertRaises(field.FieldError):
                service.create_field_site(bad)

    def test_csv_import_store_round_trip_and_export(self):
        csv_text = ("site_name,lat,lon,water_body,sampled_at,method,ph,ammonia_n_mg_l,water_temp_c,fecal_coliform_mpn\n"
                    "Katraj Lake,18.45,73.86,lake,2026-12-01 09:00,field_kit,8.5,2,28,\n"
                    "Katraj Lake,,,,2026-12-02 09:00,lab,7.8,,,4000\n")
        res = service.import_field_csv(csv_text)
        self.assertEqual(res["imported"], 2)
        self.assertEqual(res["sites_created"], ["FIELD-katraj-lake"])
        with self.assertRaisesRegex(field.FieldError, "no field site called 'Nowhere'"):
            service.import_field_csv("site_name,sampled_at,ph\nNowhere,2026-12-01,7\n")

        sites = field_store.list_sites()
        self.assertEqual([(s["id"], s["n_samples"]) for s in sites], [("FIELD-katraj-lake", 2)])
        got = field_store.samples("FIELD-katraj-lake")
        self.assertEqual([s["method"] for s in got], ["field_kit", "lab"])
        self.assertIn("free_ammonia_n_mg_l", got[0]["derived"])
        self.assertIsNone(got[0]["context"])
        self.assertEqual(len(field_store.samples(missing_context=True)), 2)

        field_store.set_context(got[1]["id"], {"season": "post-monsoon", "weather": {"rain_48h_mm": 0.0,
                                                                                    "dry_days_before": 30}})
        self.assertEqual(len(field_store.samples(missing_context=True)), 1)

        header, rows = field.export_rows(field_store.samples(), {s["id"]: s for s in sites})
        self.assertEqual(len(rows), 2)
        self.assertTrue(all(len(r) == len(header) for r in rows))
        lab = dict(zip(header, rows[1]))
        self.assertEqual(lab["rule_sewage"], "high")       # measured faecal coliform 4000 > 2500
        self.assertEqual(lab["wx_sewage"], "unknown")      # weather alone can't say
        self.assertEqual(lab["season"], "post-monsoon")
        self.assertEqual(lab["dry_days_before"], 30)
        self.assertEqual(lab["cpcb_bathing"], "fails")
        self.assertIn("sample_id,site_id", field.to_csv(header, rows))

        deleted = field_store.delete_sample(got[0]["id"])
        self.assertEqual(deleted["id"], got[0]["id"])
        self.assertEqual(len(field_store.samples()), 1)


if __name__ == "__main__":
    unittest.main()


class SummaryTests(unittest.TestCase):
    """service.summarize: what the home list and map dots show for each river."""

    def snap(self, now, outlook, series, pct=95, days=None):
        return {"fetched_at": "2026-12-11T06:00:00+00:00", "kind": "model", "facts": {"rain_48h_mm": 3},
                "now": now, "outlook": outlook,
                "weather": {"days": days or [{"date": "2026-12-11", "precip_mm": 1}, {"date": "2026-12-12", "precip_mm": 30}]},
                "model": {"today": {"date": "2026-12-11", "m3s": series[-1]["m3s"]}, "pct_season": pct,
                          "season_quantiles": {"p10": 10, "p50": 20, "p90": 30}, "series": series}}

    def test_levels_flow_words_trend_and_rain(self):
        series = [{"date": f"2026-12-{d:02d}", "m3s": v} for d, v in [(8, 100), (9, 110), (10, 130), (11, 150)]]
        now = [{"id": "flood", "level": "elevated", "title": "Flood / high flow"}, {"id": "runoff", "level": "low", "title": "Runoff"}]
        outlook = [{"date": "2026-12-12", "results": [{"id": "runoff", "level": "high", "title": "Runoff"}]}]
        s = service.summarize(self.snap(now, outlook, series))
        self.assertEqual((s["level"], s["week_level"]), ("elevated", "high"))
        self.assertEqual(s["now_issues"][0]["rule"], "flood")
        self.assertEqual(s["ahead"][0]["rule"], "runoff")
        self.assertEqual(s["flow"]["words"], "Much higher than usual")
        self.assertEqual(s["flow"]["trend"], "rising")   # 100 -> 150 over 3 days
        self.assertEqual(s["flow"]["spark_today"], 3)
        self.assertEqual(s["rain_next_7d_mm"], 30)        # tomorrow only, not today

    def test_swimmer_only_rules_do_not_set_the_level(self):
        skip = next(r["id"] for r in RULES.values() if r.get("in_overall") is False)
        s = service.summarize(self.snap([{"id": skip, "level": "high", "title": "x"}], [], [{"date": "2026-12-11", "m3s": 5}], pct=50))
        self.assertEqual(s["level"], "unknown")
        self.assertEqual(s["now_issues"], [])
        self.assertIsNone(s["flow"]["trend"])
        self.assertEqual(service.flow_words(50), "Usual for the season")
