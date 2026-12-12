"""Retrieve completed A/B tests, their arms, and assigned deliveries."""

from __future__ import annotations

from datetime import date, datetime
from pathlib import Path
import sqlite3
from typing import Any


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


def _tables(
    connection: sqlite3.Connection,
) -> list[tuple[str, list[str], list[dict[str, Any]]]]:
    result = []
    table_rows = connection.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
    ).fetchall()
    for table_row in table_rows:
        table = str(table_row["name"])
        quoted = '"' + table.replace('"', '""') + '"'
        columns = [
            str(row["name"])
            for row in connection.execute(f"PRAGMA table_info({quoted})")
        ]
        rows = [dict(row) for row in connection.execute(f"SELECT * FROM {quoted}")]
        result.append((table, columns, rows))
    return result


def _single_table(
    tables: list[tuple[str, list[str], list[dict[str, Any]]]],
    required: set[str],
    label: str,
) -> tuple[str, list[str], list[dict[str, Any]]]:
    matches = [
        item
        for item in tables
        if required.issubset({column.lower() for column in item[1]})
    ]
    if len(matches) != 1:
        raise ValueError(
            f"Expected one {label} table with columns {sorted(required)}; "
            f"found {[item[0] for item in matches]}"
        )
    return matches[0]


def get_completed_comparisons(
    dataset_dir: str | Path,
    as_of: str,
) -> list[dict[str, Any]]:
    """Return tests completed and reportable by as_of with arm deliveries.

    Table relationships are discovered from comparison_id/test_id, arm_id, and
    delivery_id columns. A completed test must have an explicit completion or
    publication date so future results cannot enter today's decision.
    """
    cutoff = _date(as_of)
    if cutoff is None:
        raise ValueError("as_of must be a valid YYYY-MM-DD date")

    database = Path(dataset_dir) / "ab_tests.sqlite"
    if not database.is_file():
        raise FileNotFoundError(f"A/B test database not found: {database}")

    connection = sqlite3.connect(database.resolve().as_uri() + "?mode=ro", uri=True)
    connection.row_factory = sqlite3.Row
    try:
        tables = _tables(connection)
        comparison_matches = [
            item
            for item in tables
            if {"status"}.issubset({column.lower() for column in item[1]})
            and (
                {"comparison_id"}.issubset({column.lower() for column in item[1]})
                or {"test_id"}.issubset({column.lower() for column in item[1]})
            )
        ]
        if len(comparison_matches) != 1:
            raise ValueError(
                "Could not uniquely identify comparison table by comparison/test ID and status"
            )
        comparison_table = comparison_matches[0]
        comparison_columns = {column.lower(): column for column in comparison_table[1]}
        id_column = (
            comparison_columns.get("comparison_id") or comparison_columns["test_id"]
        )
        status_column = comparison_columns["status"]
        date_names = (
            "available_at",
            "published_on",
            "published_at",
            "reported_on",
            "reported_at",
            "result_available_on",
            "completed_on",
            "completed_at",
        )
        date_column = next(
            (
                comparison_columns[name]
                for name in date_names
                if name in comparison_columns
            ),
            None,
        )
        if date_column is None:
            raise ValueError(
                f"Comparison table {comparison_table[0]} has no recognized completion/publication date"
            )

        arm_tables = [
            item
            for item in tables
            if {"arm_id"}.issubset({column.lower() for column in item[1]})
            and id_column.lower() in {column.lower() for column in item[1]}
            and "delivery_id" not in {column.lower() for column in item[1]}
        ]
        if len(arm_tables) != 1:
            raise ValueError("Could not uniquely identify comparison arms table")
        arm_table = arm_tables[0]
        arm_columns = {column.lower(): column for column in arm_table[1]}

        assignment_tables = [
            item
            for item in tables
            if {"delivery_id", "arm_id"}.issubset(
                {column.lower() for column in item[1]}
            )
            and id_column.lower() in {column.lower() for column in item[1]}
        ]
        if len(assignment_tables) != 1:
            raise ValueError(
                "Could not uniquely identify arm delivery assignment table"
            )
        assignment_table = assignment_tables[0]
        assignment_columns = {column.lower(): column for column in assignment_table[1]}

        tests: list[dict[str, Any]] = []
        for record in comparison_table[2]:
            status = str(record.get(status_column, "")).strip().lower()
            if status not in {"complete", "completed", "analyzed"}:
                continue
            completion_date = _date(record.get(date_column))
            if completion_date is None or completion_date > cutoff:
                continue

            comparison_id = str(record[id_column])
            arms = [
                row
                for row in arm_table[2]
                if str(row.get(arm_columns[id_column.lower()])) == comparison_id
            ]
            arm_results = []
            for arm in arms:
                arm_id = str(arm[arm_columns["arm_id"]])
                deliveries = [
                    row
                    for row in assignment_table[2]
                    if str(row.get(assignment_columns[id_column.lower()]))
                    == comparison_id
                    and str(row.get(assignment_columns["arm_id"])) == arm_id
                ]
                arm_results.append(
                    {
                        "arm": arm,
                        "deliveries": deliveries,
                    }
                )

            tests.append(
                {
                    "source_id": comparison_id,
                    "comparison": record,
                    "completion_date": completion_date.isoformat(),
                    "arms": arm_results,
                }
            )
        return tests
    finally:
        connection.close()
