"""A new satellite on its way to its slot is told apart from a failing one by its own orbit records. No network."""
import datetime as dt
import json
import shutil
from pathlib import Path

import pandas as pd

from analysis import commissioning
from analysis.history_run import assess_constellation
from data import orbit_history

FIXTURES = Path(__file__).resolve().parent / "fixtures"

NOW = dt.datetime(2026, 11, 6, 14, 0, tzinfo=dt.timezone.utc)
TRANSFER = (0.74, 2.14, 0.0)     # eccentricity, revolutions a day, drift along the belt (not meaningful yet)
DRIFTING = (0.005, 0.9965, -2.25)
PARKED = (0.0005, 1.0027, 0.01)
MEDIUM = (0.0006, 1.86, 40.0)    # a medium Earth orbit satellite: nowhere near the belt, and settled for its orbit


def history(name, *stages):
    """One record a day from `stages`: (first day, (eccentricity, motion, drift)) pairs, to 5 Nov."""
    days = pd.date_range("2026-10-30", "2026-11-05", freq="D")
    rows = []
    for day in days:
        state = [s for start, s in stages if day >= pd.Timestamp(start)][-1]
        rows.append({"satellite": name, "EPOCH": day, "ECCENTRICITY": str(state[0]), "MEAN_MOTION": state[1],
                     "LonDrift_deg_per_day": state[2]})
    return pd.DataFrame(rows)


def test_a_new_satellite_still_drifting_is_on_its_way():
    frame = history("NEW", ("2026-10-30", TRANSFER), ("2026-11-02", DRIFTING))

    assert list(commissioning.moving_to_slot(frame, NOW)) == ["NEW"]
    assert commissioning.commissioned_on(frame, "NEW") is None   # not parked yet


def test_once_parked_it_is_scored_and_only_its_burn_pattern_waits_while_it_settles():
    frame = history("NEW", ("2026-10-30", TRANSFER), ("2026-11-02", DRIFTING), ("2026-11-04", PARKED))
    settled = dt.datetime(2026, 12, 5, tzinfo=dt.timezone.utc)   # 31 days after it parked

    # parked two days ago: scored now; only its burn pattern waits, until 30 days after it parked (5 Dec, 4 Dec 2026)
    assert commissioning.moving_to_slot(frame, NOW) == {}
    assert commissioning.settling_in(frame, NOW) == {"NEW": pd.Timestamp("2026-12-04")}
    assert commissioning.settling_in(frame, settled) == {}
    assert commissioning.commissioned_on(frame, "NEW") == pd.Timestamp("2026-11-04")


def test_a_satellite_parked_after_the_allowed_days_still_has_its_burn_pattern_held():
    """QZS-7: first record 10 Aug 2026, parked 3 Nov, so past COMMISSIONING_DAYS while only days settled."""
    frame = history("QZS-7", ("2026-10-30", DRIFTING), ("2026-11-03", PARKED))
    first_plus_95 = dt.datetime(2027, 2, 2, tzinfo=dt.timezone.utc)   # 95 days after its first record, 91 after parking

    assert list(commissioning.settling_in(frame, dt.datetime(2026, 11, 8, tzinfo=dt.timezone.utc))) == ["QZS-7"]
    assert commissioning.settling_in(frame, first_plus_95) == {} and commissioning.moving_to_slot(frame, first_plus_95) == {}


def test_a_satellite_that_was_parked_from_its_first_record_has_nothing_to_skip():
    frame = history("OLD", ("2026-10-30", PARKED))

    assert commissioning.moving_to_slot(frame, NOW) == {}
    assert commissioning.commissioned_on(frame, "OLD") is None


def test_a_medium_earth_orbit_satellite_is_never_judged_by_the_belt():
    assert commissioning.moving_to_slot(history("MEO", ("2026-10-30", MEDIUM)), NOW) == {}


def test_a_satellite_not_parked_after_the_allowed_days_is_scored_like_any_other():
    late = dt.datetime(2027, 2, 15, tzinfo=dt.timezone.utc)   # 108 days after its first record
    assert commissioning.moving_to_slot(history("STRANDED", ("2026-10-30", DRIFTING)), late) == {}


def test_nvs_03_is_on_its_way_and_out_of_the_scores_and_the_burns(monkeypatch, tmp_path):
    # Synthetic NavIC data plus synthetic NVS-03 commissioning records (tests/fixtures/nvs03_gp_rows.json).
    shutil.copytree(FIXTURES / "orbit_history", tmp_path / "data")
    monkeypatch.setattr(orbit_history, "HISTORY_DIR", tmp_path / "data")
    path = orbit_history.get_data_file_path("navic", "gp_history")
    assert path is not None
    history = json.loads(path.read_text())
    history["satellites"]["NVS-03"] = json.loads((FIXTURES / "nvs03_gp_rows.json").read_text())
    path.write_text(json.dumps(history))

    result = assess_constellation("NavIC", NOW)

    assert list(result["moving"]) == ["NVS-03"]
    assert "NVS-03" not in set(result["health"]["Satellite"])
    assert "NVS-03" not in set(result["burns"]["satellite"])
    assert "IRNSS-1B" in set(result["health"]["Satellite"])   # the working ones are scored as before


