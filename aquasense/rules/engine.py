"""Evaluate JSON rules against a dict of facts.

A condition is [fact, op, threshold]. A missing fact makes that condition false and is reported,
so the UI can say "no DO sensor here" instead of silently showing 'low'.
"""
from __future__ import annotations

import json
import operator
from pathlib import Path

OPS = {"<": operator.lt, "<=": operator.le, ">": operator.gt, ">=": operator.ge, "==": operator.eq}
DEFAULT_RULES = Path(__file__).with_name("starter_rules.json")


def load_config(path: Path = DEFAULT_RULES) -> dict:
    return json.loads(path.read_text())


def load_rules(path: Path = DEFAULT_RULES) -> list[dict]:
    return load_config(path)["rules"]


def load_activities(path: Path = DEFAULT_RULES) -> dict:
    return {k: v for k, v in load_config(path).get("activities", {}).items() if not k.startswith("_")}


def _check(cond: list, facts: dict) -> tuple[bool, str | None, bool]:
    fact, op, threshold = cond
    value = facts.get(fact)
    if value is None:
        return False, None, True
    ok = OPS[op](value, threshold)
    return ok, f"{fact} = {value:g} {op} {threshold}" if ok else None, False


def evaluate(rule: dict, facts: dict) -> dict:
    referenced = {c[0] for lvl in rule["levels"] for c in lvl.get("any", []) + lvl.get("all", [])}
    missing = sorted(f for f in referenced if facts.get(f) is None)
    for lvl in rule["levels"]:
        if "all" in lvl:
            results = [_check(c, facts) for c in lvl["all"]]
            if results and all(r[0] for r in results):
                return {"id": rule["id"], "title": rule["title"], "level": lvl["level"],
                        "because": [r[1] for r in results], "missing": missing}
        if "any" in lvl:
            hits = [r[1] for r in (_check(c, facts) for c in lvl["any"]) if r[0]]
            if hits:
                return {"id": rule["id"], "title": rule["title"], "level": lvl["level"],
                        "because": hits, "missing": missing}
    level = "unknown" if len(missing) == len(referenced) else "low"
    return {"id": rule["id"], "title": rule["title"], "level": level, "because": [], "missing": missing}


def evaluate_all(facts: dict, rules: list[dict] | None = None) -> list[dict]:
    return [evaluate(r, facts) for r in (load_rules() if rules is None else rules)]
