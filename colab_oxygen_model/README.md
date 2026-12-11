# Dissolved-oxygen model: CPCB river data → Google Colab

This folder holds a dissolved-oxygen (DO) model for the rivers AquaSense covers, ready to upload to Colab.

| File | What it is | Upload to Colab? |
|---|---|---|
| `cpcb_river_quality.csv` | **The database**: 1,972 station-years of CPCB lab results on our rivers | ✅ yes |
| `train_do_model.py` | Trains and tests the model (about 10 s on a CPU) | ✅ yes |
| `cpcb_river_quality.sqlite` | The same table as SQLite (`river_quality`), for SQL browsing. Git ignores `*.sqlite` | optional |
| `build_dataset.py` | How the CSV was made from the CPCB PDFs (audit or rebuild) | no |

## Run it in Colab

1. Open https://colab.research.google.com and create a new notebook.
2. Click the folder icon on the left and upload `train_do_model.py` and `cpcb_river_quality.csv`.
3. Run this in a cell:
   ```
   !python train_do_model.py
   ```
   You don't need a GPU or any `pip install`: pandas, numpy and scikit-learn are already in Colab.
4. Download the outputs from the same panel:
   - `do_model.joblib`: the trained model
   - `metrics.json`: the scores
   - `predictions_cv.csv`: every row's real versus predicted DO, scored on stations the model never saw

## What the model does

- **Predicts:** `do_mg_l_min`, the lowest dissolved oxygen a station recorded in a year. That yearly low is what harms fish.
- **From:**
  - the yearly minimum and maximum of temperature, pH, conductivity, BOD and nitrate;
  - the yearly maximum of fecal and total coliform;
  - river, state and year.
- **Not used:** DO max, because it is oxygen itself.
- **Also flags** "likely below 4 mg/L". That is the CPCB minimum for class C water and for class D (fish and wildlife), the same limits as `aquasense/rules/cpcb_criteria.json`.
- **Use in AquaSense:** estimating the oxygen floor where BOD, pH and temperature were measured but DO wasn't, such as older reports or field kits without a DO meter. It does **not** predict oxygen from weather alone.

## How well it works (local test run, scikit-learn 1.10)

These are honest splits. "Unseen stations" means a station's own other years never help predict it.

| Test | Method | Typical error (MAE) | R² | Catches low-DO years | Low-DO alarms that are right |
|---|---|---|---|---|---|
| Unseen stations (5-fold) | always guess the median | 1.12 mg/L | 0.00 | 0% | n/a |
| | BOD-only straight line | 0.89 mg/L | 0.38 | 38% | 57% |
| | **this model** | **0.57 mg/L** | **0.64** | 36% (from the predicted value) | 70% |
| | **low-DO classifier** | | | **60%** | 55% |
| Unseen years (train 2016–21, test 2022–23) | BOD-only line | 0.87 mg/L | 0.23 | 21% | 22% |
| | **this model** | **0.63 mg/L** | **0.50** | 21% | 36% |

In plain words:
- On average the model is about 0.6 mg/L off, and it clearly beats both simple baselines.
- **It misses many low-oxygen years:** the classifier catches about 6 in 10, and fewer for future years.
- Treat its "likely below 4" flag as a hint to test, never as a clear.

The biggest drivers are **state**, **BOD** and **fecal coliform**, which matches the science: sewage uses up oxygen. State being the top driver partly reflects where the heavily polluted stretches are, and partly differences between state labs. Error is lowest on the Ganga, Narmada and Mahanadi (about 0.45 mg/L) and highest on the Teesta (1.3 mg/L, only 20 rows) and the Yamuna (0.95 mg/L).

## The data

**Our own database (`data/aquasense.sqlite`) has no Indian oxygen readings.** For Indian rivers it holds only modelled flow (GloFAS) and rain, plus 17 USGS DO readings from the US. Everything here therefore comes from CPCB.

**Source.** Central Pollution Control Board, National Water Quality Monitoring Programme (NWMP), yearly "Water Quality of Rivers" tables:
- Each row is one station for one year, with the yearly min and max of each measure.
- CPCB moved to a new website (`cpcb.gov.in`), and the old PDF links now redirect to its homepage.
- So these are the **Internet Archive's exact copies of the official CPCB files**:

