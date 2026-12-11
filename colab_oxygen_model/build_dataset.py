"""Build the dissolved-oxygen training table from CPCB NWMP river PDFs.

You do NOT need to run this in Colab: its output, cpcb_river_quality.csv, is already in
this folder. Keep it to rebuild or audit the table.

Source: Central Pollution Control Board (CPCB), National Water Quality Monitoring
Programme (NWMP), yearly "Water Quality of Rivers" tables. CPCB's old site
(cpcb.nic.in/wqm/...) now redirects to its new site, which no longer serves the PDFs,
so the copies used here are the Internet Archive's byte-for-byte captures of the
official files (URLs in README.md).

Each table row is one monitoring station for one year:
    station code, location, state, then min and max of
    temperature, dissolved oxygen, pH, conductivity, BOD, nitrate,
    fecal coliform, total coliform (and fecal streptococci from 2019).

Usage (needs `pip install pypdf`):
    python build_dataset.py RAW_PDF_DIR
where RAW_PDF_DIR holds the PDFs named as in SOURCES below.
"""
import csv
import re
import sqlite3
import sys
from pathlib import Path

from pypdf import PdfReader

HERE = Path(__file__).resolve().parent

# file name -> (year, which CPCB series)
SOURCES = {
    "river_2016.pdf": (2016, "major rivers"),
    "rivers_2017.pdf": (2017, "major rivers"),
    "river_2018.pdf": (2018, "major rivers"),
    "river_2019.pdf": (2019, "major rivers"),
    "river_2020.pdf": (2020, "major rivers"),
    "river_2021.pdf": (2021, "major rivers"),
    "medmin_2022.pdf": (2022, "medium & minor rivers"),
    "river_2023.pdf": (2023, "major rivers"),
}

# The rivers AquaSense covers (aquasense/global_sites.json). Indus has no CPCB station in these files.
RIVERS = {
    "Ganga": r"GANGA|GANGES|HOOGHLY|HUGLI",
    "Yamuna": r"YAMUNA",
    "Brahmaputra": r"BRAH?M?A?PUTRA",
    "Teesta": r"TEESTA|TISTA",
    "Godavari": r"GODAVARI",
    "Krishna": r"KRISHNA",
    "Kaveri": r"CAUVERY|KAVERI",
    "Narmada": r"NARMADA",
    "Mahanadi": r"MAHANADI",
    "Tapi": r"TAPI|TAPTI",
    "Chambal": r"CHAMBAL",
    "Periyar": r"PERIYAR",
    "Indus": r"INDUS",
}
# names that contain a river's name but are not that river
NOT_RIVER = re.compile(r"KRISHNA\s*RAJA|KRISHNARAJ|YAMUNA\s*NAGAR|GANGA\s*NAGAR|GANGANAGAR|GANGAPUR|GODAVARI\s+DIST", re.I)

# AquaSense preset sites, matched by the city named in the CPCB location
SITE_TOWNS = {
    "Ganga at Haridwar": ("Ganga", r"HARIDWAR|HARDWAR"),
    "Ganga at Kanpur": ("Ganga", r"KANPUR"),
    "Ganga at Prayagraj": ("Ganga", r"PRAYAGRAJ|ALLAHABAD|SANGAM"),
    "Ganga at Varanasi": ("Ganga", r"VARANASI"),
    "Ganga at Patna": ("Ganga", r"PATNA"),
    "Yamuna at Delhi": ("Yamuna", r"DELHI|NIZAMUDDIN|OKHLA|PALLA|WAZIRABAD|ITO"),
    "Yamuna at Agra": ("Yamuna", r"AGRA"),
    "Brahmaputra at Guwahati": ("Brahmaputra", r"GUWAHATI|GAUHATI"),
    "Teesta at Jalpaiguri": ("Teesta", r"JALPAIGURI"),
    "Godavari at Rajahmundry": ("Godavari", r"RAJAHMUNDRY|RAJAMAHENDRAVARAM|RAJAMUNDRY"),
    "Krishna at Vijayawada": ("Krishna", r"VIJAYAWADA"),
    "Kaveri at Srirangapatna": ("Kaveri", r"SRIRANGAPATNA|SRIRANGAPATANA|SRIRANGAPATTANA"),
    "Narmada at Jabalpur": ("Narmada", r"JABALPUR"),
    "Mahanadi at Cuttack": ("Mahanadi", r"CUTTACK"),
    "Tapi at Surat": ("Tapi", r"SURAT"),
    "Chambal at Kota": ("Chambal", r"KOTA"),
    "Periyar at Aluva": ("Periyar", r"ALUVA|ALWAYE"),
}

