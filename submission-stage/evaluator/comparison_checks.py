"""Structural and citation checks for completed or proposed comparisons."""

from __future__ import annotations

from typing import Any, Iterable


def _strings(value: Any) -> bool:
    return isinstance(value, list) and all(
        isinstance(item, str) and item.strip() for item in value
    )


def check_comparisons(
    case_id: str,
    comparisons: Iterable[dict[str, Any]],
    evidence_refs: Iterable[dict[str, Any]],
    trace: dict[str, Any],
) -> dict[str, Any]:
    """Check comparison shape, required reasoning fields, and completed-test citations.

    The output fields follow dataset/output_json.md:
    status, comparison_id, arms, varied, held_fixed, finding or decision_rule.
    This check does not establish that numeric findings are correct; that requires
    independently recomputing arm results from the supplied reports.
    """
    issues: list[str] = []
    comparisons = list(comparisons)
    evidence_refs = list(evidence_refs)

    retrieved = trace.get("retrieved_evidence", [])
    retrieved_ids = {
        str(item["source_id"])
        for item in retrieved
        if isinstance(item, dict) and item.get("source_id") is not None
    }
    cited_ids = {
        str(item["source_id"])
        for item in evidence_refs
        if isinstance(item, dict) and item.get("source_id") is not None
    }

    for index, comparison in enumerate(comparisons):
        if not isinstance(comparison, dict):
            issues.append(f"comparison {index} is not an object")
            continue

        status = comparison.get("status")
        comparison_id = comparison.get("comparison_id")
        arms = comparison.get("arms")
        varied = comparison.get("varied")
        held_fixed = comparison.get("held_fixed")

        if status not in {"analyzed", "proposed"}:
            issues.append(f"comparison {index} has invalid status")
            continue
        if not _strings(arms) or len(arms) < 2:
            issues.append(f"comparison {index} must identify at least two arms")
        if not _strings(varied) or not varied:
            issues.append(f"comparison {index} must state what varied")
        if not _strings(held_fixed) or not held_fixed:
            issues.append(f"comparison {index} must state what was held fixed")

        if status == "analyzed":
            if not isinstance(comparison_id, str) or not comparison_id.strip():
                issues.append(f"analyzed comparison {index} needs a comparison_id")
            else:
                if comparison_id not in cited_ids:
                    issues.append(f"analyzed comparison {comparison_id} is not cited")
                if comparison_id not in retrieved_ids:
                    issues.append(
                        f"analyzed comparison {comparison_id} is absent from retrieval trace"
                    )
            finding = comparison.get("finding")
            if not isinstance(finding, str) or not finding.strip():
                issues.append(f"analyzed comparison {index} needs a finding")

        if status == "proposed":
            if comparison_id is not None:
                issues.append(
                    f"proposed comparison {index} must have a null comparison_id"
                )
            decision_rule = comparison.get("decision_rule")
            if not isinstance(decision_rule, str) or not decision_rule.strip():
                issues.append(f"proposed comparison {index} needs a decision_rule")

    return {
        "case_id": case_id,
        "status": "pass" if not issues else "fail",
        "checks": issues or ["comparison structure and required citations are present"],
        "comparison_count": len(comparisons),
    }
