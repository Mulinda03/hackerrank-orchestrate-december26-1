"""Retrieve cutoff-aware delivery and performance records by scope."""

from __future__ import annotations

from datetime import date, datetime
from pathlib import Path
import sqlite3
from typing import Any


def _connect(dataset_dir: Path, filename: str) -> sqlite3.Connection:
    path = dataset_dir / filename
    if not path.exists():
        raise FileNotFoundError(f"Required performance database not found: {path}")
    connection = sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)
    connection.row_factory = sqlite3.Row
    return connection


def _date(value: Any) -> date | None:
    if not isinstance(value, str) or not value.strip():
        return None
    raw = value.strip()
    try:
        return date.fromisoformat(raw[:10])
    except ValueError:
        try:
            return datetime.fromisoformat(raw.replace("Z", "+00:00")).date()
        except ValueError:
            return None


def _find_table(
    connection: sqlite3.Connection,
    required_columns: set[str],
    database_name: str,
) -> tuple[str, list[str]]:
    tables = connection.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
    ).fetchall()
    matches: list[tuple[str, list[str]]] = []
    for table_row in tables:
        table = str(table_row["name"])
        quoted = '"' + table.replace('"', '""') + '"'
        columns = [
            str(row["name"])
            for row in connection.execute(f"PRAGMA table_info({quoted})")
        ]
        if required_columns.issubset({name.lower() for name in columns}):
            matches.append((table, columns))
    if len(matches) != 1:
        names = [name for name, _ in matches]
        raise ValueError(
            f"Expected one table in {database_name} with columns "
            f"{sorted(required_columns)}; found {names}"
        )
    return matches[0]


def _read_scope_deliveries(
    connection: sqlite3.Connection,
    scope_ids: set[str],
    cutoff: date,
) -> tuple[str, list[dict[str, Any]]]:
    table, columns = _find_table(
        connection, {"delivery_id", "scope_id", "ad_id"}, "delivery_report.sqlite"
    )
    lower_to_actual = {name.lower(): name for name in columns}
    scope_column = lower_to_actual["scope_id"]
    quoted = '"' + table.replace('"', '""') + '"'
    rows = connection.execute(f"SELECT * FROM {quoted}").fetchall()

    date_names = ("delivery_date", "delivered_on", "start_date", "date")
    date_column = next(
        (lower_to_actual[name] for name in date_names if name in lower_to_actual),
        None,
    )
    if date_column is None:
        raise ValueError(
            f"Delivery table {table} has no recognized delivery date column"
        )

    result: list[dict[str, Any]] = []
    for row in rows:
        record = dict(row)
        if str(record.get(scope_column)) not in scope_ids:
            continue
        delivery_date = _date(record.get(date_column))
        if delivery_date is None or delivery_date > cutoff:
            continue
        result.append(record)
    return table, result


def _read_reports(
    connection: sqlite3.Connection,
    delivery_ids: set[str],
    cutoff: date,
    database_name: str,
) -> tuple[str, list[dict[str, Any]]]:
    table, columns = _find_table(connection, {"delivery_id"}, database_name)
    lower_to_actual = {name.lower(): name for name in columns}
    delivery_column = lower_to_actual["delivery_id"]
    availability_names = (
        "available_at",
        "published_on",
        "reported_on",
        "published_at",
        "reported_at",
    )
    availability_column = next(
        (
            lower_to_actual[name]
            for name in availability_names
            if name in lower_to_actual
        ),
        None,
    )
    if availability_column is None:
        raise ValueError(
            f"Report table {table} in {database_name} has no recognized publication date column"
        )

    quoted = '"' + table.replace('"', '""') + '"'
    rows = connection.execute(f"SELECT * FROM {quoted}").fetchall()
    result: list[dict[str, Any]] = []
    for row in rows:
        record = dict(row)
        if str(record.get(delivery_column)) not in delivery_ids:
            continue
        available_date = _date(record.get(availability_column))
        if available_date is None or available_date > cutoff:
            continue
        result.append(record)
    return table, result


def retrieve_performance(
    dataset_dir: str | Path,
    scope_ids: list[str],
    as_of: str,
) -> dict[str, Any]:
    """Return eligible historical deliveries and their published outcome reports.

    Records are returned with original fields intact. This function does not
    calculate rates or choose a winner; downstream logic should aggregate
    comparable rows and cite the supplied source IDs.
    """
    cutoff = _date(as_of)
    if cutoff is None:
        raise ValueError("as_of must be a valid YYYY-MM-DD date")
    normalized_scopes = {
        str(scope).strip() for scope in scope_ids if str(scope).strip()
    }
    if not normalized_scopes:
        raise ValueError("At least one scope_id is required")

    dataset = Path(dataset_dir)
    delivery_db = _connect(dataset, "delivery_report.sqlite")
    outcomes_db = _connect(dataset, "outcome_reports.sqlite")
    secondary_db = _connect(dataset, "secondary_reports.sqlite")
    try:
        delivery_table, deliveries = _read_scope_deliveries(
            delivery_db, normalized_scopes, cutoff
        )
        delivery_ids = {str(record["delivery_id"]) for record in deliveries}
        outcome_table, outcomes = _read_reports(
            outcomes_db, delivery_ids, cutoff, "outcome_reports.sqlite"
        )
        secondary_table, secondary = _read_reports(
            secondary_db, delivery_ids, cutoff, "secondary_reports.sqlite"
        )

        outcome_by_delivery: dict[str, list[dict[str, Any]]] = {}
        for report in outcomes:
            outcome_by_delivery.setdefault(str(report["delivery_id"]), []).append(
                report
            )
        secondary_by_delivery: dict[str, list[dict[str, Any]]] = {}
        for report in secondary:
            secondary_by_delivery.setdefault(str(report["delivery_id"]), []).append(
                report
            )

        joined = []
        for delivery in deliveries:
            delivery_id = str(delivery["delivery_id"])
            joined.append(
                {
                    "delivery": delivery,
                    "outcome_reports": outcome_by_delivery.get(delivery_id, []),
                    "secondary_reports": secondary_by_delivery.get(delivery_id, []),
                }
            )

        return {
            "as_of": cutoff.isoformat(),
            "scope_ids": sorted(normalized_scopes),
            "source_tables": {
                "deliveries": delivery_table,
                "outcomes": outcome_table,
                "secondary": secondary_table,
            },
            "deliveries": joined,
        }
    finally:
        delivery_db.close()
        outcomes_db.close()
        secondary_db.close()