def test_a_new_satellites_stage_is_said_in_words_on_its_way_or_newly_parked():
    from analysis.commissioning import NEWLY_PARKED, ON_ITS_WAY, stage

    transfer = pd.DataFrame([{"satellite": "NEW-1", "EPOCH": pd.Timestamp("2026-11-01"), "ECCENTRICITY": 0.7,
                              "MEAN_MOTION": 2.2, "LonDrift_deg_per_day": 0.0}])
    parked = pd.DataFrame([{"satellite": "NEW-2", "EPOCH": pd.Timestamp("2026-11-01"), "ECCENTRICITY": 0.001,
                            "MEAN_MOTION": 1.0027, "LonDrift_deg_per_day": 0.01}])
    assert stage(transfer, "NEW-1") == ON_ITS_WAY and stage(parked, "NEW-2") == NEWLY_PARKED


def test_a_new_satellites_note_says_when_it_will_be_scored_so_it_ends_on_its_own():
    import pandas as pd
    from analysis.commissioning import COMMISSIONING_DAYS, SETTLING_DAYS, when_scored

    def rows(name, under_way_days, settled_days):
        start = pd.Timestamp("2026-10-01")
        moving = [(0.5, 1.0027, 2.0)] * under_way_days
        settled = [(0.001, 1.0027, 0.0)] * settled_days
        return [{"satellite": name, "EPOCH": start + pd.Timedelta(days=i), "ECCENTRICITY": e, "MEAN_MOTION": m,
                 "LonDrift_deg_per_day": d} for i, (e, m, d) in enumerate(moving + settled)]

    history = pd.DataFrame(rows("PARKED", 5, 10) + rows("UNDERWAY", 5, 0))
    assert when_scored(history, "PARKED", "2026-10-01") == (
        f"at its slot since 6 Oct 2026, scored from {6 + SETTLING_DAYS - 31} Nov 2026")
    assert when_scored(history, "UNDERWAY", "2026-10-01") == (
        f"on its way to its slot, scored {SETTLING_DAYS} days after it parks, or from 30 Dec 2026 if it is still on its "
        "way then")
    assert COMMISSIONING_DAYS == 90


def test_the_manoeuvres_that_raised_a_new_satellite_are_kept_apart_from_station_keeping():
    """NVS-03, 4 Dec 2026: the page said "no burn found in 33 days" of a satellite raised from a transfer orbit three
    weeks before. Its raising and drift-stop manoeuvres are found, kept in their own list, and never in burns()."""
    from analysis.history_run import DEFAULT_PARAMS, burns, commissioning_burns

    days = pd.date_range("2026-10-30", "2026-11-20", freq="D")
    raised = pd.Timestamp("2026-11-03")
    frame = pd.DataFrame([{"satellite": "NEW", "EPOCH": day, "LonDrift_deg_per_day": 0.01,
                           "ECCENTRICITY": 0.74 if day < raised else 0.002, "MEAN_MOTION": 2.14 if day < raised else 1.0027,
                           "SEMIMAJOR_AXIS": 25414.0 if day < raised else 42164.0 + 0.1 * (day - raised).days,
                           "INCLINATION": 20.7 if day < raised else 29.9} for day in days])
    when = dt.datetime(2026, 11, 20, tzinfo=dt.timezone.utc)
    assert list(commissioning.settling_in(frame, when)) == ["NEW"]   # parked 3 Nov, still settling in
    moving = commissioning.moving_to_slot(frame, when)                 # but no longer on its way: {}

    found = commissioning_burns(frame, DEFAULT_PARAMS, moving)
    assert set(found["kind"]) == {"east-west", "north-south"} and (found["parked"] == raised).all()
    assert pd.Timestamp(found["window_end"].min()) == raised and (found["d_sma_km"] > 1000).all()
    assert burns(frame, DEFAULT_PARAMS, moving).empty   # not station-keeping: nothing to score
    # once it has settled in, the same manoeuvres stay out of the station-keeping list and in this one
    assert burns(frame, DEFAULT_PARAMS).empty and len(commissioning_burns(frame, DEFAULT_PARAMS)) == len(found)


def test_a_settling_satellite_is_scored_on_every_part_but_its_burn_pattern():
    """5 Dec 2026: NVS-03, parked 13 Nov and declared operational 4 Dec, was left out of every section for 30 days.
    Only the burn pattern needs those days: upkeep and regularity are held, the score comes from the other parts."""
    from analysis.health_assessment import assess_satellite_health_with_drift

    days = pd.date_range("2026-11-13", "2026-12-04", freq="D")
    sat = pd.DataFrame({"EPOCH": days, "INCLINATION": 29.9, "ECCENTRICITY": 0.0018, "SEMIMAJOR_AXIS": 42164.0,
                        "MEAN_MOTION": 1.0027, "LonDrift_deg_per_day": 0.001})
    none = pd.DataFrame(columns=["EPOCH", "EW_MANEUVER", "NS_MANEUVER"])
    args = ("NVS-03", sat, none, 1.0, 1, 8, 0.8)
    held = assess_satellite_health_with_drift(*args, pattern_held_until="2026-12-13")
    scored = assess_satellite_health_with_drift(*args)
    assert held["_maintenance_score"] is None and held["_uniformity_score"] is None
    assert scored["_uniformity_score"] == 0   # with no manoeuvres yet the burn pattern would drag the score down
    assert held["Overall Score"] > scored["Overall Score"]
