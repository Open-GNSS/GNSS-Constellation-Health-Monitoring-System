"""Longitude drift is how fast the satellite's mean longitude changes, not how far its turns a day are from one a sidereal day.

The expected drift never comes from the function under test: it is read from the satellite's positions, as the change
of its 24-hour mean longitude over one month (27.3 days, so the Moon's pull averages out) centred on the record.
"""
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from analysis import burn_context
from analysis.burn_context import longitude_series, wrap180
from analysis.drift_analysis import calculate_longitudinal_drift
from analysis.mean_longitude import mean_longitude_of
from config.config import GEOSYNC_MEAN_MOTION
from tests.fixtures.make_orbit_history import DRIFT_PER_KM, _gmst_deg, _slot_accel, _tle_lines

START = datetime(2026, 1, 1, tzinfo=timezone.utc)
MONTH = timedelta(days=27.32)
RAAN, ARGP = 100.0, 0.0


def lines(epoch, lon, motion, inc=0.1, ecc=3e-4, argp=ARGP):
    """The element set of a satellite whose mean longitude is `lon` at `epoch` and that makes `motion` turns a day."""
    return _tle_lines(42917, epoch, inc, RAAN, argp, (lon + _gmst_deg(epoch) - RAAN - argp) % 360.0, motion, ecc)


def from_positions(element_set, epoch):
    """Degrees a day east, from where the satellite is over the ground half a month before and after `epoch`."""
    later, earlier = (mean_longitude_of(*element_set, epoch + timedelta(hours=12) + s * MONTH / 2) for s in (1, -1))
    return float(wrap180(later - earlier)) / (MONTH.total_seconds() / 86400)


# How far a satellite at exactly one turn a sidereal day moves along the belt anyway: its node and perigee turn.
OWN_TURNING = from_positions(lines(START, 127.0, GEOSYNC_MEAN_MOTION), START)


def records(lon0, drift0, hours, burns=()):
    """One satellite's records at `hours` after START: drifting at drift0, pulled by the Earth's oval equator, its drift
    stepped by each burn (hour, degrees a day). Mean motion is what gives that drift; longitude is its integral."""
    lon, drift, last, rows, left = lon0, drift0, 0.0, [], list(burns)
    for hour in hours:
        while left and left[0][0] <= hour:
            days = (left[0][0] - last) / 24
            lon, drift, last = lon + drift * days, drift + _slot_accel(lon0) * days + left[0][1], left[0][0]
            left.pop(0)
        days = (hour - last) / 24
        lon, drift, last = lon + drift * days, drift + _slot_accel(lon0) * days, hour
        epoch = START + timedelta(hours=float(hour))
        one, two = lines(epoch, lon, GEOSYNC_MEAN_MOTION + (drift - OWN_TURNING) / 360)
        rows.append({"EPOCH": epoch.replace(tzinfo=None), "true": drift, "TLE_LINE1": one, "TLE_LINE2": two,
                     "RA_OF_ASC_NODE": two[17:25], "ARG_OF_PERICENTER": two[34:42], "MEAN_ANOMALY": two[43:51]})
    frame = pd.DataFrame(rows)
    frame["drift"] = [calculate_longitudinal_drift(a, b) for a, b in zip(frame["TLE_LINE1"], frame["TLE_LINE2"])]
    return frame


@pytest.mark.parametrize("name, lon, inc, ecc, argp", [
    ("QZS-3, geostationary", 127.0, 0.1, 3e-4, 0.0), ("IRNSS-1C, inclined 7 degrees", 83.0, 7.0, 2e-3, 180.0),
    ("NavIC, inclined 29 degrees", 55.0, 29.0, 2e-3, 180.0), ("QZSS, quasi-zenith", 139.0, 41.0, 0.075, 270.0),
    ("BeiDou-3, inclined 55 degrees", 118.0, 55.0, 3e-3, 200.0)])
def test_one_record_gives_the_drift_the_satellite_shows_over_the_ground(name, lon, inc, ecc, argp):
    element_set = lines(START, lon, GEOSYNC_MEAN_MOTION, inc, ecc, argp)
    assert calculate_longitudinal_drift(*element_set) == pytest.approx(from_positions(element_set, START), abs=0.0025)


def test_a_geostationary_satellite_at_one_turn_a_sidereal_day_still_moves_east():
    """What the turns alone could not show: 0.005 to 0.010 degrees a day, a tenth to a fifth of the limit."""
    assert 0.005 < OWN_TURNING < 0.010
    assert calculate_longitudinal_drift(*lines(START, 127.0, GEOSYNC_MEAN_MOTION)) == pytest.approx(OWN_TURNING, abs=0.0015)


def test_a_year_in_its_slot_adds_up_to_the_longitude_change():
    """QZS-3's year: a manoeuvre about every 3 weeks holds it within 0.1 degrees. The old formula summed to 3 degrees west."""
    pull = _slot_accel(127.0)
    period = 21 * 24
    burns = [(period * (k + 1), -pull * 21) for k in range(17)]
    year = records(127.0, -pull * 21 / 2, np.arange(0, 365 * 24, 6), burns)
    longitude = np.degrees(np.unwrap(np.radians(longitude_series(year))))
    assert np.ptp(longitude) < 0.2                                 # it never left its slot
    summed = float((year["drift"] * 0.25).sum())
    assert summed == pytest.approx(longitude[-1] - longitude[0], abs=0.5)


