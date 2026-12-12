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
