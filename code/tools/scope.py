"""Retrieve request-specific eligible scopes and optional peer scopes."""

from __future__ import annotations

from pathlib import Path
import sqlite3
from typing import Any


_SCOPE_COLUMNS = (
    "scope_id",
    "case_id",
    "country",
    "region",
    "audience",
    "platform",
    "channel",
    "device",
    "os",
    "language",
    "age_band",
    "eligible",
    "max_spend_usd",
)


def _default_dataset_dir() -> Path:
    return Path(__file__).resolve().parents[2] / "dataset"


def get_case_scopes(
    case_id: str,
    dataset_dir: str | Path | None = None,
    *,
    include_peer_scopes: bool = False,
) -> dict[str, Any]:
    """Return the scopes attached to a case and optionally global peer scopes.

    Peer scopes have case_id NULL in the source table and are returned separately.
    Their rows do not imply eligibility for the current client.
    """
    if not isinstance(case_id, str) or not case_id.strip():
        raise ValueError("case_id must be a nonempty string")

    root = Path(dataset_dir) if dataset_dir is not None else _default_dataset_dir()
    database = root / "case_scopes.sqlite"
    if not database.is_file():
        raise FileNotFoundError(f"Scope database not found: {database}")

    connection = sqlite3.connect(database.resolve().as_uri() + "?mode=ro", uri=True)
    connection.row_factory = sqlite3.Row
    projection = ", ".join(f'"{column}"' for column in _SCOPE_COLUMNS)
    try:
        client_rows = connection.execute(
            f"SELECT {projection} FROM case_scopes WHERE case_id = ? ORDER BY scope_id",
            (case_id.strip(),),
        ).fetchall()
        if not client_rows:
            raise KeyError(f"No scope records found for case_id {case_id}")

        peer_rows = []
        if include_peer_scopes:
            peer_rows = connection.execute(
                f"SELECT {projection} FROM case_scopes WHERE case_id IS NULL ORDER BY scope_id"
            ).fetchall()
    finally:
        connection.close()

    client_scopes = [dict(row) for row in client_rows]
    peer_scopes = [dict(row) for row in peer_rows]
    return {
        "case_id": case_id,
        "client_scopes": client_scopes,
        "peer_scopes": peer_scopes,
        "eligible_scope_ids": [
            scope["scope_id"] for scope in client_scopes if scope["eligible"] == 1
        ],
        "source_ids": [scope["scope_id"] for scope in client_scopes],
    }


def get_pair_spend_limits(
    campaign_id: str,
    scope_ids: list[str],
    as_of: str,
    decision_deadline: str,
    dataset_dir: str | Path,
) -> list[dict[str, Any]]:
    """Return the latest reported spend limit for each campaign ad/scope pair."""
    root = Path(dataset_dir)
    ads_path = root / "ads.sqlite"
    limits_path = root / "ad_limits.sqlite"

    if not ads_path.is_file():
        raise FileNotFoundError(f"Ads database not found: {ads_path}")
    if not limits_path.is_file():
        raise FileNotFoundError(f"Ad limits database not found: {limits_path}")

    normalized_scopes = {str(scope_id) for scope_id in scope_ids}
    if not normalized_scopes:
        return []

    ads_db = sqlite3.connect(ads_path.resolve().as_uri() + "?mode=ro", uri=True)
    limits_db = sqlite3.connect(limits_path.resolve().as_uri() + "?mode=ro", uri=True)
    ads_db.row_factory = sqlite3.Row
    limits_db.row_factory = sqlite3.Row

    try:
        campaign_ads = {
            str(row["ad_id"])
            for row in ads_db.execute(
                """
                SELECT ad_id
                FROM ads
                WHERE campaign_id = ? AND ad_source = 'campaign'
                """,
                (campaign_id,),
            )
        }

        eligible_pairs = {
            (ad_id, scope_id)
            for ad_id in campaign_ads
            for scope_id in normalized_scopes
        }

        latest: dict[
            tuple[str, str],
            tuple[tuple[str, str, str], dict[str, Any]],
        ] = {}

        rows = limits_db.execute(
            """
            SELECT limit_id, ad_id, scope_id, max_spend_usd,
                   remaining_capacity, effective_on, reported_on, reason
            FROM ad_limits
            WHERE reported_on <= ? AND effective_on <= ?
            """,
            (as_of, decision_deadline),
        )

        for row in rows:
            ad_id = str(row["ad_id"])
            scope_id = str(row["scope_id"])
            pair = (ad_id, scope_id)

            if pair not in eligible_pairs:
                continue

            rank = (
                str(row["effective_on"]),
                str(row["reported_on"]),
                str(row["limit_id"]),
            )
            record = {
                "limit_id": str(row["limit_id"]),
                "ad_id": ad_id,
                "scope_id": scope_id,
                "max_spend_usd": row["max_spend_usd"],
                "remaining_capacity": row["remaining_capacity"],
                "effective_on": row["effective_on"],
                "reported_on": row["reported_on"],
                "reason": row["reason"],
            }

            if pair not in latest or rank > latest[pair][0]:
                latest[pair] = (rank, record)

        return [latest[pair][1] for pair in sorted(latest)]
    finally:
        ads_db.close()
        limits_db.close()
