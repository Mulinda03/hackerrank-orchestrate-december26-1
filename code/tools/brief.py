"""Retrieve the supplied Markdown brief for a campaign ID."""

from __future__ import annotations

from pathlib import Path
import re
from typing import Any


_CAMPAIGN_ID = re.compile(
    r"^\s*[-*]\s*\*\*Campaign ID\*\*\s+`?([A-Za-z0-9_-]+)`?\s*$",
    re.MULTILINE,
)


def _default_briefs_dir() -> Path:
    return Path(__file__).resolve().parents[2] / "dataset" / "campaign_briefs"


def get_campaign_brief(
    campaign_id: str,
    briefs_dir: str | Path | None = None,
) -> dict[str, Any]:
    """Find a brief by its embedded campaign ID and return its full text.

    The filename is not assumed to match campaign_id; each brief's explicit
    Campaign ID field is the lookup key.
    """
    if not isinstance(campaign_id, str) or not campaign_id.strip():
        raise ValueError("campaign_id must be a nonempty string")

    directory = Path(briefs_dir) if briefs_dir is not None else _default_briefs_dir()
    if not directory.is_dir():
        raise FileNotFoundError(f"Campaign brief directory not found: {directory}")

    matches: list[tuple[Path, str]] = []
    for path in sorted(directory.glob("*.md")):
        text = path.read_text(encoding="utf-8")
        ids = _CAMPAIGN_ID.findall(text)
        if campaign_id in ids:
            matches.append((path, text))

    if not matches:
        raise KeyError(f"No campaign brief found for {campaign_id}")
    if len(matches) > 1:
        files = [str(path) for path, _ in matches]
        raise ValueError(f"Multiple briefs declare {campaign_id}: {files}")

    path, markdown = matches[0]
    return {
        "campaign_id": campaign_id,
        "source_id": campaign_id,
        "source_file": str(path),
        "brief_markdown": markdown,
    }
