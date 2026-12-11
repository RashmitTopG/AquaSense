# AquaSense → India: research gaps, own-data plan and paper options

Draft, 2026-12-11. This doc is based on the six papers in `NEW PAPERS.zip`, plus checks of which Indian data sources are actually reachable today.

---

## 1. What the six papers do, and where each stops

| # | Paper | Data | Method | What's missing (stated or evident) |
|---|---|---|---|---|
| P1 | Amireddy & Dileep, *Comparative study on WQ prediction using ML/DL*, ICDCECE 2024 | None (survey) | Lists RF, PCA, ANN, LSTM… | Says itself that prediction "requires huge amount of datasets", that labelled data is rare and costly, and that PCA handles only linear/stationary data. No data and no Indian evaluation. |
| P2 | Kaur et al., *Coastal WQ using ensemble ML classifiers based on WQI* | **One year (2019) Kaggle dataset**, Indian waters, 7 parameters | WQI → 4 classes, then RF/XGBoost/… classify those classes | **Circular:** the class comes from a WQI computed from the *same* parameters used as inputs, so "100% accuracy" is expected rather than a finding. **Admits it "overlooked the temporal fluctuation".** No location, season or weather information. |
| P3 | Johar et al., *WQI prediction using IoT sensor suite and ML*, BITS Hyderabad | **Own data: 4 sites (tap, campus pond, 2 lakes), 2 months, 480 samples** | Canadian WQI (CWQI) + LSTM/NN | Small, short and not public. Uses CWQI and WHO limits instead of Indian CPCB use-classes. No rainfall or season, and no lab validation of the sensors. Future work: "larger data sets". |
| P4 | Rasheed Abdul Haq & Harigovindan, *WQP for smart aquaculture, hybrid DL*, IEEE Access 2022 | ADAK aquaculture ponds (Kollam, Kerala) + a Hainan dataset | CNN-LSTM / CNN-GRU | Predicts water quality only from past water quality. **No weather or monsoon drivers.** Closed data. Ponds only. |
| P5 | Ahmad et al., *Fusion of visible/NIR + SAR for water area, South Asia*, IEEE TGRS 2020 | Landsat-8, Sentinel-2, Sentinel-1; Bangladesh haors; PlanetScope as reference | **Rule-based** fusion (no ML needed), GEE | Measures water **extent**, not **quality**. Three sites in Bangladesh, none in India. Shows that monsoon clouds blind optical sensors. |
| P6 | Xu et al., *Coastal bathymetry from ICESat-2 + Sentinel-2*, IEEE JSTARS 2023 | Dongsha Atoll (clear water) | Composite + empirical models / RF | Says itself that it needs **extending to turbid coastal water**, which describes most of India's coast. |

### Gaps that run across the whole set

1. **Data.** Every paper either has no data, uses a recycled Kaggle file, or collects a small closed dataset (4 sites × 2 months). **None releases an open, reusable Indian dataset.**
2. **Drivers.** None uses rainfall, river flow or season as an input, although India's water quality is dominated by the **monsoon** (dilution, then first-flush runoff, then low flow before the monsoon).
3. **Circularity.** P2 and P3 predict a WQI that is itself a formula of the inputs. They don't test anything you couldn't compute directly.
4. **Time.** Snapshots or short windows only. No seasonal or monsoon-cycle analysis (P2 admits this).
5. **Remote sensing stops at extent or depth.** P5 and P6 never link satellite data to water *quality* in India, and both name monsoon cloud cover and turbidity as open problems.
6. **No usable output.** Nothing is delivered to the public or to authorities. It's all accuracy tables.
7. **Standards.** They use CWQI, WHO limits or generic WQI weights instead of **CPCB Designated Best Use classes (A–E)** and the bathing criteria Indian regulators actually use.

---

## 2. What the Indian data landscape really looks like (checked 2026-12-11)

