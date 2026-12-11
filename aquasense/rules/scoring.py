"""'Should I swim / paddle / fish here?' scores: a visible weighted sum of rule levels, no ML.

The web UI repeats this formula in JavaScript so users can edit the weights live; keep the two in step.
"""
from __future__ import annotations

import math

PENALTY = {"low": 0.0, "elevated": 0.5, "high": 1.0, "unknown": 0.0}


def score_activity(activity: dict, results: list[dict], facts: dict | None = None) -> dict:
    by_id = {r["id"]: r for r in results}
    weights = activity["weights"]
    score = 100.0
    unknown = []
    reasons = []
    for rule_id, w in weights.items():
        r = by_id.get(rule_id)
        if r is None or not w:
            continue
        if r["level"] == "unknown":
            unknown.append(rule_id)
            continue
        pen = w * PENALTY[r["level"]]
        if pen:
            score -= pen
            reasons.append(f"{r['title']}: {r['level']} (-{pen:g})")
    score = max(0.0, min(100.0, score))
    avoid = [rid for rid in activity.get("avoid_if_high", []) if by_id.get(rid, {}).get("level") == "high"]
    needs = activity.get("requires_any_fact") or []
    limited = bool(needs) and facts is not None and not any(facts.get(f) is not None for f in needs)
    if avoid:
        verdict = "avoid"
    elif limited:
        verdict = "limited"
    elif score >= 75:
        verdict = "good"
    elif score >= 50:
        verdict = "caution"
    else:
        verdict = "poor"
    # Round half up, like JavaScript's Math.round in web/app.js (Python's round() would give 92 for 92.5, JS 93).
    return {"title": activity["title"], "score": None if verdict == "limited" else math.floor(score + 0.5),
            "verdict": verdict,
            "reasons": reasons, "avoid_because": avoid, "unknown": unknown}


def score_all(activities: dict, results: list[dict], facts: dict | None = None) -> dict:
    return {k: score_activity(a, results, facts) for k, a in activities.items()}