PARAMS = ["temp_c", "do_mg_l", "ph", "cond_us_cm", "bod_mg_l", "nitrate_n_mg_l",
          "fecal_coliform_mpn", "total_coliform_mpn", "fecal_strep_mpn"]
# plausible ranges; a value outside means the row was misread, so the row is dropped
RANGES = {"temp_c": (0, 45), "do_mg_l": (0, 20), "ph": (4, 11), "cond_us_cm": (5, 100000),
          "bod_mg_l": (0, 500), "nitrate_n_mg_l": (0, 200)}

STATES = ["ANDHRA PRADESH", "ARUNACHAL PRADESH", "ASSAM", "BIHAR", "CHHATTISGARH", "CHANDIGARH", "DADRA",
          "DAMAN", "DELHI", "GOA", "GUJARAT", "HARYANA", "HIMACHAL PRADESH", "JAMMU", "JHARKHAND", "KARNATAKA",
          "KERALA", "LADAKH", "MADHYA PRADESH", "MAHARASHTRA", "MANIPUR", "MEGHALAYA", "MIZORAM", "NAGALAND",
          "ODISHA", "ORISSA", "PUDUCHERRY", "PONDICHERRY", "PUNJAB", "RAJASTHAN", "SIKKIM", "TAMIL NADU",
          "TELANGANA", "TRIPURA", "UTTAR PRADESH", "UTTARAKHAND", "WEST BENGAL", "ANDAMAN", "LAKSHADWEEP"]
STATE_RE = "|".join(sorted((re.escape(s).replace(r"\ ", r"\s+") for s in STATES), key=len, reverse=True))
NUM = r"(?:\d+(?:\.\d+)?|BDL|NA|N\.A\.?|-|_+|\*|ND)"  # "-", "_", BDL, NA mark a blank or below-detection cell
NUM_RE = re.compile(rf"^{NUM}$")
STATE_AT = re.compile(rf"(?<![A-Z])({STATE_RE})(?:\s*(?:&|AND)\s*KASHMIR)?(?=\s+{NUM}\s+{NUM}\s)")
CODE_RE = re.compile(r"^\d{3,6}$")   # a code that ends a value run
ANY_CODE = re.compile(r"^\d{1,6}$")  # old (2016-17) codes can be 1-2 digits, e.g. "36 KRISHNA AT KARAD"


def page_rows(flat, n_values):
    """Rows on one page of flattened text: CODE LOCATION... STATE v1 ... vN.

    Anchors on a state name followed by numbers, then walks back to the station code.
    """
    out = []
    for m in STATE_AT.finditer(flat):
        after = flat[m.end():].split()
        vals = []
        for i, tok in enumerate(after):
            if not NUM_RE.match(tok):
                break
            # a 3-6 digit number followed by a word is the next row's station code
            if len(vals) >= 16 and CODE_RE.match(tok) and i + 1 < len(after) and re.match(r"[A-Za-z(]", after[i + 1]):
                break
            vals.append(tok)
            if len(vals) == n_values:
                break
        before = flat[:m.start()].split()
        code_i = None
        for j in range(len(before) - 1, max(-1, len(before) - 40), -1):
            tok, prev = before[j], (before[j - 1] if j > 0 else "")
            if ANY_CODE.match(tok) and (NUM_RE.match(prev) or prev.lower() in ("max", "ml)", "100ml)")
                                       or prev.endswith(")") or prev == ""):
                code_i = j
                break
        if code_i is None:
            continue
        out.append((before[code_i], " ".join(before[code_i + 1:]), re.sub(r"\s+", " ", m.group(0)).upper(), vals))
    return out


