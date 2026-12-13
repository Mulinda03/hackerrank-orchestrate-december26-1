"""Checks for budget, eligibility, spend caps, and secondary metric limits."""

from __future__ import annotations

import math
from collections import defaultdict
from typing import Any, Iterable


_VALID_STATUSES = {"confirmed", "pending", "unavailable", "partial_window", "projected"}
_OPERATORS = {"<=", "<", ">=", ">", "=="}


def _number(value: Any) -> float | None:
    if isinstance(value, bool):
        return None
    try:
        result = float(value)
    except (TypeError, ValueError):
        return None
    return result if math.isfinite(result) else None


def _scope_id(item: dict[str, Any]) -> str | None:
    scope = item.get("scope")
    if not isinstance(scope, dict) or scope.get("scope_id") is None:
        return None
    return str(scope["scope_id"])


def _within_limit(value: float, operator: str, limit: float) -> bool | None:
    if operator == "<=":
        return value <= limit
    if operator == "<":
        return value < limit
    if operator == ">=":
        return value >= limit
    if operator == ">":
        return value > limit
    if operator == "==":
        return math.isclose(value, limit, rel_tol=0.0, abs_tol=1e-9)
    return None


def check_decision(
    case_id: str,
    budget_usd: Any,
    unallocated_budget_usd: Any,
    allocations: Iterable[dict[str, Any]],
    decision_metrics: Iterable[dict[str, Any]],
    eligible_pairs: Iterable[tuple[str, str]],
    secondary_rule: dict[str, Any] | None = None,
    ad_caps_usd: dict[str, float] | None = None,
    scope_caps_usd: dict[str, float] | None = None,
    pair_caps_usd: dict[tuple[str, str], float] | None = None,
) -> dict[str, Any]:
    """Check budget, eligibility, ad/scope/pair caps, and secondary limits."""
    issues: list[str] = []
    budget = _number(budget_usd)
    unallocated = _number(unallocated_budget_usd)

    if budget is None or budget < 0:
        issues.append("client budget is missing, invalid, or negative")
    if unallocated is None or unallocated < 0:
        issues.append("unallocated budget is missing, invalid, or negative")

    eligible = {(str(ad), str(scope)) for ad, scope in eligible_pairs}
    allocated_total = 0.0
    spend_by_ad: dict[str, float] = defaultdict(float)
    spend_by_scope: dict[str, float] = defaultdict(float)
    spend_by_pair: dict[tuple[str, str], float] = defaultdict(float)
    funded_pairs: set[tuple[str, str]] = set()

    for index, allocation in enumerate(allocations):
        if not isinstance(allocation, dict):
            issues.append(f"allocation {index} is not an object")
            continue

        ad_id = allocation.get("ad_variant_id")
        scope_id = _scope_id(allocation)
        amount = _number(allocation.get("allocation_usd"))

        if ad_id is None or not str(ad_id).strip():
            issues.append(f"allocation {index} has no ad_variant_id")
            continue
        ad_id = str(ad_id)

        if scope_id is None:
            issues.append(f"allocation {index} has no scope.scope_id")
            continue

        if amount is None or amount <= 0:
            issues.append(f"allocation {index} amount must be a positive number")
            continue

        pair = (ad_id, scope_id)
        funded_pairs.add(pair)
        allocated_total += amount
        spend_by_ad[ad_id] += amount
        spend_by_scope[scope_id] += amount
        spend_by_pair[pair] += amount

        if pair not in eligible:
            issues.append(f"allocation uses ineligible ad/scope pair {pair}")

    if budget is not None and unallocated is not None:
        if not math.isclose(
            allocated_total + unallocated,
            budget,
            rel_tol=0.0,
            abs_tol=0.01,
        ):
            issues.append(
                f"allocations plus unallocated budget "
                f"({allocated_total + unallocated:.2f}) "
                f"do not reconcile to budget ({budget:.2f})"
            )

    for ad_id, cap in (ad_caps_usd or {}).items():
        cap_value = _number(cap)
        if (
            cap_value is not None
            and spend_by_ad.get(str(ad_id), 0.0) > cap_value + 0.01
        ):
            issues.append(f"spend for ad {ad_id} exceeds its USD cap")

    for scope_id, cap in (scope_caps_usd or {}).items():
        cap_value = _number(cap)
        if (
            cap_value is not None
            and spend_by_scope.get(str(scope_id), 0.0) > cap_value + 0.01
        ):
            issues.append(f"spend for scope {scope_id} exceeds its USD cap")

    for pair, cap in (pair_caps_usd or {}).items():
        cap_value = _number(cap)
        normalized_pair = (str(pair[0]), str(pair[1]))
        if (
            cap_value is not None
            and spend_by_pair.get(normalized_pair, 0.0) > cap_value + 0.01
        ):
            issues.append(f"spend for ad/scope pair {pair} exceeds its USD cap")

    metrics_by_pair: dict[tuple[str, str], dict[str, Any]] = {}
    for index, metric_record in enumerate(decision_metrics):
        if not isinstance(metric_record, dict):
            issues.append(f"decision metric {index} is not an object")
            continue

        ad_id = metric_record.get("ad_variant_id")
        scope_id = _scope_id(metric_record)
        if ad_id is None or scope_id is None:
            issues.append(f"decision metric {index} is missing its ad or scope")
            continue

        pair = (str(ad_id), scope_id)
        metrics_by_pair[pair] = metric_record

        primary = metric_record.get("primary")
        secondary = metric_record.get("secondary")
        for name, metric in (("primary", primary), ("secondary", secondary)):
            if not isinstance(metric, dict):
                issues.append(f"{name} metric for {pair} is missing or malformed")
                continue
            if not metric.get("name"):
                issues.append(f"{name} metric for {pair} has no name")
            if metric.get("status") not in _VALID_STATUSES:
                issues.append(f"{name} metric for {pair} has an invalid status")
            if "value" not in metric or "unit" not in metric:
                issues.append(f"{name} metric for {pair} needs value and unit fields")

        if isinstance(secondary_rule, dict) and isinstance(secondary, dict):
            expected_name = secondary_rule.get("name")
            expected_operator = secondary_rule.get("operator")
            expected_limit = _number(secondary_rule.get("limit"))

            if expected_name and secondary.get("name") != expected_name:
                issues.append(
                    f"secondary metric for {pair} does not match the client's metric"
                )

            if expected_operator not in _OPERATORS or expected_limit is None:
                issues.append("client secondary limit is missing or invalid")
            else:
                if secondary.get("operator") != expected_operator:
                    issues.append(
                        f"secondary operator for {pair} does not match the client rule"
                    )

                reported_limit = _number(secondary.get("limit"))
                if reported_limit is None or not math.isclose(
                    reported_limit,
                    expected_limit,
                    rel_tol=0.0,
                    abs_tol=1e-9,
                ):
                    issues.append(
                        f"secondary limit for {pair} does not match the client rule"
                    )

                measured = _number(secondary.get("value"))
                status = secondary.get("status")
                claimed = secondary.get("meets_limit")

                if status == "confirmed" and measured is not None:
                    computed = _within_limit(
                        measured,
                        expected_operator,
                        expected_limit,
                    )
                    if claimed is not computed:
                        issues.append(
                            f"secondary meets_limit for {pair} contradicts its value"
                        )
                elif claimed not in (None, False):
                    issues.append(
                        f"secondary meets_limit for uncertain {pair} "
                        "must not claim a pass"
                    )

    for pair in funded_pairs:
        record = metrics_by_pair.get(pair)
        if record is None:
            issues.append(f"funded ad/scope pair {pair} has no decision metrics")
            continue

        secondary = record.get("secondary")
        if not isinstance(secondary, dict) or secondary.get("meets_limit") is not True:
            issues.append(
                f"funded ad/scope pair {pair} has not demonstrated the secondary limit"
            )

    return {
        "case_id": case_id,
        "status": "pass" if not issues else "fail",
        "checks": issues
        or ["budget, eligibility, caps, and supplied secondary rule pass"],
        "allocated_budget_usd": round(allocated_total, 2),
        "unallocated_budget_usd": unallocated,
    }