def test_the_first_record_after_a_manoeuvre_shows_the_new_drift_and_the_last_before_it_the_old():
    burn = 5 * 24 + 1
    near = records(127.0, -0.03, np.arange(0, 10 * 24, 6), [(burn, 0.06)])
    after = near["EPOCH"] > pd.Timestamp(START.replace(tzinfo=None)) + pd.Timedelta(hours=burn)
    assert near["drift"].to_numpy() == pytest.approx(near["true"].to_numpy(), abs=0.002)
    assert near.loc[~after, "drift"].iloc[-1] < -0.02 and near.loc[after, "drift"].iloc[0] > 0.02


def test_a_gap_in_the_records_does_not_reach_the_drift_either_side_of_it():
    every = np.arange(0, 60 * 24, 8)
    whole = records(127.0, 0.02, every)
    kept = (every < 10 * 24) | (every > 50 * 24)
    with_gap = records(127.0, 0.02, every[kept])
    assert with_gap["drift"].to_numpy() == pytest.approx(whole.loc[kept, "drift"].to_numpy(), abs=2e-4)


@pytest.mark.parametrize("drift", [0.05, -0.05])
def test_crossing_180_degrees_does_not_jump(drift):
    """QZS-7 is kept near 185 degrees east, which is 175 west."""
    crossing = records(180.0 - drift * 5, drift, np.arange(0, 10 * 24, 6))
    assert len(set(np.sign(wrap180(longitude_series(crossing))))) == 2     # it does cross
    assert crossing["drift"].to_numpy() == pytest.approx(crossing["true"].to_numpy(), abs=0.002)


def test_a_transfer_orbit_counts_its_whole_turns():
    """A new satellite before it is raised: 2.2 turns a day is 431 degrees a day along the belt, not 71."""
    assert calculate_longitudinal_drift(*lines(START, 60.0, 2.2, 19.0, 0.73)) == pytest.approx(431, abs=2)


@pytest.mark.parametrize("missing", [None, float("nan"), "", "damaged"])
def test_no_usable_element_set_is_no_drift(missing):
    assert np.isnan(calculate_longitudinal_drift(missing, missing))


def test_every_place_that_shows_the_drift_gives_the_same_number_east_positive():
    from analysis.history_run import load_orbit_history_as_dataframes
    from config.config import NAVIK_SATS
    from ui.figures.slot_rows import last_known_position

    for frame in load_orbit_history_as_dataframes("navic", NAVIK_SATS):
        newest = frame.iloc[-1]
        drift = calculate_longitudinal_drift(newest["TLE_LINE1"], newest["TLE_LINE2"])
        assert newest["LonDrift_deg_per_day"] == drift
        seen = last_known_position([{**newest, "EPOCH": newest["EPOCH"].isoformat()}])
        assert seen["drift_deg_per_day"] == drift
        _, _, drifts = burn_context.position_records(frame, newest["satellite"])
        assert drifts[-1] == drift


def test_a_satellite_above_the_belt_drifts_west_in_words():
    from ui.orbit_section import _left_words, set_aside_positions
    from analysis.history_run import load_orbit_history_as_dataframes

    [frame] = load_orbit_history_as_dataframes("navic", {"IRNSS-1D": 40547})
    seen = set_aside_positions({"IRNSS-1D"}, frame)["IRNSS-1D"]
    assert seen["drift_deg_per_day"] < -8
    assert "km above the belt, drifting 8.5 degrees a day west" in _left_words(seen)


def test_a_drift_we_do_not_have_is_left_out_of_the_score_not_scored_as_critical():
    from analysis.health_assessment import assess_satellite_health_with_drift
    from analysis.history_run import _detect, load_orbit_history_as_dataframes
    from config.config import DEFAULT_PARAMS as P

    [frame] = load_orbit_history_as_dataframes("navic", {"IRNSS-1C": 40269})
    frame.loc[frame.index[-1], "LonDrift_deg_per_day"] = np.nan
    found = _detect(frame, P)
    health = assess_satellite_health_with_drift(
        "IRNSS-1C", frame, found[found["MANEUVER"]], P["inclination_tolerance"], P["min_maneuvers_per_month"],
        P["max_maneuvers_per_month"], P["maneuver_uniformity_threshold"], P["drift_tolerance_gso"])
    assert health["_drift_score"] is None and health["Current Drift (°/day)"] == "N/A"


def test_a_history_without_element_sets_is_still_scored_without_a_drift(monkeypatch):
    """Old-format records: no satellite gets a drift, and the other parts are scored as before."""
    from analysis import history_run

    whole = history_run.load_orbit_history

    def without(constellation):
        history = whole(constellation)
        return {**history, "satellites": {name: [{k: v for k, v in row.items() if not k.startswith("TLE_LINE")} for row in rows]
                                          for name, rows in history["satellites"].items()}}

    now = datetime(2026, 10, 1, 12, tzinfo=timezone.utc)
    monkeypatch.setattr(history_run, "load_orbit_history", without)
    health = history_run.assess_constellation("NavIC", now)["health"]
    assert len(health) and health["_drift_score"].isna().all() and health["Overall Score"].notna().all()


def test_the_earlier_apps_drift_table_leaves_out_a_satellite_without_a_drift():
    """No comparison with NaN is true, so assess_drift_health would call it critical."""
    source = (Path(__file__).resolve().parent.parent / "app.py").read_text()
    table = source.split("### Longitudinal Drift Analysis")[1].split("assess_drift_health(")[0]
    assert "pd.notna(sat_df['LonDrift_deg_per_day'].iloc[-1])" in table
