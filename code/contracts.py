"""Published campaign plan contract and serialization safeguards."""
from __future__ import annotations

import csv
import hashlib
import json
import math
from pathlib import Path
from typing import Literal, TypedDict

SCHEMA_VERSION = "1.0"
OUTPUT_HEADER = ["case_id", "allocations_json", "unallocated_budget_usd", "decision_metrics_json", "creative_recommendations_json", "comparisons_json", "evidence_refs_json", "rationale"]
STATUSES = {"confirmed", "pending", "unavailable", "partial_window", "projected"}

class Scope(TypedDict):
    scope_id: str

class Allocation(TypedDict):
    ad_variant_id: str
    scope: Scope
    allocation_usd: float

class Plan(TypedDict):
    case_id: str
    allocations: list[dict]
    unallocated_budget_usd: float
    decision_metrics: list[dict]
    creative_recommendations: list[dict]
    comparisons: list[dict]
    evidence_refs: list[dict]
    rationale: str

def canonical(value) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)

def digest(value) -> str:
    return hashlib.sha256(canonical(value).encode()).hexdigest()

def validate_plan(plan: dict, request: dict | None = None) -> list[str]:
    """Structural and cash invariants; independent evaluator checks source semantics."""
    errors = []
    if not isinstance(plan, dict):
        return ["plan must be an object"]
    try:
        canonical(plan)
    except (ValueError, TypeError):
        errors.append("plan contains non-JSON or nonfinite values")
    array_keys = ["allocations", "decision_metrics", "creative_recommendations", "comparisons", "evidence_refs"]
    arrays = {}
    for key in array_keys:
        if not isinstance(plan.get(key), list) or any(not isinstance(x, dict) for x in plan.get(key, [])):
            errors.append(f"{key} must be an array of objects")
        arrays[key] = [x for x in plan.get(key, []) if isinstance(x, dict)] if isinstance(plan.get(key), list) else []
    if not isinstance(plan.get("case_id"), str) or not isinstance(plan.get("rationale"), str):
        errors.append("case_id and rationale must be strings")
    total = 0.0
    seen = set()
    for allocation in arrays["allocations"]:
        scope = allocation.get("scope")
        pair = (allocation.get("ad_variant_id"), scope.get("scope_id") if isinstance(scope, dict) else None)
        if not all(isinstance(x, str) and x for x in pair):
            errors.append("allocation requires ad and scope identifiers")
        if all(isinstance(x, str) for x in pair) and pair in seen:
            errors.append("duplicate allocation pair")
        if all(isinstance(x, str) for x in pair):
            seen.add(pair)
        amount = allocation.get("allocation_usd")
        if not isinstance(amount, (float, int)) or isinstance(amount, bool) or not math.isfinite(amount) or amount <= 0:
            errors.append("allocation must be positive finite USD")
        else:
            total += amount
    unallocated = plan.get("unallocated_budget_usd")
    if not isinstance(unallocated, (float, int)) or isinstance(unallocated, bool) or not math.isfinite(unallocated) or unallocated < 0:
        errors.append("unallocated_budget_usd must be finite and nonnegative")
    elif request:
        if abs(total + unallocated - float(request["budget_usd"])) > 0.005:
            errors.append("rollout plus unallocated does not equal request budget")
        if plan.get("case_id") != request["case_id"]:
            errors.append("wrong case_id")
    for metric in arrays["decision_metrics"]:
        for key in ["primary", "secondary"]:
            value = metric.get(key, {})
            if not isinstance(value, dict) or not {"name", "value", "unit", "status"}.issubset(value):
                errors.append(f"metric {key} missing required fields")
            elif not isinstance(value["status"], str) or value["status"] not in STATUSES:
                errors.append(f"invalid {key} status")
        secondary = metric.get("secondary") if isinstance(metric.get("secondary"), dict) else {}
        if not {"operator", "limit", "meets_limit"}.issubset(secondary):
            errors.append("secondary missing limit check")
        elif secondary["operator"] not in ("<=", ">=") or (secondary["meets_limit"] is not None and type(secondary["meets_limit"]) is not bool):
            errors.append("invalid secondary limit semantics")
    for comparison in arrays["comparisons"]:
        if comparison.get("status") not in ("analyzed", "proposed"):
            errors.append("invalid comparison status")
        for key in ["arms", "varied", "held_fixed"]:
            if not isinstance(comparison.get(key), list) or any(not isinstance(x, str) for x in comparison[key]):
                errors.append(f"comparison {key} must contain strings")
        if comparison.get("status") == "analyzed" and not isinstance(comparison.get("comparison_id"), str):
            errors.append("analyzed comparison requires source ID")
        if comparison.get("status") == "proposed" and comparison.get("comparison_id") is not None:
            errors.append("proposed comparison ID must be null")
    return errors

def plan_to_row(plan: dict) -> dict:
    row = {"case_id": plan["case_id"], "unallocated_budget_usd": plan["unallocated_budget_usd"], "rationale": plan["rationale"]}
    for key in ["allocations", "decision_metrics", "creative_recommendations", "comparisons", "evidence_refs"]:
        row[key + "_json"] = json.dumps(plan[key], ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    return row

def write_output(path: Path, plans: list[dict], expected_ids: list[str]) -> None:
    if len(expected_ids) != len(set(expected_ids)) or [x["case_id"] for x in plans] != expected_ids:
        raise ValueError("Output coverage/order differs from the requested run")
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    with temporary.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=OUTPUT_HEADER, lineterminator="\n")
        writer.writeheader()
        writer.writerows(plan_to_row(plan) for plan in plans)
    temporary.replace(path)
