"""Build trusted per-request evaluator context from challenge datasets."""

from __future__ import annotations

import argparse
import csv
import json
import sqlite3
from collections import defaultdict
from pathlib import Path
from typing import Any


def _connect_read_only(path: Path) -> sqlite3.Connection:
    if not path.exists():
        raise FileNotFoundError(path)
    connection = sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)
    connection.row_factory = sqlite3.Row
    return connection


def build_contexts(
    requests_csv: str | Path, dataset_dir: str | Path
) -> list[dict[str, Any]]:
    """Normalize trusted budgets, eligible placements, and limits per request."""
    dataset = Path(dataset_dir)
    requests_path = Path(requests_csv)

    with requests_path.open("r", encoding="utf-8-sig", newline="") as file:
        requests = list(csv.DictReader(file))

    ads_db = _connect_read_only(dataset / "ads.sqlite")
    scopes_db = _connect_read_only(dataset / "case_scopes.sqlite")
    limits_db = _connect_read_only(dataset / "ad_limits.sqlite")
    try:
        campaign_ads: dict[str, list[str]] = defaultdict(list)
        for row in ads_db.execute(
            "SELECT ad_id, campaign_id FROM ads WHERE ad_source = 'campaign'"
        ):
            campaign_ads[str(row["campaign_id"])].append(str(row["ad_id"]))

        results: list[dict[str, Any]] = []
        for request in requests:
            case_id = str(request.get("case_id", "")).strip()
            campaign_id = str(request.get("campaign_id", "")).strip()
            if not case_id or not campaign_id:
                raise ValueError("Each marketing request needs case_id and campaign_id")

            try:
                budget = float(request["budget_usd"])
                secondary_limit = float(request["secondary_limit_pct"])
            except (KeyError, TypeError, ValueError) as error:
                raise ValueError(
                    f"Invalid budget or secondary limit for {case_id}"
                ) from error

            as_of = str(request.get("as_of", "")).strip()
            deadline = str(request.get("decision_deadline", "")).strip()
            if not as_of or not deadline:
                raise ValueError(f"Request {case_id} needs as_of and decision_deadline")

            scope_rows = scopes_db.execute(
                """SELECT scope_id, eligible, max_spend_usd
                   FROM case_scopes
                   WHERE case_id = ? AND eligible = 1""",
                (case_id,),
            ).fetchall()
            scope_ids = [str(row["scope_id"]) for row in scope_rows]
            scope_caps = {
                str(row["scope_id"]): float(row["max_spend_usd"])
                for row in scope_rows
                if row["max_spend_usd"] is not None
            }

            ad_ids = sorted(set(campaign_ads.get(campaign_id, [])))
            eligible_pairs = [
                [ad_id, scope_id] for ad_id in ad_ids for scope_id in scope_ids
            ]

            pair_caps: dict[tuple[str, str], dict[str, Any]] = {}
            for row in limits_db.execute(
                """SELECT limit_id, scope_id, ad_id, max_spend_usd,
                          remaining_capacity, effective_on, reported_on
                   FROM ad_limits
                   WHERE reported_on <= ? AND effective_on <= ?""",
                (as_of, deadline),
            ):
                key = (str(row["ad_id"]), str(row["scope_id"]))
                if key not in set(map(tuple, eligible_pairs)):
                    continue
                prior = pair_caps.get(key)
                rank = (
                    str(row["effective_on"]),
                    str(row["reported_on"]),
                    str(row["limit_id"]),
                )
                if prior is None or rank > prior["_rank"]:
                    pair_caps[key] = {
                        "_rank": rank,
                        "max_spend_usd": row["max_spend_usd"],
                        "remaining_capacity": row["remaining_capacity"],
                        "limit_id": str(row["limit_id"]),
                    }

            normalized_pair_caps = [
                {
                    "ad_variant_id": ad_id,
                    "scope_id": scope_id,
                    "max_spend_usd": cap["max_spend_usd"],
                    "remaining_capacity": cap["remaining_capacity"],
                    "limit_id": cap["limit_id"],
                }
                for (ad_id, scope_id), cap in sorted(pair_caps.items())
            ]

            results.append(
                {
                    "case_id": case_id,
                    "campaign_id": campaign_id,
                    "as_of": as_of,
                    "decision_deadline": deadline,
                    "budget_usd": budget,
                    "eligible_pairs": eligible_pairs,
                    "scope_caps_usd": scope_caps,
                    "pair_caps": normalized_pair_caps,
                    "secondary_rule": {
                        "name": request.get("secondary_metric", ""),
                        "operator": request.get("secondary_operator", ""),
                        "limit": secondary_limit,
                    },
                }
            )
        return results
    finally:
        ads_db.close()
        scopes_db.close()
        limits_db.close()


def main() -> None:
    parser = argparse.ArgumentParser(description="Build trusted evaluator contexts.")
    parser.add_argument("--requests", required=True, help="marketing_requests.csv")
    parser.add_argument("--dataset", required=True, help="Dataset directory")
    parser.add_argument("--output", required=True, help="Output JSONL path")
    args = parser.parse_args()

    contexts = build_contexts(args.requests, args.dataset)
    destination = Path(args.output)
    destination.parent.mkdir(parents=True, exist_ok=True)
    with destination.open("w", encoding="utf-8", newline="\n") as file:
        for context in contexts:
            file.write(json.dumps(context, separators=(",", ":")) + "\n")
    print(f"Wrote contexts for {len(contexts)} requests to {destination}")


if __name__ == "__main__":
    main()
