"""The registry tables as they stood on 18 Dec 2026, for tests that expect fixed answers about real satellites.

The live tables in registry/ move with every approved proposal, and the weekly registry job runs the tests on the tables
it is about to propose: a fixed answer checked against them stops the proposal (13 and 20 Dec 2026). Checks that the live
tables are sound still read registry/. Use the `reviewed_registry` fixture (tests/conftest.py) for code that reads the
tables itself.
"""
import csv
from pathlib import Path

REVIEWED_REGISTRY = Path(__file__).parent / "fixtures" / "registry_2026-12-18"


def read_reviewed(name):
    """evidence.registry_tables.read_table, from the fixed copy."""
    with open(REVIEWED_REGISTRY / name, newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))
