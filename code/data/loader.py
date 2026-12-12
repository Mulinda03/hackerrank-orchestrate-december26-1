import sqlite3
from pathlib import Path

DATA_DIR = Path(__file__).resolve().parents[2] / "dataset"

DATABASES = {
    "scopes": "case_scopes.sqlite",
    "delivery": "delivery_report.sqlite",
    "outcomes": "outcome_reports.sqlite",
    "secondary": "secondary_reports.sqlite",
    "ads": "ads.sqlite",
    "ab_tests": "ab_tests.sqlite",
}


def connect_db(name: str) -> sqlite3.Connection:
    filename = DATABASES[name]
    path = DATA_DIR / filename

    if not path.exists():
        raise FileNotFoundError(f"Dataset database not found: {path}")

    connection = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    connection.row_factory = sqlite3.Row
    return connection
