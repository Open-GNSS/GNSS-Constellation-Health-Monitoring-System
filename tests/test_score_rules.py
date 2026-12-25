"""The score rules in one place, checked at the edges that matter."""

import pandas as pd
import pytest

from analysis import health_assessment, score_rules
from ui import surfaces


@pytest.mark.parametrize("score, word", [
    (80, "Healthy"), (79.9, "Fair"), (60, "Fair"),
    (59.9, "Degraded"), (40, "Degraded"), (39.9, "Critical"),
])
def test_status_word_at_the_band_edges(score, word):
    assert score_rules.status_word(score) == word


@pytest.mark.parametrize("inclination, constellation, orbit", [
    (9.99, "NavIC", "GEO"),
    (10.0, "NavIC", "IGSO"),
    (10.0, "QZSS", "QZO"),
    (None, "QZSS", "Unclassified"),
])
def test_orbit_type_at_the_tilt_edges(inclination, constellation, orbit):
    assert score_rules.orbit_type(inclination, constellation) == orbit


@pytest.mark.parametrize("deviation, orbit, score", [
    (0.5, "GEO", 100),
    (1.0, "GEO", 70),
    (2.0, "GEO", 40),
    (5.0, "IGSO", 100),
    (10.0, "IGSO", 60),
])
def test_longitude_score_at_its_edges(deviation, orbit, score):
    assert score_rules.longitude_score(deviation, orbit) == score


def test_surfaces_band_and_score_rules_agree_on_the_same_score():
    tone = {"Healthy": "ok", "Fair": "warn", "Degraded": "bad", "Critical": "bad"}
    for score in (80, 79.9, 60, 59.9, 40, 39.9):
        assert surfaces.band(score) == tone[score_rules.status_word(score)]


def test_qzss_default_inclination_tolerance_is_four_degrees():
    assert score_rules.default_inclination_tolerance("QZSS") == 4.0
    assert score_rules.default_inclination_tolerance("NavIC") == 1.0


def _manoeuvres(days, end, north_south=()):
    """analyze_maneuver_pattern() for manoeuvres on these days of a year, read on day `end`."""
    start = pd.Timestamp("2026-01-01")
    events = pd.DataFrame([{"EPOCH": start + pd.Timedelta(days=day), "EW_MANEUVER": day not in north_south,
                            "NS_MANEUVER": day in north_south} for day in days])
    return health_assessment.analyze_maneuver_pattern(events, start, start + pd.Timedelta(days=end)), start


def test_the_last_manoeuvre_is_the_newest_of_either_kind_and_the_interval_the_usual_one():
    read, start = _manoeuvres([90, 0, 10, 20, 30], 95, north_south=[10, 90])   # in no order, as a merged table may be
    assert read["last_maneuver_date"] == start + pd.Timedelta(days=90) and read["days_since_last_maneuver"] == 5
    assert read["expected_interval_days"] == 10   # 10, 10, 10 and 60 days apart: one long gap is not the rhythm


@pytest.mark.parametrize("since, part", [(9, 100), (12, 90), (18, 60), (25, 30), (31, 0)])
def test_the_longer_a_manoeuvre_is_overdue_the_less_upkeep_scores(since, part):
    """Every 10 days, then none for `since` days. East-west counts 0.6 and north-south 0.4; with no manoeuvre of the
    other kind that one counts 50 (east-west) or 70 (north-south)."""
    days = [0, 10, 20, 30]
    assert _manoeuvres(days, 30 + since)[0]["maintenance_score"] == pytest.approx(0.6 * part + 0.4 * 70)
    assert _manoeuvres(days, 30 + since, north_south=days)[0]["maintenance_score"] == pytest.approx(0.6 * 50 + 0.4 * part)
