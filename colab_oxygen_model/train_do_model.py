"""Train a dissolved-oxygen (DO) model on CPCB river data. Runs in Google Colab in under a minute.

What it predicts
    do_mg_l_min: the lowest dissolved oxygen (mg/L) a CPCB station recorded in a year.
    Low oxygen is what kills fish, so the yearly minimum is the number that matters.

From what
    The other measurements in the same CPCB record: water temperature, pH, conductivity,
    BOD, nitrate, fecal and total coliform (yearly min and max), plus river, state and year.
    DO max is NOT used: it is oxygen itself and would leak the answer.

Why this is useful to AquaSense
    Many field kits and older reports have BOD, pH and temperature but no DO reading.
    This model estimates the oxygen floor from those, and flags "likely below 4 mg/L",
    the CPCB minimum for fish and wildlife (class D) and for class C.

How it is checked (honestly)
    1. Unseen stations: 5-fold cross-validation grouped by station, so a station's
       other years never help predict itself.
    2. Unseen year: train on 2016-2021, test on 2022-2023.
    Both are compared with two simple baselines. If the model doesn't beat them, don't ship it.

Colab
    1. Upload this file and cpcb_river_quality.csv (Files panel on the left, or drag in).
    2. In a cell:  !python train_do_model.py
    Outputs: do_model.joblib, metrics.json, predictions_cv.csv (next to the CSV).
    Only pandas, numpy and scikit-learn are needed; Colab has them.
"""
import json
import sys
import time
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
from sklearn.compose import ColumnTransformer
from sklearn.ensemble import HistGradientBoostingClassifier, HistGradientBoostingRegressor
from sklearn.inspection import permutation_importance
from sklearn.linear_model import LinearRegression
from sklearn.metrics import mean_absolute_error, precision_score, r2_score, recall_score
from sklearn.model_selection import GroupKFold
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import OrdinalEncoder

SEED = 42
LOW_DO = 4.0  # mg/L: CPCB class C and D minimum
TARGET = "do_mg_l_min"
CATEGORICAL = ["river", "state"]


def find_csv():
    here = Path(__file__).resolve().parent if "__file__" in globals() else Path.cwd()
    # only .csv arguments: a notebook cell's argv holds the kernel's own "-f kernel.json"
    given = [Path(a) for a in sys.argv[1:] if a.endswith(".csv")]
    for p in given + [here / "cpcb_river_quality.csv", Path("/content/cpcb_river_quality.csv")]:
        if p.exists():
            return p
    sys.exit("cpcb_river_quality.csv not found: upload it next to this script, or pass its path.")


def features(df):
    """Model inputs. Skewed lab values go on a log scale so trees and the baseline see them evenly."""
    X = pd.DataFrame(index=df.index)
    for p in ["temp_c", "ph", "nitrate_n_mg_l"]:
        X[f"{p}_min"], X[f"{p}_max"] = df[f"{p}_min"], df[f"{p}_max"]
    for p in ["cond_us_cm", "bod_mg_l"]:
        X[f"log_{p}_min"], X[f"log_{p}_max"] = np.log1p(df[f"{p}_min"]), np.log1p(df[f"{p}_max"])
    for p in ["fecal_coliform_mpn", "total_coliform_mpn"]:
        X[f"log10_{p}_max"] = np.log10(df[f"{p}_max"].clip(lower=1))
    X["temp_range"] = df["temp_c_max"] - df["temp_c_min"]
    X["year"] = df["year"]
    for c in CATEGORICAL:
        X[c] = df[c].fillna("unknown").astype(str)
    return X


def regressor():
    cats = OrdinalEncoder(handle_unknown="use_encoded_value", unknown_value=-1, encoded_missing_value=-1)
    pre = ColumnTransformer([("cat", cats, CATEGORICAL)], remainder="passthrough", verbose_feature_names_out=False)
    model = HistGradientBoostingRegressor(
        loss="absolute_error",  # robust to the odd misprinted value in the PDFs
        learning_rate=0.05, max_iter=400, max_leaf_nodes=15, min_samples_leaf=20,
        l2_regularization=1.0, categorical_features=[0, 1], random_state=SEED)
    return make_pipeline(pre, model).set_output(transform="pandas")


def classifier():
    cats = OrdinalEncoder(handle_unknown="use_encoded_value", unknown_value=-1, encoded_missing_value=-1)
    pre = ColumnTransformer([("cat", cats, CATEGORICAL)], remainder="passthrough", verbose_feature_names_out=False)
    model = HistGradientBoostingClassifier(
        learning_rate=0.05, max_iter=300, max_leaf_nodes=15, min_samples_leaf=20,
        l2_regularization=1.0, class_weight="balanced", categorical_features=[0, 1], random_state=SEED)
    return make_pipeline(pre, model).set_output(transform="pandas")


