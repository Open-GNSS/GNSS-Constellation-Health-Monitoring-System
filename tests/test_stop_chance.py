"""The chance that a satellite stops within 12 months, from its constellation's own record (analysis/stop_chance.py)."""
from datetime import date
import math

import pytest

from analysis import stop_chance
from evidence.registry_settings import (REGISTRY_DESIGN_LIFE_FILE, REGISTRY_SATELLITES_FILE,
                                        REGISTRY_SIGNAL_IDS_FILE, REGISTRY_STOPS_COLUMNS, REGISTRY_STOPS_FILE)
from evidence.registry_tables import launch_date, read_table

DAY = date(2026, 12, 26)
SIX = {"GPS", "GLONASS", "Galileo", "BeiDou", "QZSS", "NavIC"}


def _stops():
    return {row["svn"]: row for row in read_table(REGISTRY_STOPS_FILE)}


def test_each_constellation_is_counted_from_its_own_record():
    found = stop_chance.records(DAY)
    assert set(found) == SIX
    assert {name: own["stops"] for name, own in found.items()} == {
        "BeiDou": 5, "Galileo": 4, "GPS": 9, "NavIC": 6, "QZSS": 0, "GLONASS": 31}


def test_no_stop_recorded_is_a_low_chance_and_never_none():
    assert stop_chance.records(DAY)["QZSS"]["stops"] == 0
    assert 0 < stop_chance.chance("QZSS", 0.6, 15, DAY) < 0.1


@pytest.mark.parametrize("name", sorted(SIX))
def test_the_chance_keeps_rising_past_the_design_life_and_never_reaches_1(name):
    chances = [stop_chance.chance(name, used, 10, DAY) for used in (0, 0.5, 1, 1.01, 2, 3.52, 10)]
    assert chances == sorted(chances) and len(set(chances)) == len(chances)
    assert 0 < chances[0] < 0.02 and chances[-1] < 1


def test_the_record_gives_back_the_stops_it_was_made_from():
    """The rate at each age, over all the time worked at that age, adds up to the stops counted (and the half added)."""
    for own in stop_chance.records(DAY).values():
        assert own["rate"] * own["worn"] == pytest.approx(own["stops"] + stop_chance.UNSEEN)


def test_the_yearly_figure_the_library_prints_is_the_rule_s_own_around_the_end_of_the_design_life():
    """It printed 15.7% for NavIC as "a year at the end of its design life", where the rule gives 16.4% for the 12 months
    after it (GPT's review, 27 Dec 2026). It is exact for the 12 months centred on that day, whatever the design life."""
    for name, own in stop_chance.records(DAY).items():
        for life in (3, 7, 10, 15):
            around = stop_chance.chance(name, 1 - 0.5 / life, life, DAY)
            assert around == pytest.approx(1 - math.exp(-own["rate"])), (name, life)


def test_a_stop_is_counted_from_its_day_and_not_before():
    before, after = date(2026, 4, 9), date(2026, 4, 19)
    assert stop_chance.records(before)["BeiDou"]["stops"] == 0 and stop_chance.records(after)["BeiDou"]["stops"] == 5


def test_a_constellation_with_no_record_has_no_chance():
    assert stop_chance.chance("Nobody", 1, 10, DAY) is None


def test_every_stop_has_a_source_and_a_day_after_its_launch():
    satellites = {row["svn"]: row for row in read_table(REGISTRY_SATELLITES_FILE)}
    lives = {row["block"] for row in read_table(REGISTRY_DESIGN_LIFE_FILE) if row["years"]}
    rows = read_table(REGISTRY_STOPS_FILE)
    assert list(rows[0]) == REGISTRY_STOPS_COLUMNS and len(_stops()) == len(rows)
    for row in rows:
        assert satellites[row["svn"]]["block"] in lives, row["svn"]   # else it is never counted
        assert row["name"] and row["what"] and row["source_name"] and row["source_link"].startswith("https://"), row["svn"]
        if row["stopped_on"]:
            assert launch_date(satellites[row["svn"]]["note"]) < date.fromisoformat(row["stopped_on"]), row["svn"]


@pytest.mark.coverage_gate   # the registry job skips this to open its proposal; the proposal's own Tests run keeps it
def test_a_satellite_whose_signal_id_was_withdrawn_is_in_the_record():
    """GCAT marks hardly any stop after February 2023: read alone it gave BeiDou none, and its five were missed."""
    lives = {row["block"] for row in read_table(REGISTRY_DESIGN_LIFE_FILE) if row["years"]}
    counted = {row["svn"] for row in read_table(REGISTRY_SATELLITES_FILE) if row["block"] in lives}
    newest = {}
    for row in sorted(read_table(REGISTRY_SIGNAL_IDS_FILE), key=lambda row: row["valid_from"]):
        newest[row["svn"]] = row["valid_to"]
    assert {svn for svn, ended in newest.items() if ended and svn in counted} - set(_stops()) == set()


