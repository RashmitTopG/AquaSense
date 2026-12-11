"""CPCB Designated Best Use classes (A-E) and bathing-water criteria for one set of measured values. No ML.

classify({"ph": 7.4, "do_mg_l": 5.6, "bod_mg_l": 2.8, "total_coliform_mpn": 300})
-> {"best_class": "B", "classes": [...per class status...], "bathing": {...}, "label": "Class B ..."}

Status per class: "meets" (every condition measured and passing), "fails" (at least one measured condition fails),
or "incomplete" (nothing measured fails, but some conditions have no measurement). Field kits rarely measure BOD or
coliform, so "incomplete" is common and honest: it says which lab tests would settle the class.
"""
from __future__ import annotations

import json
import operator
from pathlib import Path

OPS = {"<": operator.lt, "<=": operator.le, ">": operator.gt, ">=": operator.ge}
CRITERIA_FILE = Path(__file__).with_name("cpcb_criteria.json")


def load_criteria() -> dict:
    return json.loads(CRITERIA_FILE.read_text())


def _assess(criteria: list, values: dict) -> dict:
    checks = []
    for param, op, limit in criteria:
        v = values.get(param)
        ok = None if v is None else OPS[op](v, limit)
        checks.append({"param": param, "op": op, "limit": limit, "value": v, "ok": ok})
    if any(c["ok"] is False for c in checks):
        status = "fails"
    elif all(c["ok"] for c in checks):
        status = "meets"
    else:
        status = "incomplete"
    missing = sorted({c["param"] for c in checks if c["ok"] is None})
    return {"status": status, "checks": checks, "missing": missing}


def classify(values: dict, criteria: dict | None = None) -> dict:
    criteria = criteria or load_criteria()
    classes = []
    for c in criteria["classes"]:
        classes.append({"class": c["class"], "use": c["use"], **_assess(c["criteria"], values)})
    met = [c["class"] for c in classes if c["status"] == "meets"]
    best = met[0] if met else None
    bath = criteria["bathing"]
    bathing = {"title": bath["title"], **_assess(bath["criteria"], values)}
    if bathing["status"] == "meets":
        desirable = _assess(bath.get("desirable", []), values)
        bathing["desirable"] = desirable["status"]

    if best:
        label = f"Class {best}: {next(c['use'] for c in classes if c['class'] == best).lower()}"
    elif all(c["status"] == "fails" for c in classes):
        label = "Below class E: fails every use class that was assessed"
    else:
        possible = [c["class"] for c in classes if c["status"] == "incomplete"]
        label = (f"Not enough measurements; could still be class {', '.join(possible)}" if possible
                 else "Not enough measurements")
    return {"best_class": best, "classes": classes, "bathing": bathing, "label": label,
            "source": criteria.get("_source")}
