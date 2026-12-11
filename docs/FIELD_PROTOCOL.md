# Field sampling protocol

How to collect your own water-quality data with AquaSense, so that it is good enough for a paper. AquaSense joins
each sample to the rain before it, the modelled river flow and the nearest Sentinel-2 satellite pass. Your job is to
make the sample itself trustworthy and comparable.

This protocol supports Paper 1 in [RESEARCH_INDIA.md](RESEARCH_INDIA.md#-paper-1-main-a-monsoon-cycle-match-up-study).

> Field kits and strips give **screening values**. CPCB classes formally need laboratory methods. That's why ~10%
> of samples also go to a lab (see [Lab validation subset](#lab-validation-subset)).

## 1. Sites

- Choose **6–12 sites** you can reach every week. Mix them: an urban river at several points along a pollution
  gradient, a lake, a reservoir, and one cleaner reference site.
- Add each site once in the app (**＋ Add field site**, then **📍 Pick on map**). Use the exact spot where you stand,
  not the middle of the lake. Rivers, canals and estuaries are linked to the nearest modelled river cell (GloFAS,
  ~5 km grid) when one is within 10 km.
- Sample from the **same spot** every time. Write the access point in the site's notes (bank, ghat, bridge pillar),
  and take one reference photo of it.
- For satellite match-ups, prefer spots with **open water at least 60 m across** (3 × 3 Sentinel-2 pixels of 20 m)
  and away from the shore, bridges and shadows.

## 2. When to sample

- **Sample on Sentinel-2 pass days.** Each site page has a **Plan sampling days** card listing the expected next
  passes and recent ones with their cloud cover. Passes over India are around **10:30–11:00 IST**. Sample within
  ±2 hours of the pass if you can.
- **Sample every week anyway.** In the monsoon most passes are cloudy. A cloudy-day sample is still useful for the
  rain and flow analysis, and radar (Sentinel-1) can be added later.
- **Event samples:** add extra samples after the **first heavy rain after a dry spell** (the "first flush" rule
  fires: ≥ 25 mm in 48 h after ≥ 14 dry days). Also sample around festival immersion days and after fish kills.
  Note the event in the sample notes.
- **Season coverage:** pilot in Jan–Feb, then weekly through pre-monsoon (Mar–May), monsoon (Jun–Sep) and
  post-monsoon (Oct–Dec). One full monsoon cycle is the scientific core.

## 3. Kit (about ₹5–15k per team)

| Item | Measures | Field in the app |
|---|---|---|
| Secchi disk (20 cm, black/white) on a marked rope | Clarity | `secchi_cm`, `secchi_bottom` |
| Forel-Ule colour scale (printed, or the EyeOnWater app) | Water colour | `forel_ule` |
| Thermometer (digital probe) | Water temperature | `water_temp_c` |
| pH strips or meter | pH | `ph` |
| DO drop-test kit or meter | Dissolved oxygen | `do_mg_l` |
| Nitrate, phosphate and ammonia kits | Nutrients | `nitrate_no3_mg_l`, `phosphate_po4_mg_l`, `ammonia_n_mg_l` |
| Turbidity tube (optional) | Turbidity | `turbidity_ntu` |
| EC / TDS pen (optional) | Salinity, dissolved solids | `ec_us_cm`, `tds_mg_l` |
| H₂S strip bottles | Faecal contamination (presence/absence) | `h2s_positive` |
| White/grey card, phone | Photo of the water | photo |
| Clean bottles, cool box with ice packs | Lab subset | – |

Units matter. Nitrate is entered **as NO₃** and phosphate **as PO₄** (what most Indian kits report). Ammonia is entered
**as N**. If your kit reports differently, convert before entering and write that in the kit field.

## 4. At each site, in this order

1. **Note the time** (the app records it in IST) and the weather (sun, cloud, rain, wind) in the notes.
2. **Photo:** stand with the sun behind you. Point the phone at the water at about 40° from vertical, with the
   white/grey card in the frame. Avoid sun glint and your own shadow.
3. **Secchi depth:** on the shaded side, lower the disk until it disappears, then raise it until it reappears. Record
   the mean, in cm. If the disk lies visible on the bottom, record that depth and tick "hit bottom".
4. **Forel-Ule colour:** hold the scale against the water seen over the Secchi disk at half the Secchi depth.
5. **Water temperature:** 10–30 cm below the surface, after the reading settles.
6. **Collect water** 10–30 cm below the surface (not the surface film) for the kits. Run the kits **on site**, timed
   exactly as the instructions say.
7. **DO:** fill the bottle under water without bubbles and fix the sample at once.
8. **H₂S strip:** fill to the line, keep it at room temperature, and read it after 24–48 h. Add the result to the
   sample afterwards. You can delete the sample and re-enter it, or enter it through the CSV.
9. **Indicators:** score odour (0–3), floating waste (0–3), foam (0/1) and dead fish (0/1).
10. Leave blank anything you didn't measure. **Never enter 0 for "not measured".**

## 5. Entering data

- **In the field:** open the site in the app, tap **＋ Add sample** and fill in what you measured. The photo is shrunk
  to 1600 px before upload. On saving, the rain, flow and satellite context are attached.
- **In bulk:** download the **CSV template** from the home page and fill in one row per sample. The example row is
  skipped. Then use **⬆ Import CSV**.
  - Match rows to existing sites by `site_id` or `site_name`. Give `lat`, `lon` and `water_body` to create a new site.
  - `sampled_at` takes `2027-03-06 10:40` (read as IST), an ISO time with an offset, or just a date (read as noon IST).
  - `method` is `field_kit`, `meter` or `lab`. A lab result and a field-kit result from the same day are both kept.
    The rules use the lab value.
  - The import is all-or-nothing up to the first bad row, and the error names the line.
- **Export:** **⬇ Export dataset** (all sites) or **⬇ CSV for this site** gives one wide row per sample, as described
  in section 8.

## 6. Quality control

- **Duplicates:** at one site per visit, take a second sample and measure it again. Enter it as a separate sample with
  "duplicate" in the notes. The spread between the two is your field precision.
- **Blanks:** once a month, run the kits on bottled distilled water. This catches contaminated kits.
- **Kit lots:** write the brand and lot number in the kit field. Strips change between lots.
- **Expiry and storage:** keep strips dry and out of the sun, and note opening dates.
- **Range checks:** the app rejects impossible values (for example pH 19). Check odd but possible values on site.
- **Same observer** where possible, and record who sampled. Colour-matching strips is subjective.

## Lab validation subset

Send about **10% of samples** (at least 2 per site per season) to a lab: a college chemistry department, or a
NABL-accredited lab for BOD and coliform.

- Split the same water: one part for the kits on site, one bottle on ice to the lab **within 24 h** (6 h for coliform).
- Ask for: BOD (5-day, 20 °C), total and faecal coliform (MPN/100 mL), pH, DO, nitrate, phosphate, ammonia and, if
  possible, EC, COD, SAR and boron. With these the CPCB classes A–E can be assessed in full.
- Enter the lab results as a separate sample with method **Laboratory**, using the **same date and time** as the
  field sample.
- In the paper, report kit vs lab agreement for each parameter (bias, mean absolute error, and how often the kit
  places the sample in the same CPCB class).

## 7. Safety

- Always sample in pairs. Never wade into a fast or monsoon-swollen river. Use a bucket on a rope from a bridge or ghat.
- Wear gloves. Sewage-affected Indian rivers carry real pathogen loads. Wash your hands before eating.
- Check the site page first. If the flood rule is high, skip the visit.

## 8. What the export contains (data dictionary)

| Columns | Meaning |
|---|---|
| `sample_id`, `site_id`, `site_name`, `water_body`, `lat`, `lon` | Identity and location |
| `sampled_at`, `local_date`, `season` | Time (ISO with offset), date in IST, IMD season |
| `method`, `kit`, `observer` | How and by whom |
| one column per parameter | Measured values in the units of the catalog (`GET /api/field/params`) |
| `free_ammonia_n_mg_l` | Derived from total ammonia, pH and temperature (Emerson et al. 1975) |
| `rain_24h_mm`, `rain_48h_mm`, `rain_7d_mm`, `dry_days_before`, `air_tmax_c`, `wind_max_kmh` | Open-Meteo weather before the sample |
| `discharge_m3s_model`, `flow_pct_season_model` | GloFAS modelled flow and its percentile for that date (rivers only) |
| `s2_scene_id`, `s2_datetime`, `s2_cloud_pct`, `s2_hours_from_sample` | Closest Sentinel-2 L2A scene within ±3 days |
| `cpcb_best_class`, `cpcb_bathing` | CPCB use class met by this sample alone; bathing criteria result |
| `rule_<id>` | Each AquaSense rule's level using everything measured |
| `wx_<id>` | The same rule using weather and flow only (what AquaSense says without a sample) |
| `notes`, `photo` | Free text; photo file name (`GET /api/field/photos/<name>`) |

Comparing `wx_<id>` with `rule_<id>` (and with the lab values) is the core evaluation: how often do weather and
flow alone get the water's condition right?
