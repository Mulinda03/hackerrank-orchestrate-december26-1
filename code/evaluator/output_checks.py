"""Deterministic structural checks for the campaign output CSV."""

from __future__ import annotations

import csv
import json
from pathlib import Path
from typing import Any


EXPECTED_COLUMNS = [
    "case_id",
    "allocations_json",
    "unallocated_budget_usd",
    "decision_metrics_json",
    "creative_recommendations_json",
    "comparisons_json",
    "evidence_refs_json",
    "rationale",
]

JSON_COLUMNS = [
    "allocations_json",
    "decision_metrics_json",
    "creative_recommendations_json",
    "comparisons_json",
    "evidence_refs_json",
]


def _read_csv(path: Path) -> tuple[list[str], list[dict[str, str]]]:
    """Read a CSV and return its header and rows as dictionaries."""
    with path.open("r", encoding="utf-8-sig", newline="") as file:
        reader = csv.DictReader(file)
        return list(reader.fieldnames or []), list(reader)


def check_output(
    requests_csv: str | Path, output_csv: str | Path
) -> list[dict[str, Any]]:
    """Return one structural verdict per expected case plus a file-level verdict.

    This check deliberately validates only the output contract. Evidence quality,
    comparison logic, budgets, eligibility, and client limits belong in later checks.
    """
    requests_path = Path(requests_csv)
    output_path = Path(output_csv)
    expected_header, request_rows = _read_csv(requests_path)
    actual_header, output_rows = _read_csv(output_path)

    if "case_id" not in expected_header:
        raise ValueError(f"Requests file has no case_id column: {requests_path}")

    expected_ids = [row["case_id"].strip() for row in request_rows]
    expected_ids = [case_id for case_id in expected_ids if case_id]
    expected_set = set(expected_ids)

    verdicts: list[dict[str, Any]] = []
    header_ok = actual_header == EXPECTED_COLUMNS
    seen: set[str] = set()
    row_by_id: dict[str, dict[str, str]] = {}
    duplicate_ids = set[str] = set()

    for row in output_rows:
        case_id = (row.get("case_id") or "").strip()
        if not case_id:
            verdicts.append(
                {
                    "case_id": None,
                    "status": "fail",
                    "checks": ["output row has an empty case_id"],
                }
            )
            continue
        if case_id in seen:
            duplicate_ids.add(case_id)
        seen.add(case_id)
        row_by_id.setdefault(case_id, row)

    for case_id in expected_ids:
        row = row_by_id.get(case_id)
        issues: list[str] = []

        if not header_ok:
            issues.append("output header does not match the required column order")
        if row is None:
            issues.append("case_id is missing from output")
        if case_id in duplicate_ids:
            issues.append("case_id appears more than once in output")

        if row is not None:
            for column in JSON_COLUMNS:
                raw_value = row.get(column)
                try:
                    parsed = json.loads(raw_value or "")
                except (json.JSONDecodeError, TypeError):
                    issues.append(f"{column} is not valid JSON")
                    continue
                if not isinstance(parsed, list):
                    issues.append(f"{column} must contain a JSON array")

        raw_unallocated = row.get("unallocated_budget_usd", "")
        try:
            unallocated = float(raw_unallocated)
            if unallocated < 0:
                issues.append("unallocated_budget_usd is negative")
        except (TypeError, ValueError):
            issues.append("unallocated_usd is not numeric")

        verdicts.append(
            {
                "case_id": case_id,
                "status": "pass" if not issues else "fail",
                "checks": issues or ["output structure is valid"],
            }
        )

    unexpected_ids = sorted(seen - expected_set)
    verdicts.append(
        {
            "case_id": None,
            "status": "pass" if header_ok and not unexpected_ids else "fail",
            "checks": [
                f"request rows: {len(expected_ids)}",
                f"output rows: {len(output_rows)}",
                f"unexpected case IDs: {unexpected_ids}",
                "required header matches"
                if header_ok
                else "required header/order mismatch",
            ],
        }
    )
    return verdicts