| Year | File | Archived copy |
|---|---|---|
| 2016 | Water_Quality_data_of_River_2016.pdf | https://web.archive.org/web/20211227084250/https://cpcb.nic.in/wqm/2016/Water_Quality_data_of_River_2016.pdf |
| 2017 | Water_Quality_Rivers_2017.pdf | https://web.archive.org/web/20211227075917/https://cpcb.nic.in/wqm/2017/Water_Quality_Rivers_2017.pdf |
| 2018 | WQuality_River-Data-2018.pdf | https://web.archive.org/web/20211227080056/https://cpcb.nic.in/wqm/2018/WQuality_River-Data-2018.pdf |
| 2019 | WQuality_River-Data-2019.pdf | https://web.archive.org/web/20211227075904/https://cpcb.nic.in/wqm/2019/WQuality_River-Data-2019.pdf |
| 2020 | WQuality_River-Data-2020.pdf | https://web.archive.org/web/20251208190148/https://cpcb.nic.in/wqm/2020/WQuality_River-Data-2020.pdf |
| 2021 | WQuality_River-Data-2021.pdf | https://web.archive.org/web/20230617051501/https://cpcb.nic.in/wqm/2021/WQuality_River-Data-2021.pdf |
| 2022 | Water_Quality_data_of_Med_Min_River_2022.pdf (medium & minor rivers) | https://web.archive.org/web/20241220142610/https://cpcb.nic.in/wqm/2022/Water_Quality_data_of_Med_Min_River_2022.pdf |
| 2023 | WQuality_River-Data-2023.pdf | https://web.archive.org/web/20250426003757/https://cpcb.nic.in/wqm/2023/WQuality_River-Data-2023.pdf |

To rebuild, download those PDFs into one folder, keep the file names listed in `SOURCES` in `build_dataset.py`, `pip install pypdf`, then run `python build_dataset.py THAT_FOLDER`.

**Rows per river:**

| River | Rows | Note |
|---|---|---|
| Ganga (incl. Hooghly) | 521 | |
| Kaveri | 270 | |
| Narmada | 234 | |
| Godavari | 233 | |
| Yamuna | 182 | |
| Krishna | 176 | |
| Mahanadi | 125 | |
| Tapi | 99 | |
| Chambal | 59 | |
| Brahmaputra | 44 | |
| Teesta | 20 | small |
| Periyar | 9 | 2022 only (medium & minor rivers file) |
| **Indus** | **0** | **No CPCB station for the Indus in any of these files.** No public source with DO for the Indus at Leh was found |

The `aquasense_site` column links rows to our preset river pages when the CPCB location names the same town, for example 53 rows for "Ganga at Patna" and 23 for "Yamuna at Delhi".

**Gaps and cleaning:**
- **2022 major rivers:** CPCB's 2022 national file in the archive is groundwater only, so 2022 has just the medium and minor rivers table.
- **2024:** not published in a form we could reach.
- **Rows dropped by the builder:**
  - blank cells, because the columns can't be placed safely: 905 rows across all rivers;
  - impossible values such as pH outside 4–11 or min above max: 36 rows;
  - the same station printed twice in one year: 15 rows.
- **Checked by hand:** random rows compared with the PDF text matched value for value.
- **`single_sample = 1`** (27 rows) marks station-years with one sample: every min equals its max. They stay in the database but the trainer skips them, because one reading isn't a yearly low. Example: Yamuna at Palla 2023, DO 11.2.
- **Blank markers:** BDL (below detection), NA and "-" are stored as empty.

## Limits to keep in mind

- **Yearly min/max only.** CPCB publishes no monthly values here, so this model can't give a daily or seasonal forecast. For daily oxygen we'd need the CPCB real-time stations, which have no public API, or GHWQ-8 (West Bengal, monthly), which needs an IEEE DataPort login.
- **Same-lab inputs.** The inputs come from the same lab visit as the DO reading, so the model fills a missing DO value. It does not replace measuring it.
- **The flag misses low-oxygen years.** The low-DO flag misses roughly 4 in 10 of them; never show "oxygen OK" from this model alone.
- **Version-matched model file.** `do_model.joblib` loads only with the same scikit-learn version that saved it. Retrain where you'll use it.
