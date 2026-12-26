"""Every satellite broadcasting today is on the dashboard or left out on purpose, with why and a source.

The BeiDou MEO satellites were missing for weeks and only a reviewer's question found it. This turns that kind of
hole into a failing test: a new signal ID in the IGS file must be tracked or explained before the registry
proposal can merge.
"""
from html import escape
import re

import pytest

from config.config import MEO_SYSTEMS
from evidence.registry_tables import constellation_names, dashboard_satellites, left_out, left_out_notice, read_table
from evidence.registry_settings import (
    REGISTRY_DASHBOARD_SATELLITES_FILE,
    REGISTRY_LEFT_OUT_FILE,
    REGISTRY_SATELLITES_FILE,
    REGISTRY_SIGHTINGS_FILE
)
from scripts import build_registry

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
    # no broadcast file has held C57 since we began to watch on 7 Nov, so the line may not say that they broadcast
    assert left_out_notice("BeiDou-3 MEO").startswith("Not shown, on purpose: BeiDou-3S M1S: a test satellite")
    assert left_out_notice("BeiDou-3") == "" and left_out_notice("GPS") == ""


def test_two_beidou_test_satellites_stay_off_the_dashboard_and_in_the_registry(monkeypatch):
    """C57 and C58 (launched July 2015) were taken off on 26 Dec 2026. Neither comes back, by hand or by the weekly
    registry job, and who they are, their launch and their signal IDs are kept."""
    dropped = {"C102": ("40749", "C57"), "C103": ("40748", "C58")}
    satellites, followed = read_table(REGISTRY_SATELLITES_FILE), read_table(REGISTRY_DASHBOARD_SATELLITES_FILE)
    # the job's own steps: the followed list against today's signal IDs, then what CelesTrak's group holds that we do not
    after, _, _, _ = build_registry.dashboard_updates(followed, satellites, "2026-12-28", {})
    monkeypatch.setattr(build_registry, "celestrak_read", lambda catalogue_no: {})
    group = [{"NORAD_CAT_ID": int(number), "OBJECT_NAME": f"BEIDOU-3S ({signal_id})", "OBJECT_ID": ""}
             for number, signal_id in dropped.values()]
    sightings, new, listed = build_registry.sightings_update([], satellites, group)
    after = build_registry.dashboard_with_sightings(after, [], listed, "2026-12-28")
    assert not new and not sightings
    for rows in (followed, after):
        assert not dropped.keys() & {row["svn"] for row in rows}
    numbers = {str(number) for page in PAGES for number in dashboard_satellites(page).values()}
    assert not numbers & {number for number, _ in dropped.values()}

    kept = {row["svn"]: row for row in satellites}
    assert all(kept[svn]["catalogue_no"] == number and "Launched 2015-07-25" in kept[svn]["note"]
               for svn, (number, _) in dropped.items())
    assert dropped.keys() <= {row["svn"] for row in read_table("signal_ids.csv")}
    assert dropped.keys() <= {row["svn"] for row in read_table("catalogue.csv")}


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


def test_a_constellation_with_lost_clocks_says_so_and_others_say_nothing():
    from evidence.registry_tables import clock_record
    from ui import home_settings, three_measures

    lost, launched = clock_record("NavIC")
    assert {row["name"] for row in lost} >= {"IRNSS-1A", "IRNSS-1F"} and len(lost) < launched
    assert all(row["source_link"].startswith("https://") for row in lost)
    # "launched" counts sightings too: a new satellite (NVS-03) is launched before the IGS file lists it
    sightings = [row for row in read_table(REGISTRY_SIGHTINGS_FILE) if row["svn"].startswith("I")]
    assert launched == sum(row["svn"].startswith("I") for row in read_table(REGISTRY_SATELLITES_FILE)) + len(sightings)
    line = three_measures.record_line("NavIC")
    assert f"{len(lost)} of {launched} NavIC satellites launched are reported to have lost atomic clocks in orbit" in line
    assert all(link in line for link in {row["source_link"] for row in lost})
    said = {(row["what"].split(",")[0], row["source_link"]): [r["name"] for r in lost if (r["what"].split(",")[0], r["source_link"])
                                                              == (row["what"].split(",")[0], row["source_link"])] for row in lost}
    assert "lost clocks" in line and line.count('class="tt-item"') == len(said)   # a row per outcome and source
    for (_, link), names in said.items():   # each source beside the satellites it reported, and no other
        row = next(part for part in line.split('class="tt-item"')[1:] if link in part and names[0] in part)
        assert set(re.findall(r'class="nb">([^<]+)<', row)) == set(names)
    marks = three_measures.clock_marks("NavIC")   # a quiet mark on each affected satellite's tile
    assert set(marks) == {row["name"] for row in lost} and all("lost atomic clocks" in mark for mark in marks.values())
    for row in lost:   # what the list leaves out is on the satellite's own tile: when, the source in full, the maker
        assert all(escape(words) in marks[row["name"]] for words in (row["what"], row["when"], row["source_name"]))
        assert "SpectraTime" in marks[row["name"]] and "as widely reported" in marks[row["name"]]
    help_words = str(home_settings.HOW)
    assert "SpectraTime" in help_words and "as widely reported" in help_words and "Swarajya, 11 Apr 2026" in help_words   # Home says it too
    assert all(f"{row['name']}: {row['what']}" in help_words for row in lost if "," in row["what"])   # as the registry has it
    assert "cheap" not in line.lower()
    assert clock_record("GPS") is None and three_measures.record_line("GPS") == "" and three_measures.clock_marks("GPS") == {}
