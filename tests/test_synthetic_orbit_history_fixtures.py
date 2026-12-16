"""Guards for synthetic orbit-history fixtures used by tests."""

import json
from datetime import datetime, timezone
from pathlib import Path

from tests.fixtures.make_orbit_history import (
    CASE_COMMISSIONING_MID_WINDOW,
    CASE_RECORDS_STOP_61_DAYS_EARLY,
    END,
    ORIGINATOR,
    START,
)

FIXTURES = Path(__file__).resolve().parent / "fixtures"
ORBIT_HISTORY = FIXTURES / "orbit_history"


def _history(constellation):
    return json.loads((ORBIT_HISTORY / f"{constellation}_gp_history.json").read_text(encoding="utf-8"))


def _rows_of(case):
    constellation, satellite = case
    return _history(constellation)["satellites"][satellite]


def test_the_records_stop_case_ends_exactly_61_days_before_window_end():
    rows = _rows_of(CASE_RECORDS_STOP_61_DAYS_EARLY)
    last = datetime.fromisoformat(rows[-1]["EPOCH"]).replace(tzinfo=timezone.utc)
    assert (END - last).days == 61


def test_the_commissioning_case_starts_mid_window():
    rows = _rows_of(CASE_COMMISSIONING_MID_WINDOW)
    first = datetime.fromisoformat(rows[0]["EPOCH"]).replace(tzinfo=timezone.utc)
    assert first - START >= (END - START) / 2


def test_fixture_rows_are_synthetic_and_drop_gp_id_everywhere():
    files = list(ORBIT_HISTORY.glob("*_gp_history.json")) + [FIXTURES / "nvs03_gp_rows.json"]
    for path in files:
        payload = json.loads(path.read_text(encoding="utf-8"))
        rows = payload if isinstance(payload, list) else [r for sat_rows in payload["satellites"].values() for r in sat_rows]
        assert rows
        for row in rows:
            assert row.get("ORIGINATOR") == ORIGINATOR
            assert "GP_ID" not in row


def test_no_fixture_file_mentions_gp_id_or_18_spcs_originator():
    for path in FIXTURES.rglob("*"):
        if not path.is_file():
            continue
        text = path.read_text(encoding="utf-8", errors="ignore")
        assert "GP_ID" not in text
        assert '"ORIGINATOR": "18 SPCS"' not in text
