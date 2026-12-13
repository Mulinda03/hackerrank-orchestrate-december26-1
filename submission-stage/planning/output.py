"""Serialize campaign plans into the challenge output.csv contract."""

from __future__ import annotations

import csv
import json
import math
from pathlib import Path
from typing import Any, Iterable


OUTPUT_COLUMNS = [
    "case_id",
    "allocations_json",
    "unallocated_budget_usd",
    "decision_metrics_json",
    "creative_recommendations_json",
    "comparisons_json",
    "evidence_refs_json",
    "rationale",
]
ARRAY_FIELDS = [
    ("allocations", "allocations_json"),
    ("decision_metrics", "decision_metrics_json"),
    ("creative_recommendations", "creative_recommendations_json"),
    ("comparisons", "comparisons_json"),
    ("evidence_refs", "evidence_refs_json"),
]


def _array_cell(value: Any, field: str) -> str:
    if value is None:
        value = []
    if not isinstance(value, list):
        raise ValueError(f"{field} must be a list")
    if any(not isinstance(item, dict) for item in value):
        raise ValueError(f"{field} entries must be objects")
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


def _money_cell(value: Any) -> str:
    if isinstance(value, bool):
        raise ValueError("unallocated_budget_usd must be numeric")
    try:
        amount = float(value)
    except (TypeError, ValueError):
        raise ValueError("unallocated_budget_usd must be numeric") from None
    if not math.isfinite(amount) or amount < 0:
        raise ValueError("unallocated_budget_usd must be finite and nonnegative")
    return f"{amount:.2f}"


def build_output_row(plan: dict[str, Any]) -> dict[str, str]:
    """Convert a normalized plan object into one CSV row."""
    case_id = plan.get("case_id")
    if not isinstance(case_id, str) or not case_id.strip():
        raise ValueError("Every plan needs a nonempty case_id")

    row = {"case_id": case_id.strip()}
    for plan_key, output_key in ARRAY_FIELDS:
        row[output_key] = _array_cell(plan.get(plan_key), plan_key)

    if "unallocated_budget_usd" not in plan:
        raise ValueError(f"Plan {case_id} has no unallocated_budget_usd")
    row["unallocated_budget_usd"] = _money_cell(plan["unallocated_budget_usd"])

    rationale = plan.get("rationale")
    if not isinstance(rationale, str) or not rationale.strip():
        raise ValueError(f"Plan {case_id} needs a rationale")
    row["rationale"] = rationale.strip()
    return row


def write_output_csv(
    requests: Iterable[dict[str, Any]],
    plans: Iterable[dict[str, Any]],
    output_path: str | Path,
) -> int:
    """Write one plan per request in request order; reject coverage mismatches."""
    request_ids = [str(request.get("case_id", "")).strip() for request in requests]
    if any(not case_id for case_id in request_ids):
        raise ValueError("Every request needs a nonempty case_id")
    if len(set(request_ids)) != len(request_ids):
        raise ValueError("Requests contain duplicate case_ids")

    plan_rows: dict[str, dict[str, str]] = {}
    for plan in plans:
        row = build_output_row(plan)
        case_id = row["case_id"]
        if case_id in plan_rows:
            raise ValueError(f"Duplicate plan for case_id {case_id}")
        plan_rows[case_id] = row

    expected = set(request_ids)
    actual = set(plan_rows)
    missing = sorted(expected - actual)
    unexpected = sorted(actual - expected)
    if missing or unexpected:
        raise ValueError(
            f"Plan coverage mismatch; missing={missing}, unexpected={unexpected}"
        )

    destination = Path(output_path)
    destination.parent.mkdir(parents=True, exist_ok=True)
    with destination.open("w", encoding="utf-8", newline="") as file:
        writer = csv.DictWriter(file, fieldnames=OUTPUT_COLUMNS, extrasaction="raise")
        writer.writeheader()
        for case_id in request_ids:
            writer.writerow(plan_rows[case_id])
    return len(request_ids)
