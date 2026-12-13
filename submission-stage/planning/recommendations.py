"""Build structured creative and comparison recommendations."""

from __future__ import annotations

from datetime import date
import math
from typing import Any, Iterable


def _required_text(value: Any, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field} must be a nonempty string")
    return value.strip()


def _text_list(values: Iterable[str], field: str) -> list[str]:
    result = list(values)
    if not result or any(
        not isinstance(item, str) or not item.strip() for item in result
    ):
        raise ValueError(f"{field} must be a nonempty list of strings")
    return [item.strip() for item in result]


def creative_recommendation(
    *,
    ad_variant_id: str | None,
    element: str,
    proposed_change: str,
    evidence_source_id: str,
    evidence_detail: str,
    reference: str | None = None,
) -> tuple[dict[str, Any], dict[str, str]]:
    """Return a creative recommendation and its required evidence reference.

    Use a precise timestamp, image detail, or copy excerpt in reference when it
    changes the recommendation. For a new creative idea, ad_variant_id is None.
    """
    if ad_variant_id is not None:
        ad_variant_id = _required_text(ad_variant_id, "ad_variant_id")
    recommendation: dict[str, Any] = {
        "ad_variant_id": ad_variant_id,
        "element": _required_text(element, "element"),
        "proposed_change": _required_text(proposed_change, "proposed_change"),
    }
    if reference is not None:
        recommendation["reference"] = _required_text(reference, "reference")
    evidence_ref = {
        "source_id": _required_text(evidence_source_id, "evidence_source_id"),
        "detail": _required_text(evidence_detail, "evidence_detail"),
    }
    return recommendation, evidence_ref


def analyzed_comparison(
    *,
    comparison_id: str,
    arms: Iterable[str],
    varied: Iterable[str],
    held_fixed: Iterable[str],
    finding: str,
) -> dict[str, Any]:
    """Shape a completed comparison whose findings are supplied by analysis."""
    arm_list = _text_list(arms, "arms")
    if len(arm_list) < 2:
        raise ValueError("A comparison needs at least two arms")
    return {
        "status": "analyzed",
        "comparison_id": _required_text(comparison_id, "comparison_id"),
        "arms": arm_list,
        "varied": _text_list(varied, "varied"),
        "held_fixed": _text_list(held_fixed, "held_fixed"),
        "finding": _required_text(finding, "finding"),
    }


def proposed_comparison(
    *,
    arms: Iterable[str],
    varied: Iterable[str],
    held_fixed: Iterable[str],
    decision_rule: str,
    arm_costs_usd: Iterable[float] | None = None,
    one_time_fees_usd: float = 0.0,
    available_for_test_usd: float | None = None,
    result_ready_date: str | None = None,
    result_deadline: str | None = None,
) -> dict[str, Any]:
    """Shape a proposed test and calculate cost/deadline feasibility if supplied.

    Pass both arm costs and any fees when the request provides test pricing.
    Pass both dates when the request specifies when the result is needed.
    """
    arm_list = _text_list(arms, "arms")
    if len(arm_list) < 2:
        raise ValueError("A proposed comparison needs at least two arms")
    result: dict[str, Any] = {
        "status": "proposed",
        "comparison_id": None,
        "arms": arm_list,
        "varied": _text_list(varied, "varied"),
        "held_fixed": _text_list(held_fixed, "held_fixed"),
        "decision_rule": _required_text(decision_rule, "decision_rule"),
    }

    if arm_costs_usd is not None:
        costs = [float(value) for value in arm_costs_usd]
        fees = float(one_time_fees_usd)
        if not costs or any(not math.isfinite(value) or value < 0 for value in costs):
            raise ValueError("arm_costs_usd must contain nonnegative finite values")
        if not math.isfinite(fees) or fees < 0:
            raise ValueError("one_time_fees_usd must be a nonnegative finite value")
        if len(costs) != len(result["arms"]):
            raise ValueError("Provide one arm cost for each proposed arm")
        if available_for_test_usd is None:
            raise ValueError(
                "available_for_test_usd is required when prices are supplied"
            )
        available = float(available_for_test_usd)
        if not math.isfinite(available) or available < 0:
            raise ValueError("available_for_test_usd must be nonnegative and finite")
        estimated = sum(costs) + fees
        result.update(
            {
                "estimated_cost_usd": round(estimated, 2),
                "available_for_test_usd": round(available, 2),
                "fits_budget": estimated <= available + 0.005,
            }
        )

    if result_ready_date is not None or result_deadline is not None:
        if result_ready_date is None or result_deadline is None:
            raise ValueError("Provide both result_ready_date and result_deadline")
        try:
            ready = date.fromisoformat(result_ready_date)
            deadline = date.fromisoformat(result_deadline)
        except ValueError as error:
            raise ValueError("Test dates must use YYYY-MM-DD") from error
        result["fits_deadline"] = ready <= deadline

    return result
