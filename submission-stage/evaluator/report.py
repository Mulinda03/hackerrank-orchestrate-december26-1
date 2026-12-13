"""Write per-case evaluator verdicts to evaluation/evaluation.md."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Iterable


def write_evaluation_report(
    report_path: str | Path,
    case_ids: Iterable[str],
    checks_by_name: dict[str, Iterable[dict[str, Any]]],
) -> dict[str, int]:
    """Combine check results and write exactly one verdict section per case.

    Each result object should contain case_id, status, and checks. A missing
    result for any named check is reported as INCOMPLETE rather than silently
    passing the case.
    """
    ordered_case_ids = [str(case_id) for case_id in case_ids]
    indexed: dict[str, dict[str, dict[str, Any]]] = {}

    for check_name, results in checks_by_name.items():
        for result in results:
            case_id = result.get("case_id")
            if case_id is None:
                continue
            indexed.setdefault(str(case_id), {})[check_name] = result

    counts = {"PASS": 0, "FAIL": 0, "INCOMPLETE": 0}
    lines = [
        "# Campaign Agent Evaluation",
        "",
        f"Cases evaluated: {len(ordered_case_ids)}",
        "",
        "Each case has one combined verdict across the checks supplied to this report.",
        "INCOMPLETE means at least one named check did not return a result for the case.",
        "",
    ]

    for case_id in ordered_case_ids:
        results_for_case = indexed.get(case_id, {})
        missing = sorted(set(checks_by_name) - set(results_for_case))
        statuses = [
            str(result.get("status", "fail")).lower()
            for result in results_for_case.values()
        ]

        if missing:
            verdict = "INCOMPLETE"
        elif any(status != "pass" for status in statuses):
            verdict = "FAIL"
        else:
            verdict = "PASS"
        counts[verdict] += 1

        lines.extend([f"## {case_id}: {verdict}", ""])
        for check_name in checks_by_name:
            result = results_for_case.get(check_name)
            if result is None:
                lines.append(f"- **{check_name}:** NOT RUN")
                continue
            status = str(result.get("status", "fail")).upper()
            details = result.get("checks", [])
            if isinstance(details, list):
                detail_text = "; ".join(str(detail) for detail in details)
            else:
                detail_text = str(details)
            lines.append(f"- **{check_name}: {status}** — {detail_text}")
        lines.append("")

    lines.extend(
        [
            "## Summary",
            "",
            f"- PASS: {counts['PASS']}",
            f"- FAIL: {counts['FAIL']}",
            f"- INCOMPLETE: {counts['INCOMPLETE']}",
            "",
        ]
    )

    destination = Path(report_path)
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text("\n".join(lines), encoding="utf-8")
    return counts