@pytest.mark.coverage_gate
def test_a_glonass_satellite_stops_on_the_day_it_leaves_its_last_slot():
    """COSMOS 2425 was counted as working through 2019 on R27, an ID with no slot (GPT's review, 27 Dec 2026)."""
    left = {}
    for row in read_table(REGISTRY_SIGNAL_IDS_FILE):
        if row["svn"].startswith("R") and int(row["signal_id"][1:]) <= 24:
            left[row["svn"]] = max(left.get(row["svn"], ""), row["valid_to"][:10])
    stops = {svn: row["stopped_on"] for svn, row in _stops().items() if svn.startswith("R")}
    # COSMOS 2426: the IGS file keeps its ID until another satellite took it; Bern's file ends it eight weeks before
    assert {svn: day for svn, day in stops.items() if day != left[svn]} == {"R717": "2019-08-02"}


def test_a_gps_or_galileo_satellite_stops_on_the_day_its_operator_s_notices_give():
    """The first day of the outage it never came back from. Read off the IGS file's signal IDs, NAVSTAR 66 worked nine
    months too long and NAVSTAR 49 was gone two and a half years too early (checked 27 Dec 2026)."""
    notices = {"G041": ("2023-01-23", "NANU 2023006"), "G043": ("2026-04-24", "NANU 2026038"),
               "G045": ("2025-01-27", "NANU 2025010"), "G046": ("2020-11-10", "NANU 2020075"),
               "G047": ("2021-12-02", "NANU 2022001"), "G051": ("2026-01-08", "NANU 2026006"),
               "G054": ("2018-01-23", "NANU 2018009"), "G060": ("2020-03-09", "NANU 2020012"),
               "G063": ("2023-07-10", "NANU 2023044"), "E104": ("2014-05-27", "NAGU 2014014"),
               "E204": ("2017-12-08", "NAGU 2017045"),
               "E205": ("2025-10-27", "NAGU 2025040"), "E210": ("2023-04-30", "NAGU 2023032")}
    rows = _stops()
    assert {svn: rows[svn]["stopped_on"] for svn in notices} == {svn: day for svn, (day, _) in notices.items()}
    assert all(number in rows[svn]["source_name"] for svn, (_, number) in notices.items())
    assert {svn for svn, row in rows.items() if svn[0] == "G" and row["stopped_on"]} <= set(notices)


def test_a_row_that_names_the_next_signal_id_agrees_with_the_signal_id_record():
    """COSMOS 2460's row said it moved to R28 on the day it left R23; it took R28 twelve days later."""
    import csv
    import re
    began = {(row["svn"], row["signal_id"]): row["valid_from"][:10]
             for row in csv.DictReader(open("registry/signal_ids.csv", newline=""))}
    named = {svn: (row["stopped_on"], began[svn, found[1]]) for svn, row in _stops().items()
             if (found := re.search(r"signal ID to (R\d\d)", row["what"]))}
    assert len(named) >= 6 and all(left == start for left, start in named.values()), named


@pytest.mark.coverage_gate
def test_one_recorded_from_its_signal_id_has_not_been_given_one_back():
    """NAVSTAR 48 came back in 2023, two years after GCAT ended it. GLONASS IDs above R24 belong to no slot."""
    now = {row["svn"]: row["signal_id_now"] for row in read_table(REGISTRY_SATELLITES_FILE)}
    back = [svn for svn, row in _stops().items() if row["what"].startswith(("signal ID", "moved off", "unusable from")) and now[svn]
            and not (svn.startswith("R") and int(now[svn][1:]) > 24)]
    assert back == [] and "G044" not in _stops()


def test_the_rule_is_tested_on_past_years_with_no_departure_dated_later(monkeypatch):
    """A satellite that leaves in the last 12 months is counted as left, and changes no year's expectation: each year
    starts from the departures dated before it."""
    today = date(2026, 12, 26)
    before = stop_chance.tested(today)
    assert before["since"] == 2008 and before["left"] == 53 and 0.75 < before["left"] / before["expected"] < 1.25

    satellites = list(stop_chance._counted())
    at = next(i for i, (name, _, launched, ended) in enumerate(satellites)
              if name == "GPS" and launched < date(2020, 1, 1) and ended is None)
    satellites[at] = (*satellites[at][:3], date(2026, 12, 20))
    monkeypatch.setattr(stop_chance, "_counted", lambda: satellites)
    stop_chance.records.cache_clear(), stop_chance.tested.cache_clear()
    try:
        after = stop_chance.tested(today)
    finally:
        stop_chance.records.cache_clear(), stop_chance.tested.cache_clear()
    assert after["left"] == before["left"] + 1 and after["expected"] == pytest.approx(before["expected"])