def bod_baseline():
    """One-line science baseline: more organic load (BOD) uses up more oxygen."""
    return LinearRegression()


def scores(y, pred, low_pred=None):
    low_true = y < LOW_DO
    low_pred = pred < LOW_DO if low_pred is None else low_pred
    return {"mae_mg_l": round(float(mean_absolute_error(y, pred)), 3),
            "r2": round(float(r2_score(y, pred)), 3),
            "low_do_recall": round(float(recall_score(low_true, low_pred, zero_division=0)), 3),
            "low_do_precision": round(float(precision_score(low_true, low_pred, zero_division=0)), 3)}


def main():
    t0 = time.time()
    path = find_csv()
    df = pd.read_csv(path)
    # one-sample station-years have min == max, so their "minimum" is a single reading, not a yearly low
    df = df[df[TARGET].notna() & (df["single_sample"] == 0)].reset_index(drop=True)
    X, y, groups = features(df), df[TARGET].to_numpy(), df["station_code"].astype(str).to_numpy()
    bod = X[["log_bod_mg_l_max"]].fillna(X["log_bod_mg_l_max"].median())
    print(f"{len(df)} station-years, {len(set(groups))} stations, {df['river'].nunique()} rivers, "
          f"years {df['year'].min()}-{df['year'].max()}; {np.mean(y < LOW_DO):.0%} below {LOW_DO} mg/L")

    # 1. unseen stations
    cv = {"median": np.zeros(len(y)), "bod_linear": np.zeros(len(y)), "model": np.zeros(len(y))}
    low_clf = np.zeros(len(y), dtype=bool)
    for tr, te in GroupKFold(n_splits=5).split(X, y, groups):
        cv["median"][te] = np.median(y[tr])
        cv["bod_linear"][te] = bod_baseline().fit(bod.iloc[tr], y[tr]).predict(bod.iloc[te])
        cv["model"][te] = regressor().fit(X.iloc[tr], y[tr]).predict(X.iloc[te])
        low_clf[te] = classifier().fit(X.iloc[tr], y[tr] < LOW_DO).predict(X.iloc[te])
    unseen_station = {k: scores(y, v) for k, v in cv.items()}
    unseen_station["low_do_classifier"] = scores(y, cv["model"], low_pred=low_clf)

    # 2. unseen (later) years
    tr, te = (df["year"] <= 2021).to_numpy(), (df["year"] >= 2022).to_numpy()
    unseen_year = {
        "median": scores(y[te], np.full(te.sum(), np.median(y[tr]))),
        "bod_linear": scores(y[te], bod_baseline().fit(bod[tr], y[tr]).predict(bod[te])),
        "model": scores(y[te], regressor().fit(X[tr], y[tr]).predict(X[te])),
    }

    print("\nUnseen stations (grouped 5-fold CV)")
    for k, v in unseen_station.items():
        print(f"  {k:18s} {v}")
    print(f"Unseen years (train <=2021, test 2022-23, n={te.sum()})")
    for k, v in unseen_year.items():
        print(f"  {k:18s} {v}")

    # final models on all data
    final = regressor().fit(X, y)
    final_low = classifier().fit(X, y < LOW_DO)
    imp = permutation_importance(final, X, y, n_repeats=5, random_state=SEED, scoring="neg_mean_absolute_error")
    importance = sorted(zip(X.columns, imp.importances_mean), key=lambda t: -t[1])
    print("\nWhat the model leans on (MAE increase when shuffled, mg/L):")
    for name, v in importance[:8]:
        print(f"  {name:28s} {v:.3f}")

    out = path.parent
    beats = unseen_station["model"]["mae_mg_l"] < min(unseen_station["median"]["mae_mg_l"],
                                                      unseen_station["bod_linear"]["mae_mg_l"])
    joblib.dump({"regressor": final, "low_do_classifier": final_low, "features": list(X.columns),
                 "target": TARGET, "low_do_threshold": LOW_DO, "trained_rows": len(df)}, out / "do_model.joblib")
    metrics = {"rows": len(df), "stations": int(len(set(groups))), "unseen_station": unseen_station,
               "unseen_year": unseen_year, "beats_baselines": bool(beats),
               "importance": {k: round(float(v), 4) for k, v in importance}}
    (out / "metrics.json").write_text(json.dumps(metrics, indent=2))
    pd.DataFrame({"year": df["year"], "station_code": df["station_code"], "river": df["river"],
                  "location": df["location"], "do_min_actual": y, "do_min_predicted": cv["model"].round(2),
                  "low_do_flag": low_clf}).to_csv(out / "predictions_cv.csv", index=False)
    print(f"\nBeats both baselines on unseen stations: {beats}")
    print(f"Saved do_model.joblib, metrics.json, predictions_cv.csv to {out} in {time.time() - t0:.1f}s")


if __name__ == "__main__":
    main()
