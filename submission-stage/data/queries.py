from pathlib import Path
import sqlite3


for path in sorted(Path("dataset").glob("*.sqlite")):
    print(f"\n## {path.name}")
    with sqlite3.connect(f"file:{path.resolve()}?mode=ro", uri=True) as db:
        for name, sql in db.execute(
            "SELECT name, sql FROM sqlite_master WHERE type='table' ORDER BY name"
        ):
            print(f"\n{name}\n{sql}")