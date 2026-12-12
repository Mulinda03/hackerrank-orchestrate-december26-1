"""Run the campaign agent across scored requests and write submission artifacts."""

from __future__ import annotations

import argparse
import csv
import json
from pathlib import Path
import sys
from typing import Any, Iterable


PROJECT_ROOT = Path(__file__).resolve().parent.parent
CODE_DIR = Path(__file__).resolve().parent
if str(CODE_DIR) not in sys.path:
    sys.path.insert(0, str(CODE_DIR))

try:
    from dotenv import load_dotenv
except ImportError as error:
    raise RuntimeError("Install requirements from code/requirements.txt") from error

load_dotenv(PROJECT_ROOT / ".env")

from agent import CampaignAgent
from planning.output import write_output_csv


def _read_requests(path: Path) -> list[dict[str, str]]:
    with path.open("r", encoding="utf-8-sig", newline="") as file:
        rows = list(csv.DictReader(file))
    if not rows:
        raise ValueError(f"No requests found in {path}")
    if any(not row.get("case_id") for row in rows):
        raise ValueError("Every request row must include case_id")
    case_ids = [row["case_id"] for row in rows]
    if len(set(case_ids)) != len(case_ids):
        raise ValueError("Request file contains duplicate case_id values")
    return rows


def _append_jsonl(path: Path, records: Iterable[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8", newline="\n") as file:
        for record in records:
            file.write(json.dumps(record, ensure_ascii=False, allow_nan=False) + "\n")
        file.flush()


def run(args: argparse.Namespace) -> int:
    dataset_dir = Path(args.dataset)
    requests_path = Path(args.requests)
    output_path = Path(args.output)
    trace_path = Path(args.traces)
    usage_path = Path(args.usage)

    requests = _read_requests(requests_path)
    if not dataset_dir.is_dir():
        raise FileNotFoundError(f"Dataset directory not found: {dataset_dir}")

    # Start fresh for each run so traces and usage match the output they produce.
    trace_path.parent.mkdir(parents=True, exist_ok=True)
    usage_path.parent.mkdir(parents=True, exist_ok=True)
    trace_path.write_text("", encoding="utf-8")
    usage_path.write_text("", encoding="utf-8")

    campaign_agent = CampaignAgent(
        dataset_dir=dataset_dir,
        model=args.model,
        max_iterations=args.max_iterations,
    )
    plans: list[dict[str, Any]] = []
    usage_cursor = 0

    for index, request in enumerate(requests, start=1):
        case_id = request["case_id"]
        print(f"[{index}/{len(requests)}] Planning {case_id}")
        try:
            plan = campaign_agent.plan_case(request)
        except Exception as error:
            raise RuntimeError(
                f"Agent failed on {case_id}; output.csv was not written. "
                f"Partial traces/usage are available for debugging."
            ) from error

        plans.append(plan)
        trace_record = campaign_agent.trace_records[-1]
        trace_record["plan"] = plan
        _append_jsonl(trace_path, [trace_record])

        new_usage = campaign_agent.usage_records[usage_cursor:]
        _append_jsonl(usage_path, new_usage)
        usage_cursor = len(campaign_agent.usage_records)

    count = write_output_csv(requests, plans, output_path)
    print(f"Wrote {count} campaign plans to {output_path}")
    print(f"Agent traces: {trace_path}")
    print(f"Token usage: {usage_path}")
    return count


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Generate campaign plans.")
    parser.add_argument(
        "--dataset",
        default=str(PROJECT_ROOT / "dataset"),
        help="Challenge dataset directory",
    )
    parser.add_argument(
        "--requests",
        default=str(PROJECT_ROOT / "dataset" / "marketing_requests.csv"),
        help="Request CSV to process",
    )
    parser.add_argument(
        "--output",
        default=str(PROJECT_ROOT / "output.csv"),
        help="Path for the generated campaign plan CSV",
    )
    parser.add_argument(
        "--traces",
        default=str(CODE_DIR / "traces" / "scored_run.jsonl"),
        help="Path for per-case tool and evidence traces",
    )
    parser.add_argument(
        "--usage",
        default=str(CODE_DIR / "traces" / "model_usage.jsonl"),
        help="Path for per-call token usage records",
    )
    parser.add_argument(
        "--model",
        default=None,
        help="Anthropic model ID; defaults to ANTHROPIC_MODEL from the environment",
    )
    parser.add_argument("--max-iterations", type=int, default=8)
    return parser


def main() -> None:
    args = build_parser().parse_args()
    run(args)


if __name__ == "__main__":
    main()
