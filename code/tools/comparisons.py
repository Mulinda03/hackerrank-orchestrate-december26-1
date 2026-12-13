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


def _campaign_scope_delivery_ids(
    dataset_dir: str | Path,
    campaign_id: str,
    scope_ids: list[str],
) -> set[str]:
    if not scope_ids:
        return set()

    root = Path(dataset_dir)
    ads_db = sqlite3.connect(
        (root / "ads.sqlite").resolve().as_uri() + "?mode=ro", uri=True
    )
    scopes_db = sqlite3.connect(
        (root / "case_scopes.sqlite").resolve().as_uri() + "?mode=ro", uri=True
    )
    delivery_db = sqlite3.connect(
        (root / "delivery_report.sqlite").resolve().as_uri() + "?mode=ro",
        uri=True,
    )
    scopes_db.row_factory = sqlite3.Row

    try:
        campaign_ads = {
            str(row[0])
            for row in ads_db.execute(
                """
                SELECT ad_id
                FROM ads
                WHERE campaign_id = ? AND ad_source = 'campaign'
                """,
                (campaign_id,),
            )
        }
        if not campaign_ads:
            return set()

        scope_marks = ",".join("?" for _ in scope_ids)
        targets = scopes_db.execute(
            f"""
            SELECT country, region, platform, channel, device, os, language
            FROM case_scopes
            WHERE scope_id IN ({scope_marks})
            """,
            scope_ids,
        ).fetchall()

        related_scope_ids = set()
        for target in targets:
            related = scopes_db.execute(
                """
                SELECT scope_id
                FROM case_scopes
                WHERE country = ?
                  AND region = ?
                  AND platform = ?
                  AND channel = ?
                  AND device = ?
                  AND os = ?
                  AND language = ?
                  AND eligible = 1
                """,
                tuple(
                    target[key]
                    for key in (
                        "country",
                        "region",
                        "platform",
                        "channel",
                        "device",
                        "os",
                        "language",
                    )
                ),
            )
            related_scope_ids.update(str(row[0]) for row in related)

        if not related_scope_ids:
            return set()

        ad_marks = ",".join("?" for _ in campaign_ads)
        related_marks = ",".join("?" for _ in related_scope_ids)
        deliveries = delivery_db.execute(
            f"""
            SELECT delivery_id
            FROM delivery_report
            WHERE ad_id IN ({ad_marks})
              AND scope_id IN ({related_marks})
            """,
            (*sorted(campaign_ads), *sorted(related_scope_ids)),
        )
        return {str(row[0]) for row in deliveries}
    finally:
        ads_db.close()
        scopes_db.close()
        delivery_db.close()


def get_completed_comparisons(
    dataset_dir: str | Path,
    as_of: str,
    campaign_id: str,
    scope_ids: list[str],
) -> list[dict[str, Any]]:
    """Return A/B comparisons with both arms reported by the as-of date."""
    cutoff = _date(as_of)
    relevant_delivery_ids = _campaign_scope_delivery_ids(
        dataset_dir,
        campaign_id,
        scope_ids,
    )
    if cutoff is None:
        raise ValueError("as_of must be a valid YYYY-MM-DD date")

    database = Path(dataset_dir) / "ab_tests.sqlite"
    if not database.is_file():
        raise FileNotFoundError(f"A/B test database not found: {database}")

    connection = sqlite3.connect(database.resolve().as_uri() + "?mode=ro", uri=True)
    connection.row_factory = sqlite3.Row

    try:
        table, columns, rows = _single_table(
            _tables(connection),
            {
                "comparison_id",
                "arm_id",
                "delivery_id",
                "assignment_method",
                "changed_element",
                "held_fixed",
                "reported_on",
            },
            "A/B test assignment",
        )

        column = {name.lower(): name for name in columns}
        grouped: dict[str, dict[str, list[dict[str, Any]]]] = {}
        dates: dict[str, list[date]] = {}

        for row in rows:
            comparison_id = str(row.get(column["comparison_id"], "")).strip()
            arm_id = str(row.get(column["arm_id"], "")).strip()
            reported_on = _date(row.get(column["reported_on"]))

            if (
                not comparison_id
                or not arm_id
                or reported_on is None
                or reported_on > cutoff
            ):
                continue

            delivery_id = str(row.get(column["delivery_id"], "")).strip()
            if delivery_id not in relevant_delivery_ids:
                continue

            grouped.setdefault(comparison_id, {}).setdefault(arm_id, []).append(row)
            dates.setdefault(comparison_id, []).append(reported_on)

        comparisons = []

        for comparison_id, arms_by_id in sorted(grouped.items()):
            # A comparison needs at least two arms reported by the cutoff.
            if len(arms_by_id) < 2:
                continue

            arms = []
            for arm_id, assignments in sorted(arms_by_id.items()):

                def distinct_values(field: str) -> list[str]:
                    return sorted(
                        {
                            str(record[column[field]]).strip()
                            for record in assignments
                            if record.get(column[field]) is not None
                            and str(record[column[field]]).strip()
                        }
                    )

                arms.append(
                    {
                        "arm": {
                            "arm_id": arm_id,
                            "assignment_method": distinct_values("assignment_method"),
                            "changed_element": distinct_values("changed_element"),
                            "held_fixed": distinct_values("held_fixed"),
                        },
                        "deliveries": [
                            {
                                "delivery_id": record[column["delivery_id"]],
                                "reported_on": record[column["reported_on"]],
                            }
                            for record in assignments
                        ],
                    }
                )

            reported_date = max(dates[comparison_id]).isoformat()
            comparisons.append(
                {
                    "source_id": comparison_id,
                    "comparison": {
                        "comparison_id": comparison_id,
                        "reported_on": reported_date,
                    },
                    "completion_date": reported_date,
                    "arms": arms,
                }
            )

        return comparisons
    finally:
        connection.close()
