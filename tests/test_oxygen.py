"""Dissolved-oxygen ML module. Model tests skip when scikit-learn/pandas or the model file are missing."""
import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

from aquasense import oxygen

ROOT = Path(__file__).resolve().parent.parent
NOW = datetime(2026, 12, 11, 12, tzinfo=timezone.utc)


def sample(days_ago, **values):
    return {"sampled_at": (NOW - timedelta(days=days_ago)).isoformat(), "values": values}


class MatchingTests(unittest.TestCase):
    RIVERS = ["Ganga", "Kaveri", "Tapi", "Yamuna"]
    STATES = ["DELHI", "ODISHA", "UTTAR PRADESH"]

    def test_river_names_and_aliases(self):
        self.assertEqual(oxygen.match_river("Cauvery at Srirangapatna", self.RIVERS), "Kaveri")
        self.assertEqual(oxygen.match_river("river yamuna, okhla", self.RIVERS), "Yamuna")
        self.assertEqual(oxygen.match_river("Tapti bridge", self.RIVERS), "Tapi")
        self.assertIsNone(oxygen.match_river("Pashan Lake", self.RIVERS))
        self.assertIsNone(oxygen.match_river("Ramganga", self.RIVERS))  # a different river

    def test_states(self):
        self.assertEqual(oxygen.match_state("Uttar Pradesh", self.STATES), "UTTAR PRADESH")
        self.assertEqual(oxygen.match_state("Orissa", self.STATES), "ODISHA")
        self.assertEqual(oxygen.match_state("National Capital Territory of Delhi", self.STATES), "DELHI")
        self.assertIsNone(oxygen.match_state("Bavaria", self.STATES))
        self.assertIsNone(oxygen.match_state(None, self.STATES))


class InputTests(unittest.TestCase):
    def test_number_range_and_dict(self):
        self.assertEqual(oxygen.clean_inputs({"ph": 7.5, "bod_mg_l": [1, 3], "temp_c": {"min": 20, "max": 30}}),
                         {"ph": (7.5, 7.5), "bod_mg_l": (1.0, 3.0), "temp_c": (20.0, 30.0)})

    def test_rejects_bad_values(self):
        for bad in ({"ph": 19}, {"bod_mg_l": [5, 2]}, {"ph": "acid"}, {"do_mg_l": 5}):
            with self.assertRaises(oxygen.OxygenInputError):
                oxygen.clean_inputs(bad)


class UnavailableTests(unittest.TestCase):
    def tearDown(self):
        oxygen.reset()

    def test_missing_file_is_reported_not_raised(self):
        with mock.patch.object(oxygen, "MODEL_PATH", ROOT / "colab_oxygen_model" / "no_such_model.joblib"):
            oxygen.reset()
            info = oxygen.info()
            self.assertFalse(info["available"])
            self.assertTrue(info["reason"])
            self.assertEqual(oxygen.from_field_samples([], NOW)["status"], "unavailable")
            with self.assertRaises(oxygen.OxygenUnavailable):
                oxygen.estimate({"bod_mg_l": 2, "temp_c": 25, "ph": 7.5})


@unittest.skipUnless(oxygen.info()["available"], "ML packages or model file not available")
class ModelTests(unittest.TestCase):
    def test_needs_bod_temperature_and_ph(self):
        with self.assertRaises(oxygen.OxygenInputError):
            oxygen.estimate({"bod_mg_l": 3})

    def test_polluted_is_lower_than_clean(self):
        clean = oxygen.estimate({"bod_mg_l": [1, 1.5], "temp_c": [12, 22], "ph": [7.4, 8.0], "fecal_coliform_mpn": 50},
                                river="Ganga", state="Uttarakhand", year=2023)
        dirty = oxygen.estimate({"bod_mg_l": [8, 30], "temp_c": [15, 32], "ph": [7.2, 8.1],
                                 "fecal_coliform_mpn": 500000}, river="Yamuna", state="Delhi", year=2023)
        self.assertGreater(clean["do_min_mg_l"], dirty["do_min_mg_l"])
        self.assertTrue(dirty["low_do_likely"])
        self.assertEqual(dirty["basis"], "range")
        self.assertEqual((dirty["river"], dirty["state"]), ("Yamuna", "DELHI"))

    def test_unknown_river_still_estimates(self):
        out = oxygen.estimate({"bod_mg_l": 2, "temp_c": 25, "ph": 7.5}, river="Mula", state="Bavaria")
        self.assertEqual(out["basis"], "single")
        self.assertFalse(out["river_known"] or out["state_known"])
        self.assertGreaterEqual(out["do_min_mg_l"], 0)

    def test_inputs_match_training_features(self):
        """oxygen._row must build the same columns as train_do_model.features (same predictions)."""
        import pandas as pd
        sys.path.insert(0, str(ROOT / "colab_oxygen_model"))
        try:
            from train_do_model import features
        finally:
            sys.path.pop(0)
        df = pd.read_csv(ROOT / "colab_oxygen_model" / "cpcb_river_quality.csv")
        df = df[df.single_sample == 0].head(60).reset_index(drop=True)
        model = oxygen._load()["model"]
        rows = []
        for _, r in df.iterrows():
            vals = {p: (r[f"{p}_min"], r[f"{p}_max"]) for p in ("temp_c", "ph", "cond_us_cm", "bod_mg_l", "nitrate_n_mg_l")
                    if not (pd.isna(r[f"{p}_min"]) and pd.isna(r[f"{p}_max"]))}
            vals.update({p: (r[f"{p}_max"], r[f"{p}_max"]) for p in ("fecal_coliform_mpn", "total_coliform_mpn")
                         if not pd.isna(r[f"{p}_max"])})
            rows.append(oxygen._row(vals, r["river"], r["state"], int(r["year"])))
        a = model["regressor"].predict(features(df)[model["features"]])
        b = model["regressor"].predict(pd.DataFrame(rows)[model["features"]])
        self.assertLess(float(abs(a - b).max()), 1e-9)

    def test_field_samples(self):
        samples = [
            sample(400, bod_mg_l=50, water_temp_c=30, ph=7),  # older than a year: ignored
            sample(60, bod_mg_l=6, water_temp_c=24, ph=7.6, nitrate_no3_mg_l=4.427, do_mg_l=4.2),
            sample(10, bod_mg_l=12, water_temp_c=31, ph=7.9, fecal_coliform_mpn=90000),
        ]
        out = oxygen.from_field_samples(samples, NOW, river_text="Yamuna at Agra", state="Uttar Pradesh")
        self.assertEqual(out["status"], "ok")
        self.assertEqual(out["n_samples"], 2)
        self.assertEqual(out["inputs"]["bod_mg_l"], {"min": 6.0, "max": 12.0})
        self.assertAlmostEqual(out["inputs"]["nitrate_n_mg_l"]["max"], 1.0, places=2)  # NO3 -> N
        self.assertEqual(out["measured_do_min"], 4.2)
        self.assertEqual(out["basis"], "range")
        self.assertIsNotNone(out["accuracy"]["mae_mg_l"])

    def test_field_samples_missing_inputs(self):
        out = oxygen.from_field_samples([sample(3, ph=7.1, turbidity_ntu=40)], NOW)
        self.assertEqual(out["status"], "needs")
        self.assertIn("BOD", out["missing"])


if __name__ == "__main__":
    unittest.main()
