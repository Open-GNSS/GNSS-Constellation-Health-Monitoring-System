"""CSV log helpers for append-only Almanac tables."""

import csv
from io import StringIO
from pathlib import Path


def read_rows(path):
    """Rows from one CSV file, or [] when it does not exist yet."""
    path = Path(path)
    if not path.exists():
        return []
    with open(path, newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def read_rows_from_text(text):
    """Rows from CSV text."""
    return list(csv.DictReader(StringIO(text)))


def append_rows(path, columns, rows):
    """Append rows to one CSV file; write its header the first time."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    is_new = (not path.exists()) or path.stat().st_size == 0
    with open(path, "a", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, list(columns), lineterminator="\n")
        if is_new:
            writer.writeheader()
        for row in rows:
            writer.writerow({name: row.get(name, "") for name in columns})
