"""Every satellite broadcasting today is on the dashboard or left out on purpose, with why and a source.

The BeiDou MEO satellites were missing for weeks and only a reviewer's question found it. This turns that kind of
hole into a failing test: a new signal ID in the IGS file must be tracked or explained before the registry
proposal can merge.
"""
import pytest

from config.config import MEO_SYSTEMS
from evidence.registry_tables import constellation_names, dashboard_satellites, left_out, left_out_notice, read_table
from evidence.registry_settings import (
    REGISTRY_DASHBOARD_SATELLITES_FILE,
    REGISTRY_LEFT_OUT_FILE,
    REGISTRY_SATELLITES_FILE,
    REGISTRY_SIGHTINGS_FILE
)

PAGES = ("NavIC", "QZSS", "BeiDou", *MEO_SYSTEMS)


@pytest.mark.coverage_gate   # the registry job skips this to open its proposal; the proposal's own Tests run keeps it
def test_every_satellite_with_a_signal_id_today_is_tracked_or_left_out_with_a_reason():
    broadcasting = {row["svn"] for row in read_table(REGISTRY_SATELLITES_FILE) if row["signal_id_now"]}
    tracked = {row["svn"] for row in read_table(REGISTRY_DASHBOARD_SATELLITES_FILE)}
    explained = {row["svn"] for row in read_table(REGISTRY_LEFT_OUT_FILE)}

    assert broadcasting - tracked - explained == set()
    assert tracked & explained == set()                 # never both
    assert explained <= broadcasting                    # a satellite that stopped needs no reason to be left out


def test_each_left_out_row_has_a_reason_and_a_source_link():
    for row in read_table(REGISTRY_LEFT_OUT_FILE):
        assert row["name"] and row["reason"] and "https://" in row["source"], row["svn"]


def test_every_tracked_and_left_out_satellite_belongs_to_exactly_one_page():
    names_on_pages = [name for page in PAGES for name in dashboard_satellites(page)]
    signal_ids = {row["svn"] for row in read_table(REGISTRY_SATELLITES_FILE) + read_table(REGISTRY_SIGHTINGS_FILE)}
    tracked_in_registry = [row for row in read_table(REGISTRY_DASHBOARD_SATELLITES_FILE) if row["svn"] in signal_ids]
    assert len(names_on_pages) == len(set(names_on_pages)) == len(tracked_in_registry)

    shown = [name for page in PAGES for name, _, _ in left_out(page)]
    assert sorted(shown) == sorted(row["name"] for row in read_table(REGISTRY_LEFT_OUT_FILE))
    assert set(constellation_names().values()) >= {"NavIC", "QZSS", "BeiDou"}


def test_the_pages_say_who_is_left_out_and_why():
    assert "NVS-02" in left_out_notice("NavIC") and "IRNSS-1A" not in left_out_notice("NavIC")   # followed since 25 Dec
    assert "QZS-1 (Michibiki-1)" in left_out_notice("QZSS")
    assert left_out_notice("BeiDou-3") == "" and left_out_notice("GPS") == ""


def test_every_tracked_regional_satellite_with_a_slot_has_its_targets():
    """A satellite added to the tracked list but not to the targets is scored with no longitude or inclination target
    (QZS-7 and the three BeiDou IGSO satellites were, for a day). One the registry gives no slot for yet (NVS-03 was,
    while still a sighting) cannot have a target and is let through."""
    from config.config import (BEIDOU3_SATS, BEIDOU3_SERVICE_REQUIREMENTS, NAVIK_SATS, NAVIK_SERVICE_REQUIREMENTS,
                               QZSS_SATS, QZSS_SERVICE_REQUIREMENTS)
    from evidence.registry_tables import dashboard_registry_rows

    for page, sats, targets in (("NavIC", NAVIK_SATS, NAVIK_SERVICE_REQUIREMENTS), ("QZSS", QZSS_SATS, QZSS_SERVICE_REQUIREMENTS),
                                ("BeiDou", BEIDOU3_SATS, BEIDOU3_SERVICE_REQUIREMENTS)):
        rows = dashboard_registry_rows(page)
        missing = [name for name in sats if name not in targets and rows.get(name, {}).get("slot")]
        assert missing == [], page


def test_a_held_longitude_is_written_once_with_its_source():
    """Three hand-typed lists in config/config.py gave the places with no source; one was commented out and stale."""
    import re
    from datetime import datetime
    from pathlib import Path

    from config import config
    from evidence.registry_settings import REGISTRY_HELD_LONGITUDE_COLUMNS, REGISTRY_HELD_LONGITUDES_FILE
    from evidence.registry_tables import held_longitudes

    rows = read_table(REGISTRY_HELD_LONGITUDES_FILE)
    assert list(rows[0]) == REGISTRY_HELD_LONGITUDE_COLUMNS and len({row["svn"] for row in rows}) == len(rows)
    shown = [name for part in ("NavIC", "QZSS", "BeiDou") for name in held_longitudes(part)]
    assert len(shown) == len(rows)   # each row is a satellite a page follows
    for row in rows:
        assert row["source_name"] and row["note"] and datetime.strptime(row["when"], "%d %b %Y")
        assert row["source_link"].startswith("https://") or row["source_name"] == "The team, by hand"
        assert bool(row["inclination_deg"]) == row["svn"].startswith("I")   # the other two judge by the class's limits
    source = Path(config.__file__).read_text(encoding="utf-8")
    assert not re.search(r'"(central_)?longitude(_deg)?": *-?\d', source)


def test_a_constellation_with_lost_clocks_says_so_and_others_say_nothing():
    from evidence.registry_tables import clock_record
    from ui import three_measures

    lost, launched = clock_record("NavIC")
    assert {row["name"] for row in lost} >= {"IRNSS-1A", "IRNSS-1F"} and len(lost) < launched
    assert all(row["source_link"].startswith("https://") for row in lost)
    # "launched" counts sightings too: a new satellite (NVS-03) is launched before the IGS file lists it
    sightings = [row for row in read_table(REGISTRY_SIGHTINGS_FILE) if row["svn"].startswith("I")]
    assert launched == sum(row["svn"].startswith("I") for row in read_table(REGISTRY_SATELLITES_FILE)) + len(sightings)
    line = three_measures.record_line("NavIC")
    assert f"{len(lost)} of {launched} NavIC satellites launched are reported to have lost atomic clocks in orbit" in line
    assert all(link in line for link in {row["source_link"] for row in lost})
    assert "lost clocks" in line and "SpectraTime" in line and "as widely reported" in line   # one figure, sources in its tooltip
    marks = three_measures.clock_marks("NavIC")   # a quiet mark on each affected satellite's tile
    assert set(marks) == {row["name"] for row in lost} and all("lost atomic clocks" in mark for mark in marks.values())
    assert "cheap" not in line.lower()
    assert clock_record("GPS") is None and three_measures.record_line("GPS") == "" and three_measures.clock_marks("GPS") == {}
