"""Checks that cited campaign evidence was retrieved and available in time."""

from __future__ import annotations

from datetime import date, datetime
from typing import Any, Iterable
import json


def _as_date(value: Any) -> date | None:
    """Parse YYYY-MM-DD or an ISO timestamp into a calendar date."""
    if not isinstance(value, str) or not value.strip():
        return None
    raw = value.strip()
    try:
        if len(raw) == 10:
            return date.fromisoformat(raw)
        return datetime.fromisoformat(raw.replace("Z", "+00:00")).date()
    except ValueError:
        return None


def _reference_id(item: dict[str, Any]) -> str | None:
    """Read the stable source identifier used by a citation object."""
    value = item.get("source_id")
    if value is None:
        return None
    return str(value).strip() or None


def check_evidence(
    case_id: str,
    request: dict[str, Any],
    evidence_refs: Iterable[dict[str, Any]],
    trace: dict[str, Any],
) -> dict[str, Any]:
    """Check citation-to-retrieval linkage and evidence cutoff metadata.

    Expected trace shape:
      {
        "case_id": "...",
        "retrieved_evidence": [
          {"source_id": "...", "available_at": "YYYY-MM-DD",
           "campaign_id": "..."}
        ]
      }

    This is an audit of the trace metadata, not an independent lookup against
    the source databases. That independent verification will be added after
    the supplied database schemas are available.
    """
    issues: list[str] = []

    if str(trace.get("case_id", "")) != str(case_id):
        issues.append("trace case_id does not match the evaluated case")

    retrieved = trace.get("retrieved_evidence")
    if not isinstance(retrieved, list):
        retrieved = []
        issues.append("trace has no retrieved_evidence list")

    retrieved_by_id: dict[str, dict[str, Any]] = {}
    for index, item in enumerate(retrieved):
        if not isinstance(item, dict):
            issues.append(f"retrieved_evidence[{index}] is not an object")
            continue

        source_id = item.get("source_id")
        if source_id is None or not str(source_id).strip():
            issues.append(f"retrieved_evidence[{index}] has no source_id")
            continue

        source_id = str(source_id).strip()
        retrieved_by_id[source_id] = item

        available_at = _as_date(item.get("available_at"))
        source_type = str(item.get("source_type", ""))
        date_required = source_type in {
            "get_performance",
            "get_completed_comparisons",
        }

        cutoff = _as_date(request.get("as_of"))
        if available_at is None and date_required:
            issues.append(f"source {source_id} has missing or invalid available_at")
        elif available_at is not None:
            if cutoff is None:
                issues.append("request has missing or invalid as_of cutoff")
            elif available_at > cutoff:
                issues.append(f"source {source_id} became available after as_of")

        expected_campaign = request.get("campaign_id")
        actual_campaign = item.get("campaign_id")
        if (
            expected_campaign is not None
            and actual_campaign is not None
            and str(actual_campaign) != str(expected_campaign)
        ):
            issues.append(f"source {source_id} belongs to a different campaign")

    empty_result_ids: set[str] = set()
    tool_calls = trace.get("tool_calls")
    if isinstance(tool_calls, list):
        for call in tool_calls:
            if (
                not isinstance(call, dict)
                or call.get("tool") != "get_completed_comparisons"
            ):
                continue
            try:
                observation = json.loads(call.get("observation", ""))
            except (json.JSONDecodeError, TypeError):
                continue
            if observation == []:
                empty_result_ids.add("get_completed_comparisons")

    cited_ids: set[str] = set()
    for index, ref in enumerate(evidence_refs):
        if not isinstance(ref, dict):
            issues.append(f"evidence reference {index} is not an object")
            continue
        source_id = _reference_id(ref)
        if source_id is None:
            issues.append(f"evidence reference {index} has no source_id")
            continue
        cited_ids.add(source_id)

    unretrieved = sorted(cited_ids - set(retrieved_by_id) - empty_result_ids)
    if unretrieved:
        issues.append(f"cited sources absent from retrieval trace: {unretrieved}")

    return {
        "case_id": case_id,
        "status": "pass" if not issues else "fail",
        "checks": issues
        or ["cited sources appear in retrieval trace and meet cutoff metadata"],
        "retrieved_source_count": len(retrieved_by_id),
        "cited_source_count": len(cited_ids),
    }
