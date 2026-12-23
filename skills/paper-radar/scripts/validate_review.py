#!/usr/bin/env python3
"""Validate agent-written review.json against candidates.json and topics.json thresholds."""

from __future__ import annotations

import argparse
import sys
from typing import Any

from _common import load_config, load_json

VALID_TIERS = {"S", "A", "B", "DROP"}
VALID_DECISIONS = {"select", "archive_only", "drop"}
VALID_AFF_TYPES = {"学术界", "工业界", "产学研合作", "未知"}


def expected_tier(score: float, fcfg: dict[str, Any]) -> str:
    s_min = float(fcfg.get("s_tier_min_score", 8.5))
    a_min = float(fcfg.get("a_tier_min_score", 6.5))
    b_min = float(fcfg.get("b_tier_min_score", 5.0))
    if score >= s_min:
        return "S"
    if score >= a_min:
        return "A"
    if score >= b_min:
        return "B"
    return "DROP"


def expected_decision(tier: str) -> str:
    if tier in ("S", "A"):
        return "select"
    if tier == "B":
        return "archive_only"
    return "drop"


def validate(config: dict[str, Any], packed: dict[str, Any], review: dict[str, Any]) -> list[str]:
    errors: list[str] = []
    if not isinstance(review, dict):
        return ["review.json root must be a JSON object"]

    if not isinstance(review.get("weekly_synthesis_zh"), str) or not review["weekly_synthesis_zh"].strip():
        errors.append("missing or empty weekly_synthesis_zh")

    reviews = review.get("reviews")
    if not isinstance(reviews, list):
        return errors + ["reviews must be a list"]

    cand_keys = [c["paper_key"] for c in (packed.get("candidates") or [])]
    cand_set = set(cand_keys)
    seen_keys: set[str] = set()
    fcfg = config.get("filtering") or {}

    for idx, r in enumerate(reviews):
        prefix = f"reviews[{idx}]"
        if not isinstance(r, dict):
            errors.append(f"{prefix}: must be an object")
            continue
        key = r.get("paper_key")
        if not key or key not in cand_set:
            errors.append(f"{prefix}: unknown paper_key {key!r}")
            continue
        if key in seen_keys:
            errors.append(f"{prefix}: duplicate paper_key {key!r}")
            continue
        seen_keys.add(key)

        score = r.get("score")
        if not isinstance(score, (int, float)) or not (0.0 <= float(score) <= 10.0):
            errors.append(f"{prefix} ({key}): invalid score {score!r}")
            continue

        tier = r.get("tier")
        exp_t = expected_tier(float(score), fcfg)
        if tier not in VALID_TIERS or tier != exp_t:
            errors.append(f"{prefix} ({key}): tier={tier!r} does not match score={score} (expected {exp_t})")

        dec = r.get("decision")
        exp_d = expected_decision(exp_t)
        if dec not in VALID_DECISIONS or dec != exp_d:
            errors.append(f"{prefix} ({key}): decision={dec!r} does not match tier={exp_t} (expected {exp_d})")

        aff_type = r.get("affiliation_type")
        if aff_type not in VALID_AFF_TYPES:
            errors.append(f"{prefix} ({key}): invalid affiliation_type {aff_type!r}")

        for req in ("one_liner_zh", "reason_zh", "category"):
            if not isinstance(r.get(req), str) or not r[req].strip():
                errors.append(f"{prefix} ({key}): missing required string field {req}")

        if tier in ("S", "A"):
            for req in ("affiliations_zh", "problem_zh", "method_zh", "metrics_zh"):
                if not isinstance(r.get(req), str) or not r[req].strip():
                    errors.append(f"{prefix} ({key}): S/A item missing required field {req}")

        tags = r.get("tags")
        if not isinstance(tags, list) or not all(isinstance(t, str) and t.strip() for t in tags):
            errors.append(f"{prefix} ({key}): tags must be a list of non-empty strings")

    missing = cand_set - seen_keys
    if missing:
        errors.append(f"missing reviews for {len(missing)} candidates: {sorted(missing)[:10]}")

    return errors


def main() -> int:
    parser = argparse.ArgumentParser(description="Validate review.json.")
    parser.add_argument("--config", required=True)
    parser.add_argument("--packed", required=True, help="candidates.json from dedup_and_pack.py")
    parser.add_argument("--review", required=True, help="Agent-written review.json")
    args = parser.parse_args()

    errors = validate(load_config(args.config), load_json(args.packed), load_json(args.review))
    if errors:
        for e in errors:
            sys.stderr.write(f"ERROR: {e}\n")
        return 1
    print("VALID")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
