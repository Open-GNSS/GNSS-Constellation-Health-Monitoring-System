"""Identity conversion against the real registry and the API's PRN interval invariant."""

from collections import defaultdict

from almanac import identity, settings
from evidence.registry_settings import (
    REGISTRY_CONSTELLATIONS_FILE, REGISTRY_DASHBOARD_SATELLITES_FILE,
    REGISTRY_SATELLITES_FILE, REGISTRY_SIGHTINGS_FILE, REGISTRY_SIGNAL_IDS_FILE,
)
from evidence.registry_tables import read_table

AT = "2026-12-16T06:00:00Z"


def test_real_registry_identity_is_complete_and_below_batch_limit():
    result = identity.build("registry-sha", AT, {})
    real = read_table(REGISTRY_SATELLITES_FILE) + read_table(REGISTRY_SIGHTINGS_FILE)
    assert {row["svn"] for row in result["satellites"]} == {row["svn"] for row in real}
    assert all("name" not in row for row in result["satellites"])   # a dashboard name changes; identity rows never do
    assert all(row["constellation"] == row["svn"][0] for row in result["satellites"])
    assert {row["id"] for row in result["constellations"]} == set("CEGIJR")
    assert result["sources"] == sorted(settings.SOURCES, key=lambda row: row["id"])
    assert sum(map(len, result.values())) < 5000
    assert all(row["id"] == f"{row['constellation']}/{row['name']}" for row in result["planes"])
    assert all(row["id"] == f"{row['plane']}/{row['name']}" for row in result["slots"])
    assert all(row["valid_from"] is None for row in result["identifiers"] if row["scheme"] != "PRN")


def test_real_registry_no_prn_is_held_by_two_satellites_at_once():
    result = identity.build("sha", AT, {})
    by_satellite, by_prn = defaultdict(list), defaultdict(list)
    for row in result["identifiers"]:
        if row["scheme"] == "PRN":
            by_satellite[row["svn"]].append(row)
    for svn, periods in by_satellite.items():
        periods.sort(key=lambda row: row["valid_from"])
        assert len({row["valid_from"] for row in periods}) == len(periods)
        for index, row in enumerate(periods):
            if row["value"] is not None:
                end = periods[index + 1]["valid_from"] if index + 1 < len(periods) else "9999"
                by_prn[row["value"]].append((row["valid_from"], end, svn))
    for prn, periods in by_prn.items():
        periods.sort()
        for left, right in zip(periods, periods[1:]):
            assert left[1] <= right[0], (prn, left, right)


def test_identity_is_deterministic_even_when_registry_rows_are_reordered(monkeypatch):
    expected = identity.build("sha", AT, {})
    monkeypatch.setattr(identity, "read_table", lambda name: list(reversed(read_table(name))))
    assert identity.build("sha", AT, {}) == expected


def test_slot_periods_only_changed_assignments_and_removed_slots():
    first = identity.build("sha", AT, {})
    current = {row["svn"]: row["slot"] for row in first["slot_periods"]}
    assert identity.build("sha", AT, current)["slot_periods"] == []
    changed = next(iter(current))
    desired = current[changed]
    current[changed] = "old/slot"
    unassigned = next(row["svn"] for row in first["satellites"] if row["svn"] not in current)
    current[unassigned] = "old/slot"
    result = identity.build("sha", AT, current)
    assert result["slot_periods"] == sorted([
        {"svn": changed, "slot": desired, "valid_from": AT},
        {"svn": unassigned, "slot": None, "valid_from": AT},
    ], key=lambda row: row["svn"])


def test_prn_gaps_contiguous_handoffs_and_terminal_release(monkeypatch):
    rows = [
        {"svn": "G001", "signal_id": "G01", "valid_from": "2000-01-01T00:00:00Z", "valid_to": "2001-01-01T00:00:00Z"},
        {"svn": "G001", "signal_id": "G02", "valid_from": "2001-01-01T00:00:00Z", "valid_to": "2002-01-01T00:00:00Z"},
        {"svn": "G001", "signal_id": "G03", "valid_from": "2003-01-01T00:00:00Z", "valid_to": "2004-01-01T00:00:00Z"},
    ]
    monkeypatch.setattr(identity, "read_table", lambda name: rows if name == REGISTRY_SIGNAL_IDS_FILE else [])
    identifiers = identity.build("sha", AT, {})["identifiers"]
    assert [(row["value"], row["valid_from"][:4]) for row in identifiers] == [
        ("G01", "2000"), ("G02", "2001"), (None, "2002"), ("G03", "2003"), (None, "2004")]


def test_sightings_supply_blocks_launches_and_identifiers(monkeypatch):
    tables = {
        REGISTRY_CONSTELLATIONS_FILE: [{"svn_letter": "I", "constellation": "NavIC"}],
        REGISTRY_SIGHTINGS_FILE: [{"svn": "I-101228", "block": "NVS", "cospar_id": "2026-123A",
                                  "catalogue_no": "101228", "plane": "", "slot": ""}],
        REGISTRY_DASHBOARD_SATELLITES_FILE: [{"svn": "I-101228", "dashboard_name": "NVS-03"}],
    }
    monkeypatch.setattr(identity, "read_table", lambda name: tables.get(name, []))
    result = identity.build("sha", AT, {})
    assert result["satellites"] == [{"svn": "I-101228", "constellation": "I", "block": "NVS",
                                      "launch": "2026-123"}]
    assert result["blocks"] == [{"id": "NVS", "constellation": "I"}]
    assert result["launches"] == [{"id": "2026-123"}]



def test_a_satellite_with_no_slot_that_gets_one_is_a_new_period():
    first = identity.build("sha", AT, {})
    svn, slot = next((row["svn"], row["slot"]) for row in first["slot_periods"] if row["slot"])
    current = {row["svn"]: row["slot"] for row in first["slot_periods"]}
    current[svn] = None
    assert identity.build("sha", AT, current)["slot_periods"] == [{"svn": svn, "slot": slot, "valid_from": AT}]



def test_a_corrected_number_is_a_new_dated_row_and_an_unchanged_one_sends_nothing():
    first = identity.build("sha", AT, {})
    known = {row["svn"]: {} for row in first["satellites"]}
    for row in first["identifiers"]:
        if row["scheme"] in ("NORAD", "COSPAR"):
            known[row["svn"]][row["scheme"]] = row["value"]
    assert [row for row in identity.build("sha", AT, {}, known)["identifiers"] if row["scheme"] != "PRN"] == []
    svn = next(iter(known))
    known[svn]["NORAD"] = "99999"   # what the Almanac holds before the registry's correction
    rows = [row for row in identity.build("sha", AT, {}, known)["identifiers"] if row["scheme"] != "PRN"]
    assert rows == [{"svn": svn, "scheme": "NORAD", "value": next(r["value"] for r in first["identifiers"]
                     if r["svn"] == svn and r["scheme"] == "NORAD"), "valid_from": AT}]



def test_a_number_first_learned_is_held_from_launch_and_a_known_satellite_keeps_its_block_and_launch():
    known = {"E201": {"NORAD": None, "COSPAR": None}}
    out = identity.build("sha", "2026-12-16T00:00:00Z", {}, known, {"E201": {"block": "OLD-BLOCK", "launch": "2014-099"}})
    numbers = [row for row in out["identifiers"] if row["svn"] == "E201" and row["scheme"] in ("NORAD", "COSPAR")]
    assert numbers and all(row["valid_from"] is None for row in numbers)
    satellite = next(row for row in out["satellites"] if row["svn"] == "E201")
    assert (satellite["block"], satellite["launch"]) == ("OLD-BLOCK", "2014-099")
