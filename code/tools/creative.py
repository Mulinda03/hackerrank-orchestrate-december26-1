"""Retrieve ad copy, CTA, and creative asset metadata."""

from __future__ import annotations

from pathlib import Path
import sqlite3
from typing import Any


def _default_dataset_dir() -> Path:
    return Path(__file__).resolve().parents[2] / "dataset"


def get_creative(
    ad_id: str,
    dataset_dir: str | Path | None = None,
) -> dict[str, Any]:
    """Look up an ad catalog record and resolve its media asset safely."""
    if not isinstance(ad_id, str) or not ad_id.strip():
        raise ValueError("ad_id must be a nonempty string")

    root = Path(dataset_dir) if dataset_dir is not None else _default_dataset_dir()
    database = root / "ads.sqlite"
    if not database.is_file():
        raise FileNotFoundError(f"Ad catalog not found: {database}")

    connection = sqlite3.connect(database.resolve().as_uri() + "?mode=ro", uri=True)
    connection.row_factory = sqlite3.Row
    try:
        row = connection.execute(
            """SELECT ad_id, campaign_id, ad_copy, cta, media_path, ad_source, brand
               FROM ads WHERE ad_id = ?""",
            (ad_id.strip(),),
        ).fetchone()
    finally:
        connection.close()

    if row is None:
        raise KeyError(f"Ad not found in catalog: {ad_id}")

    record = dict(row)
    raw_media_path = str(record.get("media_path") or "").strip()
    if raw_media_path:
        media_root = root.resolve()
        media_file = (media_root / raw_media_path).resolve()
        if media_file != media_root and media_root not in media_file.parents:
            raise ValueError(
                f"Creative media path escapes dataset directory: {raw_media_path}"
            )
        record["resolved_media_path"] = str(media_file)
        record["media_exists"] = media_file.is_file()
        record["media_type"] = media_file.suffix.lower().lstrip(".") or None
    else:
        record["resolved_media_path"] = None
        record["media_exists"] = False
        record["media_type"] = None

    record["source_id"] = record["ad_id"]
    return record