| Source | What's there | Machine-readable? |
|---|---|---|
| **CPCB NWMP** (National Water Quality Monitoring Programme) | Thousands of river/lake/groundwater stations, yearly | **Mostly PDFs.** The old `cpcb.nic.in/wqm/…pdf` links now redirect to the homepage of the new `cpcb.gov.in` site. A researcher using CPCB data for Indian lakes notes that **CPCB publishes only annual max/min for many parameters**, so you can't validate within a year. |
| **CPCB real-time Ganga stations** | 36 stations commissioned 2017, 17 parameters, more planned | No public API found. A 2025 CAG audit says the Ganga Tarang portal is not publicly accessible. |
| **CWC** (Central Water Commission) | 782 water-quality stations; yearly "hot-spot" reports, bulletins | PDFs. Some resources on data.gov.in say "API for this resource does not exist". |
| **data.gov.in** | Some NWMP/CWC extracts | Per-resource. Many have no API (there's a "Request API" button). |
| **India-WRIS** | CWC levels and discharge | Responds, but returned "no data" for everything we tried (see README). |
| **IMD gridded rainfall** | 0.25° daily rainfall since 1901, up to 6,955 gauges | **Yes:** `imdlib` (Python), `imdR`, or Google Earth Engine `IMD/RAINFALL`. |
| **INCOIS ABIS** | Daily chlorophyll, SST and bloom index for the North Indian Ocean; Normal/Watch/Warning hotspots | Web portal with data download. No public JSON API found. |
| **Sentinel-2 / Sentinel-1 / Landsat** | 10–30 m optical + SAR | **Yes:** Planetary Computer / Copernicus STAC (already in DESIGN.md). |
| **GloFAS via Open-Meteo** | Modelled river flow | **Yes, already used in AquaSense global mode.** |

**Conclusion:** India's measured water-quality data exists, but it's **locked in PDFs, annual aggregates and closed portals**. That gap is itself publishable. Your own measurements would also be genuinely new, because almost nothing open exists at weekly resolution.

---

## 3. Creating your own data (no electronics needed)

### Option A: Field "match-up" campaign (recommended main data source)

Collect samples on the **same days a Sentinel-2 satellite passes** (every ~5 days, about 10:30–11:00 IST), so each field reading pairs with a satellite pixel.

**Kit per team** (~₹5–15k; no sensors or IoT to build):
- **Secchi disk** (clarity, in cm) and a **Forel-Ule colour scale** (the same protocol as the Vembanad Lake citizen-science study, George et al. 2021, *Frontiers in Water*).
- **Test strips / colorimetric kits:** pH, nitrate, phosphate, ammonia, hardness. Optionally a DO drop-test kit.
- **Thermometer**, plus a **phone photo** of the water surface with a white/grey card in frame.
- **Optional:** an E. coli / coliform presence–absence kit (H₂S strip test). It's cheap, and coliform is what the CPCB bathing criteria use.
- **Validation subset:** send ~10% of samples to a lab (college chemistry department or a NABL lab) to measure how accurate the strips are. That turns "we used strips" into "strips agree with the lab within X".

**Sites:** 6–12 water bodies near you that you can reach weekly. Mix urban river, lake, reservoir and a cleaner reference site. For example, around Pune: Mula-Mutha (several points along an urban gradient), Pashan Lake, Katraj Lake, Khadakwasla reservoir.

**Schedule:** Pilot in Jan–Feb 2027, then weekly from March → pre-monsoon → monsoon (Jun–Sep) → post-monsoon (Oct–Nov 2027). **One full monsoon cycle is the scientific core.**

**Each record stores** site, GPS, IST time, every reading, photo, observer, kit lot, and the weather at sampling. AquaSense attaches rainfall, modelled flow and satellite data automatically.

### Option B: Digitise official data (desk work, no fieldwork)

Convert CPCB NWMP + CWC yearly PDFs (2012–2024) into one clean, geocoded table. Record station, river, state, lat/lon, year, parameter, min/max/mean and use-class, and publish it openly (Zenodo DOI + CSV/Parquet + code). A 2024 lakes-only CPCB extract exists on Mendeley. **No multi-year, river-level open version was found.**

### Option C: Event-based campaigns (very India-specific, high interest)

Sample before, during and after mass bathing and immersion events:
- **Ganesh Visarjan** (September, Pune/Mumbai): idol immersion pollution.
- **Nashik–Trimbakeshwar Simhastha Kumbh 2027** on the Godavari. Amrit Snan dates are reported as **2 Aug, 31 Aug and 11–12 Sep 2027**. Confirm with the official committee schedule. These fall inside the monsoon, which makes it a rare chance to separate a **crowd signal from rain dilution**.
- **Chhath, Durga Puja** (Oct–Nov) and others.

### Option D: Citizen reports inside AquaSense

A simple form (Marathi, Hindi and English): photo, smell, colour, foam, dead fish, trash. You can also accept reports over WhatsApp. This gives qualitative data at scale, and the photos can later feed colour/turbidity estimation.

---

## 4. Paper options (ranked by value ÷ effort)

### ★ Paper 1 (main): a monsoon-cycle match-up study
**Working title:** *"Can open satellite and weather data track water quality through the Indian monsoon? A citizen-measured match-up dataset for urban rivers and lakes"*

- **Gap filled:** 1, 2, 4, 5 and 7 from §1. Open, weekly, India, monsoon, linked to satellite, using Indian standards.
- **Method (no ML required):**
  1. Compute Sentinel-2 indices per site (NDTI for turbidity, NDCI for chlorophyll, MNDWI for water mask). Use the **SAR fusion of P5** for monsoon weeks when optical imagery is cloudy.
  2. Compare them with field Secchi, colour and strip values using correlation, Bland–Altman plots and per-season agreement.
  3. Test whether **rainfall (IMD/Open-Meteo) and modelled flow anomaly (GloFAS)** explain changes in clarity and nutrients (lagged correlation, simple regression).
  4. Evaluate AquaSense's **transparent rule-based risk index** against the measured CPCB use-class. ML can appear only as a *baseline* if you want, which also answers the circularity critique of P2/P3.
- **Deliverables:** the open dataset (with DOI), the code, and the live AquaSense map.
- **Venues:** *Environmental Monitoring and Assessment*, *Remote Sensing Applications: Society and Environment*, *Water* / *Remote Sensing* (MDPI), *Frontiers in Water*. For a conference version: **IEEE InGARSS** (India) or IGARSS.
- **Timeline:** pilot Jan–Feb 2027; full data through Nov 2027; submission ~Jan–Feb 2028.

### Paper 2 (fast, desk only): an open dataset of Indian river water quality
**Working title:** *"An analysis-ready, geocoded dataset of Indian river water quality from CPCB NWMP and CWC (2012–2024), linked with rainfall and modelled flow"*

- **Gap filled:** 1 (and it underpins everything else). It's a pure data contribution.
- **Work:** PDF table extraction (pdfplumber/camelot), station geocoding, QC, unit harmonisation. Then add IMD rainfall and GloFAS flow at each station-year, plus simple analyses: share of stations in each use-class by year, and monsoon-year vs drought-year contrast.
- **Venues:** *Data in Brief* (realistic), *MDPI Data*. *Scientific Data* or *ESSD* if the coverage and QC are excellent.
- **Timeline:** 2–3 months. **Start now** while you wait for the field season.

### Paper 3 (quick, systems): AquaSense itself
**Working title:** *"AquaSense: a transparent, API-only water-risk platform for data-scarce regions"*

- **Gap filled:** 6, plus the honest handling of missing data. Global mode says "not enough data" instead of a fake score, and modelled values are labelled.
- **Contents:** architecture, India mode, a CPCB use-class rule set, a case study on the 18 Indian rivers (GloFAS flow anomalies during the 2026 monsoon), and a limits section.
- **Venues:** IEEE INDICON, TENCON, or ICDCECE (where P1 was published). Workshop-level, but quick to publish.

### Paper 4 (opportunistic): an event study
**Working title:** *"Mass bathing during the monsoon: water-quality response to the 2027 Nashik Simhastha Kumbh"* (or Ganesh Visarjan in Pune).
Uses the Paper 1 protocol at event sites. It's high-interest and India-unique, but it depends on access and dates.

**Suggested order:** Paper 2 (now, desk) → Paper 3 (in parallel, the app already exists) → Paper 1 (field season 2027) → Paper 4 (if the Kumbh fits).

---

## 5. What to change in AquaSense to make it India-centred

1. **CPCB Designated Best Use rule set** (classes A–E) and the primary bathing-water criteria. *Built: `rules/cpcb.py` assesses each class, and a `sewage` rule uses the bathing limits.* Class B (outdoor bathing) is total coliform ≤ 500 MPN/100 mL, DO ≥ 5 mg/L, BOD ≤ 3 mg/L and pH 6.5–8.5. The separate bathing-water criteria use faecal coliform ≤ 2,500 MPN/100 mL (≤ 500 desirable). Check them against the CPCB/EP Rules text before citing.
2. **Monsoon-aware rules:** "first flush" (first heavy rain after a dry spell → high runoff risk), monsoon dilution, and pre-monsoon low flow. *First flush is built (`first_flush` rule, using dry days from Open-Meteo); dilution is not yet.*
3. **New fetchers:** IMD gridded rainfall (`imdlib`); Sentinel-2 NDTI/NDCI per site (Planetary Computer STAC); Sentinel-1 water extent during cloudy weeks; INCOIS ABIS for coastal sites (manual download or a request for access).
4. **Field-data module:** an upload form or CSV import for your campaign, with each record automatically joined to weather, flow and satellite data on the same date. **This is the piece that makes the papers possible.** *Built (2026-12-11): field sites and samples in the web app and API, CSV template/import/export, automatic rain, flow and Sentinel-2 context, CPCB classes. See [FIELD_PROTOCOL.md](FIELD_PROTOCOL.md).*
5. **Languages and reach:** Marathi/Hindi UI, WhatsApp share cards, and a printable site report for local bodies and NGOs.
6. **Dataset export:** one-click CSV/Parquet + data dictionary, so publishing to Zenodo is trivial.

---

## 6. Decisions for the team

- **ML or not?** The project is rule-based. For a paper you can stay rule-based and use ML *only as a baseline*: "transparent rules perform within X of ML on small Indian data". This is defensible and directly answers P2/P3's circularity. Decide before writing the methods section.
- **Field commitment:** Paper 1 needs ~2 people sampling weekly for ~9 months. If that isn't realistic, do Papers 2 + 3 only.
- **Name:** rename before submitting (the AquaSense collision with Arasu et al. 2024).

## Sources checked
- CPCB real-time Ganga network: https://cpcb.nic.in/ngrba/WQM_overvew.php · CAG audit chapter: https://cag.gov.in/uploads/download_audit_report/2025/9-Chapter-4-Water-Quality-Monitoring-069b02017247de6.47310107.pdf
- data.gov.in resource without API: https://ap.data.gov.in/resource/surface-water-quality-uttarakhand-1971-2021-cwc · CWC hot-spot report: https://cwc.gov.in/sites/default/files/wq-hot-spot-report-2024-final-1.pdf
- CPCB lakes 2024 extract (Mendeley): https://data.mendeley.com/datasets/6rhkyn9phm/1
- CPCB annual-only limitation (EGU26-17803): https://meetingorganizer.copernicus.org/EGU26/EGU26-17803.html
- INCOIS ABIS: https://incois.gov.in/oceanservices/ABIS/index.html
- IMD gridded rainfall: https://developers.google.com/earth-engine/datasets/catalog/IMD_RAINFALL · https://pypi.org/project/imdlib/
- Citizen Secchi + Forel-Ule, Vembanad: https://www.frontiersin.org/journals/water/articles/10.3389/frwa.2021.662142/full
- Strip-test cost/sourcing issues: https://cgspace.cgiar.org/server/api/core/bitstreams/f98d798a-82ea-45a5-9a1c-93b8f2d3b456/content
- Nashik Kumbh 2027 dates: https://www.patrika.com/en/national-news/nashik-kumbh-mela-2027-dates-announced-19640505 · https://deccanchronicle.com/nation/nashik-kumbh-mela-2027-to-begin-with-flag-hoisting-on-october-31-2026-1882836
