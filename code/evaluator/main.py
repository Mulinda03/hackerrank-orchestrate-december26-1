"""Command-line entry point for the campaign evaluator.

The context JSONL is evaluator-side data normalized from trusted request, scope,
and ad-limit sources. Do not populate it from the agent's own claims.
"""

from __future__ import annotations

import argparse
import csv
import json
from pathlib import Path
from typing import Any

from .comparison_checks import check_comparisons
from .decision_checks import check_decision
from .evidence_check import build_source_catalog, check_evidence
from .output_checks import JSON_COLUMNS, check_output
from .report import write_evaluation_report
from .usage import write_usage_report


def _read_jsonl(path: Path) -> dict[str, dict[str, Any]]:
    records: dict[str, dict[str, Any]] = {}
    with path.open("r", encoding="utf-8") as file:
        for line_number, line in enumerate(file, start=1):
            if not line.strip():
                continue
            record = json.loads(line)
            if not isinstance(record, dict) or not record.get("case_id"):
                raise ValueError(f"{path}:{line_number} must be an object with case_id")
            case_id = str(record["case_id"])
            if case_id in records:
                raise ValueError(f"{path}:{line_number} duplicates case_id {case_id}")
            records[case_id] = record
    return records


def _read_csv(path: Path) -> tuple[list[dict[str, str]], dict[str, dict[str, str]]]:
    with path.open("r", encoding="utf-8-sig", newline="") as file:
        rows = list(csv.DictReader(file))
    by_id: dict[str, dict[str, str]] = {}
    for row in rows:
        case_id = (row.get("case_id") or "").strip()
        if case_id and case_id not in by_id:
            by_id[case_id] = row
    return rows, by_id


def _read_output(path: Path) -> dict[str, dict[str, Any]]:
    with path.open("r", encoding="utf-8-sig", newline="") as file:
        rows = list(csv.DictReader(file))
    output: dict[str, dict[str, Any]] = {}
    for row in rows:
        case_id = (row.get("case_id") or "").strip()
        if not case_id or case_id in output:
            continue
        parsed = dict(row)
        for column in JSON_COLUMNS:
            try:
                value = json.loads(row.get(column, ""))
            except (json.JSONDecodeError, TypeError):
                value = []
            parsed[column] = value if isinstance(value, list) else []
        try:
            parsed["unallocated_budget_usd"] = float(
                row.get("unallocated_budget_usd", "")
            )
        except (TypeError, ValueError):
            parsed["unallocated_budget_usd"] = None
        output[case_id] = parsed
    return output


def _load_usage(path: Path) -> list[dict[str, Any]]:
    # A usage file can contain multiple calls per request, so it must not use
    # _read_jsonl's one-record-per-case rule.
    usage: list[dict[str, Any]] = []
    with path.open("r", encoding="utf-8") as file:
        for line_number, line in enumerate(file, start=1):
            if not line.strip():
                continue
            record = json.loads(line)
            if not isinstance(record, dict):
                raise ValueError(f"{path}:{line_number} must contain JSON objects")
            usage.append(record)
    return usage


def run(args: argparse.Namespace) -> dict[str, int]:
    requests_path = Path(args.requests)
    output_path = Path(args.output)
    traces_path = Path(args.traces)
    contexts_path = Path(args.contexts)

    requests, requests_by_id = _read_csv(requests_path)
    case_ids = [(row.get("case_id") or "").strip() for row in requests]
    case_ids = [case_id for case_id in case_ids if case_id]
    outputs = _read_output(output_path)
    traces = _read_jsonl(traces_path)
    contexts = _read_jsonl(contexts_path)
    source_catalog = build_source_catalog(args.dataset)

    output_results = check_output(requests_path, output_path)
    output_by_id = {
        str(item["case_id"]): item
        for item in output_results
        if item.get("case_id") is not None
    }

    evidence_results: list[dict[str, Any]] = []
    comparison_results: list[dict[str, Any]] = []
    decision_results: list[dict[str, Any]] = []

    for case_id in case_ids:
        request = requests_by_id.get(case_id, {})
        plan = outputs.get(case_id)
        trace = traces.get(case_id)
        context = contexts.get(case_id)

        if trace is not None:
            evidence_refs = plan.get("evidence_refs_json", []) if plan else []
            evidence_results.append(
                check_evidence(case_id, request, evidence_refs, trace, source_catalog)
            )
            comparisons = plan.get("comparisons_json", []) if plan else []
            comparison_results.append(
                check_comparisons(case_id, comparisons, evidence_refs, trace)
            )

        if plan is not None and context is not None:
            eligible_pairs = [
                (str(pair[0]), str(pair[1]))
                for pair in context.get("eligible_pairs", [])
                if isinstance(pair, list) and len(pair) == 2
            ]
            pair_caps = {
                (str(item["ad_variant_id"]), str(item["scope_id"])): float(
                    item["max_spend_usd"]
                )
                for item in context.get("pair_caps", [])
                if isinstance(item, dict) and item.get("max_spend_usd") is not None
            }
            decision_results.append(
                check_decision(
                    case_id=case_id,
                    budget_usd=context.get("budget_usd"),
                    unallocated_budget_usd=plan.get("unallocated_budget_usd"),
                    allocations=plan.get("allocations_json", []),
                    decision_metrics=plan.get("decision_metrics_json", []),
                    eligible_pairs=eligible_pairs,
                    secondary_rule=context.get("secondary_rule"),
                    ad_caps_usd=context.get("ad_caps_usd"),
                    scope_caps_usd=context.get("scope_caps_usd"),
                    pair_caps_usd=pair_caps,
                )
            )

    report_path = Path(args.evaluation_report)
    counts = write_evaluation_report(
        report_path,
        case_ids,
        {
            "output_contract": output_by_id.values(),
            "evidence": evidence_results,
            "comparisons": comparison_results,
            "decision": decision_results,
        },
    )

    if args.usage_jsonl:
        rates = {}
        if args.pricing_json:
            rates = json.loads(Path(args.pricing_json).read_text(encoding="utf-8"))
        usage_records = _load_usage(Path(args.usage_jsonl))
        write_usage_report(
            usage_records,
            request_count=len(case_ids),
            report_path=args.usage_report,
            rates_per_million_tokens=rates,
        )

    return counts


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Evaluate campaign plans.")
    parser.add_argument(
        "--requests", required=True, help="Scored marketing_requests.csv"
    )
    parser.add_argument("--output", required=True, help="Generated output.csv")
    parser.add_argument("--traces", required=True, help="Agent retrieval traces JSONL")
    parser.add_argument("--dataset", required=True, help="Challenge dataset directory")
    parser.add_argument(
        "--contexts",
        required=True,
        help="Evaluator-side trusted context JSONL (one record per case)",
    )
    parser.add_argument(
        "--evaluation-report",
        default="evaluation/evaluation.md",
        help="Path for the per-case verdict report",
    )
    parser.add_argument("--usage-jsonl", help="Per-call token usage JSONL")
    parser.add_argument(
        "--pricing-json",
        help="JSON mapping model names to input/output USD rates per million tokens",
    )
    parser.add_argument(
        "--usage-report",
        default="evaluation/usage_report.md",
        help="Path for the token usage report",
    )
    return parser


def main() -> None:
    args = build_parser().parse_args()
    counts = run(args)
    print(
        f"Evaluation complete: {counts['PASS']} PASS, "
        f"{counts['FAIL']} FAIL, {counts['INCOMPLETE']} INCOMPLETE"
    )


if __name__ == "__main__":
    main()
