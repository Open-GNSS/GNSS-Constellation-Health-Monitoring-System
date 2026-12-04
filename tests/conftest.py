"""Shared by every test: no test reads or writes the real per-user CelesTrak or Space-Track copy, and none asks
GitHub for the published orbit-record check, the archive job's orbit copy or its count of Home."""
import os
from pathlib import Path

# A one-off exception, not the norm: the tests below pin dates and scores of one data snapshot, so they read a
# frozen copy while the weekly job refreshes data/. The app and every job read data/. New tests should not lean on it.
os.environ["BUNDLED_DATA_DIR"] = str((Path(__file__).resolve().parent / "fixtures" / "bundled_data").resolve())

import pytest
import requests

from data import celestrak, spacetrack
from ui import data, home_data, scores, shell


@pytest.fixture(autouse=True)
def private_celestrak_copy(monkeypatch, tmp_path):
    monkeypatch.setattr(celestrak, "SAVED", tmp_path / "celestrak.json")
    monkeypatch.setattr(spacetrack, "SAVED", tmp_path / "spacetrack.json")
    monkeypatch.setattr(spacetrack, "state", {"rows": {}, "tried": None, "fetched": None, "refused_until": None,
                                              "note": "ok"})
    monkeypatch.setattr(data, "orbit_gap", lambda: {})
    monkeypatch.setattr(data, "fitted_orbits", lambda: {})
    monkeypatch.setattr(data, "signals_heard", lambda: {})
    monkeypatch.setattr(home_data, "_snapshot", lambda: {})   # Home counts itself, unless a test publishes a copy
    monkeypatch.setattr(celestrak, "fetch_copy", _no_copy)
    monkeypatch.setattr(celestrak, "copy_rows", _no_copy)
    # The tests written before the Home page open on the Overview, as the dashboard then did; tests/test_home.py
    # sets the default back.
    monkeypatch.setattr(shell, "DEFAULT_PAGE", "Overview")
    scores._summary.clear()   # the one source of scores keeps its counts; a test must not read another test's


def _no_copy(*norads):
    raise requests.ConnectionError("no orbit copy in tests")