def to_float(tok):
    try:
        return float(tok)
    except ValueError:
        return None  # BDL, NA, -, ...


def which_river(location):
    loc = location.upper()
    if NOT_RIVER.search(loc):
        loc = NOT_RIVER.sub(" ", loc)
    first = None
    for name, pat in RIVERS.items():
        m = re.search(rf"\b(?:{pat})\b", loc)
        if m and (first is None or m.start() < first[1]):
            first = (name, m.start())
    return first[0] if first else None


def which_site(river, location):
    loc = location.upper()
    for site, (r, pat) in SITE_TOWNS.items():
        if r == river and re.search(rf"\b(?:{pat})\b", loc):
            return site
    return ""


def build(raw_dir):
    rows, stats = [], {"read": 0, "incomplete": 0, "out_of_range": 0, "other_river": 0, "duplicate": 0}
    seen = set()
    for fname, (year, series) in SOURCES.items():
        path = Path(raw_dir) / fname
        if not path.exists():
            print(f"missing {path}, skipped")
            continue
        n_values = 18 if year >= 2019 else 16  # fecal streptococci added in 2019
        for page in PdfReader(str(path)).pages:
            flat = re.sub(r"\s+", " ", page.extract_text() or "")
            for code, loc, state, vals in page_rows(flat, n_values):
                stats["read"] += 1
                if len(vals) < 16:  # a blank cell: we can't tell which column moved, so drop the row
                    stats["incomplete"] += 1
                    continue
                river = which_river(loc)
                if not river:
                    stats["other_river"] += 1
                    continue
                rec = {"year": year, "series": series, "station_code": code, "location": loc.strip(),
                       "state": state, "river": river, "aquasense_site": which_site(river, loc)}
                nums = [to_float(v) for v in vals[:18]]
                ok = True
                for k, p in enumerate(PARAMS):
                    lo = nums[2 * k] if 2 * k < len(nums) else None
                    hi = nums[2 * k + 1] if 2 * k + 1 < len(nums) else None
                    if p in RANGES:
                        a, b = RANGES[p]
                        for v in (lo, hi):
                            if v is not None and not (a <= v <= b):
                                ok = False
                    if lo is not None and hi is not None and lo > hi:
                        ok = False
                    rec[f"{p}_min"], rec[f"{p}_max"] = lo, hi
                if not ok or rec["do_mg_l_min"] is None:
                    stats["out_of_range"] += 1
                    continue
                key = (year, code)
                if key in seen:  # same station printed in two tables (e.g. Yamuna and Ganga basin)
                    stats["duplicate"] += 1
                    continue
                seen.add(key)
                # one sample in the year: every min equals its max, so "min" is not a yearly low
                pairs = [(rec[f"{q}_min"], rec[f"{q}_max"]) for q in PARAMS[:5]
                         if rec[f"{q}_min"] is not None and rec[f"{q}_max"] is not None]
                rec["single_sample"] = int(len(pairs) >= 3 and all(a == b for a, b in pairs))
                rows.append(rec)
    return rows, stats


def write(rows):
    cols = ["year", "series", "station_code", "location", "state", "river", "aquasense_site", "single_sample"] + \
           [f"{p}_{e}" for p in PARAMS for e in ("min", "max")]
    with open(HERE / "cpcb_river_quality.csv", "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=cols)
        w.writeheader()
        w.writerows(rows)
    db = HERE / "cpcb_river_quality.sqlite"
    db.unlink(missing_ok=True)
    con = sqlite3.connect(db)
    types = {c: ("INTEGER" if c in ("year", "single_sample") else "REAL" if c.endswith(("_min", "_max")) else "TEXT") for c in cols}
    con.execute(f"CREATE TABLE river_quality ({', '.join(f'{c} {types[c]}' for c in cols)}, "
                "PRIMARY KEY (year, station_code))")
    con.executemany(f"INSERT INTO river_quality VALUES ({', '.join('?' * len(cols))})",
                    [[r[c] for c in cols] for r in rows])
    con.commit()
    con.close()


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    rows, stats = build(sys.argv[1])
    write(rows)
    print(f"kept {len(rows)} station-years; {stats}")
