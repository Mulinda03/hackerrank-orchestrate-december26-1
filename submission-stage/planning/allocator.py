"""Allocate a campaign budget across ranked, evidence-supported placements."""

from __future__ import annotations

from decimal import Decimal, InvalidOperation, ROUND_FLOOR
from typing import Any, Iterable


_CENT = Decimal("0.01")


def _money(value: Any, field: str) -> Decimal:
    try:
        amount = Decimal(str(value)).quantize(_CENT, rounding=ROUND_FLOOR)
    except (InvalidOperation, ValueError):
        raise ValueError(f"{field} must be a finite dollar amount") from None
    if not amount.is_finite() or amount < 0:
        raise ValueError(f"{field} must be a nonnegative dollar amount")
    return amount


def _candidate_pair(candidate: dict[str, Any]) -> tuple[str, str]:
    ad_id = candidate.get("ad_variant_id")
    scope = candidate.get("scope")
    scope_id = (
        scope.get("scope_id") if isinstance(scope, dict) else candidate.get("scope_id")
    )
    if not ad_id or not scope_id:
        raise ValueError("Each candidate needs ad_variant_id and scope_id")
    return str(ad_id), str(scope_id)


def allocate_budget(
    budget_usd: Any,
    candidates: Iterable[dict[str, Any]],
    *,
    scope_caps_usd: dict[str, Any] | None = None,
    ad_caps_usd: dict[str, Any] | None = None,
    pair_caps_usd: dict[tuple[str, str], Any] | None = None,
) -> dict[str, Any]:
    """Allocate dollars by caller-supplied priority, respecting caps.

    Candidate fields:
      ad_variant_id, scope (with scope_id), priority, max_spend_usd
      Optional fields: min_allocation_usd, eligible, supported,
      secondary_meets_limit.

    Higher priority ranks first. The caller must rank candidates for the
    client's primary objective. This function does not infer performance or
    convert fulfillment-unit capacity into dollars.
    """
    budget = _money(budget_usd, "budget_usd")
    scope_remaining = {
        str(key): _money(value, f"scope cap {key}")
        for key, value in (scope_caps_usd or {}).items()
    }
    ad_remaining = {
        str(key): _money(value, f"ad cap {key}")
        for key, value in (ad_caps_usd or {}).items()
    }
    pair_remaining = {
        (str(key[0]), str(key[1])): _money(value, f"ad/scope cap {key}")
        for key, value in (pair_caps_usd or {}).items()
    }

    prepared: list[tuple[Decimal, str, str, Decimal, Decimal]] = []
    seen_pairs: set[tuple[str, str]] = set()
    for index, candidate in enumerate(candidates):
        if not isinstance(candidate, dict):
            raise ValueError(f"candidate {index} must be an object")
        if candidate.get("eligible", True) is not True:
            continue
        if candidate.get("supported", True) is not True:
            continue
        if candidate.get("secondary_meets_limit") is not True:
            continue

        ad_id, scope_id = _candidate_pair(candidate)
        pair = (ad_id, scope_id)
        if pair in seen_pairs:
            raise ValueError(f"duplicate candidate for ad/scope pair {pair}")
        seen_pairs.add(pair)

        try:
            priority = Decimal(str(candidate.get("priority")))
        except (InvalidOperation, ValueError):
            raise ValueError(f"candidate {pair} needs a numeric priority") from None
        if not priority.is_finite():
            raise ValueError(f"candidate {pair} priority must be finite")
        if candidate.get("max_spend_usd") is None:
            raise ValueError(
                f"candidate {pair} needs an evidence-supported max_spend_usd"
            )

        max_spend = _money(
            candidate["max_spend_usd"], f"candidate {pair} max_spend_usd"
        )
        min_spend = _money(
            candidate.get("min_allocation_usd", 0),
            f"candidate {pair} min_allocation_usd",
        )
        prepared.append((priority, ad_id, scope_id, max_spend, min_spend))

    # Stable deterministic tie break when priorities are equal.
    prepared.sort(key=lambda item: (-item[0], item[1], item[2]))

    remaining = budget
    allocations: list[dict[str, Any]] = []
    for _, ad_id, scope_id, candidate_cap, min_spend in prepared:
        if remaining <= 0:
            break
        pair = (ad_id, scope_id)
        caps = [candidate_cap]
        if scope_id in scope_remaining:
            caps.append(scope_remaining[scope_id])
        if ad_id in ad_remaining:
            caps.append(ad_remaining[ad_id])
        if pair in pair_remaining:
            caps.append(pair_remaining[pair])
        amount = min([remaining, *caps])

        if amount <= 0 or amount < min_spend:
            continue
        amount = amount.quantize(_CENT, rounding=ROUND_FLOOR)
        if amount <= 0:
            continue

        allocations.append(
            {
                "ad_variant_id": ad_id,
                "scope": {"scope_id": scope_id},
                "allocation_usd": float(amount),
            }
        )
        remaining -= amount
        if scope_id in scope_remaining:
            scope_remaining[scope_id] -= amount
        if ad_id in ad_remaining:
            ad_remaining[ad_id] -= amount
        if pair in pair_remaining:
            pair_remaining[pair] -= amount

    return {
        "allocations": allocations,
        "unallocated_budget_usd": float(remaining),
    }
