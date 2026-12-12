"""Metric calculations and output shaping for campaign decisions."""

from __future__ import annotations

import math
from typing import Any


STATUSES = {"confirmed", "pending", "unavailable", "partial_window", "projected"}
OPERATORS = {"<=", "<", ">=", ">", "=="}


def _finite_number(value: Any) -> float | None:
    if isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def ratio_metric(
    name: str,
    numerator: Any,
    denominator: Any,
    *,
    unit: str,
    status: str = "confirmed",
    multiplier: float = 1.0,
) -> dict[str, Any]:
    """Calculate a ratio, returning unavailable when its denominator is zero."""
    if status not in STATUSES:
        raise ValueError(f"Unsupported metric status: {status}")
    top = _finite_number(numerator)
    bottom = _finite_number(denominator)
    scale = _finite_number(multiplier)
    if top is None or bottom is None or scale is None:
        raise ValueError("Metric counts and multiplier must be finite numbers")
    if bottom <= 0:
        return {"name": name, "value": None, "unit": unit, "status": "unavailable"}
    return {
        "name": name,
        "value": top / bottom * scale,
        "unit": unit,
        "status": status,
    }


def cost_per_outcome(
    spend_usd: Any,
    qualifying_outcomes: Any,
    *,
    status: str = "confirmed",
) -> dict[str, Any]:
    """Calculate spend per qualifying outcome; zero outcomes are unavailable."""
    return ratio_metric(
        "cost_per_outcome",
        spend_usd,
        qualifying_outcomes,
        unit="USD",
        status=status,
    )


def compare_to_limit(
    metric: dict[str, Any],
    *,
    operator: str,
    limit: Any,
) -> bool | None:
    """Return True/False only for a confirmed numeric metric and valid rule."""
    if operator not in OPERATORS:
        raise ValueError(f"Unsupported limit operator: {operator}")
    threshold = _finite_number(limit)
    value = _finite_number(metric.get("value"))
    if threshold is None or value is None or metric.get("status") != "confirmed":
        return None
    if operator == "<=":
        return value <= threshold
    if operator == "<":
        return value < threshold
    if operator == ">=":
        return value >= threshold
    if operator == ">":
        return value > threshold
    return math.isclose(value, threshold, rel_tol=0.0, abs_tol=1e-9)


def secondary_metric(
    name: str,
    value: Any,
    *,
    unit: str,
    status: str,
    operator: str,
    limit: Any,
) -> dict[str, Any]:
    """Build the challenge's secondary metric object with a calculated limit check."""
    if status not in STATUSES:
        raise ValueError(f"Unsupported metric status: {status}")
    if operator not in OPERATORS:
        raise ValueError(f"Unsupported limit operator: {operator}")
    numeric = _finite_number(value)
    if value is not None and numeric is None:
        raise ValueError("Secondary metric value must be numeric or None")
    threshold = _finite_number(limit)
    if threshold is None:
        raise ValueError("Secondary metric limit must be numeric")

    metric = {
        "name": name,
        "value": numeric,
        "unit": unit,
        "status": status,
        "operator": operator,
        "limit": threshold,
    }
    metric["meets_limit"] = compare_to_limit(metric, operator=operator, limit=threshold)
    return metric


def decision_metric_record(
    ad_variant_id: str,
    scope_id: str,
    primary: dict[str, Any],
    secondary: dict[str, Any],
) -> dict[str, Any]:
    """Shape primary and secondary metrics for decision_metrics_json."""
    if not ad_variant_id or not scope_id:
        raise ValueError("ad_variant_id and scope_id are required")
    return {
        "ad_variant_id": ad_variant_id,
        "scope": {"scope_id": scope_id},
        "primary": primary,
        "secondary": secondary,
    }
