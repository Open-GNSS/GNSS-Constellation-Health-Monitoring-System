"""The Geometry page: its numbers (ui/geometry_data.py), its pictures and grids (ui/figures/geometry.py), and the page."""
import json
import re
from datetime import datetime, timedelta, timezone
from html import escape, unescape
from pathlib import Path
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd
import pytest
import streamlit as st

from analysis.dop_calculations import parse_tle_data
from analysis.raan_analysis import analyze_raan_spacing
from analysis import history_run, score_rules
from config.config import (BEIDOU3_SATS, BEIDOU3_SERVICE_REQUIREMENTS, CHINA_KEY_POINTS, GEO_NOMINAL_ALTITUDE,
                           NAVIK_SERVICE_REQUIREMENTS, QZSS_SERVICE_REQUIREMENTS, R_EARTH)
from data.orbit_history import load_orbit_history
from conftest import ALL_IN_SERVICE
from test_dashboard_shell import (_compare, _on, celestrak_answers_with_nothing_new, htmls,  # noqa: F401 (fixtures)
                                  run, segmented_controls_rerun, wheel)
from ui import geometry_data as gd
from ui import geometry_settings as gs
from ui import measures, palette, shell, systems
from ui.figures import geometry as gf
from ui.signal_settings import CIVIL_BANDS, SIGNALS

WHEN = datetime(2026, 10, 4, 6, 0, tzinfo=timezone.utc)   # just after the history element sets
MASK = 5
INDIA = ZoneInfo("Asia/Kolkata")


@pytest.fixture(autouse=True)
def geometry_with_every_satellite_in_service(monkeypatch):
    """Default Geometry runs count every satellite the page does not set aside."""
    from almanac import snapshot as almanac_snapshot

    monkeypatch.setattr(almanac_snapshot, "read_for_page",
                        lambda now=None: {"snapshot": ALL_IN_SERVICE, "live": True, "error": None})


def _navic_operating_snapshot(monkeypatch):
    """NavIC snapshot matching the former INACTIVE_SATELLITES hand list (four in service)."""
    from almanac import snapshot as almanac_snapshot

    active, inactive = ("I002", "I009", "I010", "I012"), ("I003", "I004", "I005", "I006", "I007")
    decisions = [{"entity": svn, "kind": "operating_status", "value": "in service"} for svn in active]
    decisions += [{"entity": svn, "kind": "operating_status", "value": "not usable"} for svn in inactive]
    monkeypatch.setattr(almanac_snapshot, "read_for_page", lambda now=None: {
        "snapshot": {"satellites": [], "decisions": decisions}, "live": True, "error": None,
    })


@pytest.fixture(scope="module")
def beidou():
    history = (load_orbit_history("beidou3") or {}).get("satellites") or {}
    blocks = []
    for sat_name in BEIDOU3_SATS:
        rows = history.get(sat_name) or []
        if not rows:
            continue
        newest = max(rows, key=lambda row: row["EPOCH"])
        if newest.get("TLE_LINE1") and newest.get("TLE_LINE2"):
            blocks.append(f"{sat_name}\n{newest['TLE_LINE1']}\n{newest['TLE_LINE2']}")
    return parse_tle_data("\n".join(blocks), BEIDOU3_SATS)


TYPES = {"BeiDou-3 G1": "GEO", "BeiDou-3 G2": "GEO", "BeiDou-3 G3": "GEO", "BeiDou-3 G4": "GEO",
         "BeiDou-3 I1": "IGSO", "BeiDou-3 I2": "IGSO", "BeiDou-3 I3": "IGSO"}


# ---- numbers ----

def test_a_dop_row_per_place_with_the_values_in_order(beidou):
    rows = gd.dop_rows(beidou, CHINA_KEY_POINTS, WHEN, MASK)

    assert [r["place"] for r in rows] == list(CHINA_KEY_POINTS)
    for r in rows:
        assert 4 <= r["seen"] <= len(beidou)
        assert r["GDOP"] >= r["PDOP"] >= max(r["HDOP"], r["VDOP"])


def test_civil_band_names_are_signal_names():
    for letter, bands in CIVIL_BANDS.items():
        declared = {name for _, _, name in SIGNALS[letter]}
        assert set(bands) <= declared


def test_dual_frequency_counts_two_civil_bands_and_skips_bad_rows():
    assert gd.dual_frequency({}) is None
    payload = {"satellites": [
        {"satellite": "NavIC-1", "signal_id": "I01", "signals": {"L5": ["IISC"]}},
        {"satellite": "GPS-1", "signal_id": "G01", "signals": {"L1 C/A": ["IISC"], "L2 P(Y)": ["IISC"]}},
        {"satellite": "GPS-2", "signal_id": "G02", "signals": {"L1 C/A": ["IISC"], "L2C": ["IISC"]}},
        {"satellite": "BDS-1", "signal_id": "C01", "signals": {"B1I": ["IISC"], "B1C": ["IISC"]}},
        {"satellite": "BDS-2", "signal_id": "C02", "signals": {"B1I": ["IISC"], "B3I": ["IISC"]}},
        "not a row",
        {"no satellite key": True},
        {"satellite": "GPS-3", "signal_id": 7, "signals": [{"L1 C/A": [], "L2C": []}]},   # malformed: skipped (Grok)
    ]}
    dual = gd.dual_frequency(payload)
    assert dual == {"GPS-2", "BDS-2"}
    # a satellite heard under two signal IDs that day: its bands from both rows count together (Grok)
    assert gd.dual_frequency({"satellites": [{"satellite": "GPS-4", "signal_id": "G04", "signals": {"L1 C/A": []}},
                                             {"satellite": "GPS-4", "signal_id": "G33", "signals": {"L5": []}}]}) == {"GPS-4"}
    # a published file of the wrong shape reads as unreadable, never as a crash (DeepSeek)
    assert gd.dual_frequency({"satellites": None}) is None and gd.dual_frequency([]) is None
    # QZSS L6 is an open civil band (DeepSeek); L1S is augmentation
    assert gd.dual_frequency({"satellites": [{"satellite": "QZS-2", "signal_id": "J02", "signals": {"L1 C/A": [], "L6": []}},
                                             {"satellite": "QZS-3", "signal_id": "J03", "signals": {"L1C": [], "L1S": []}}]}) == {"QZS-2"}


def test_dop_rows_carry_the_layout_and_no_metres(beidou):
    # metres come from the daily position-error file (ui/uere_data.py), never PDOP × a constant
    row = gd.dop_rows(beidou, {"Capital (Beijing)": CHINA_KEY_POINTS["Capital (Beijing)"]}, WHEN, MASK)[0]

    assert row["PDOP"] is not None and "metres" not in row and "ground_metres" not in row


def test_too_few_satellites_give_no_values(beidou):
    three = dict(list(beidou.items())[:3])

    row = gd.dop_rows(three, {"Beijing": CHINA_KEY_POINTS["Capital (Beijing)"]}, WHEN, MASK)[0]

    assert row["seen"] <= 3 and all(row[k] is None for k in gd.DOP_KEYS)


def test_the_series_steps_through_the_last_day(beidou):
    series = gd.dop_series(beidou, 39.9, 116.4, WHEN, MASK)

    assert len(series) == gs.TREND_HOURS * 60 // gs.TREND_STEP_MINUTES + 1
    assert series["time"].iloc[-1] == WHEN and series["GDOP"].notna().all()


def test_sky_frames_hold_only_satellites_above_the_mask(beidou):
    frames = gd.sky_frames(beidou, 39.9, 116.4, WHEN, MASK)

    assert len(frames) == gs.SKY_HOURS * 60 // gs.SKY_STEP_MINUTES + 1
    assert all(el > MASK for f in frames for _, _, el in f["satellites"])
    assert {n for n, _, _ in frames[0]["satellites"]} <= set(beidou)


class _Unplaceable:
    """A satellite whose position cannot be worked out: calculate_satellite_position skips it."""
    def __sub__(self, other):
        raise ValueError("no position")


def test_a_satellite_without_a_position_does_not_shift_the_others(beidou):
    alone = gd.sky_frames(beidou, 39.9, 116.4, WHEN, MASK, hours=0)[0]["satellites"]

    with_broken = gd.sky_frames({"Broken": _Unplaceable(), **beidou}, 39.9, 116.4, WHEN, MASK, hours=0)[0]["satellites"]

    assert with_broken == alone


def test_a_geostationary_track_stays_near_its_slot(beidou):
    tracks, here = gd.ground_tracks(beidou, WHEN, gs.TRACK_WINDOWS[0])

    track = tracks["BeiDou-3 G2"]
    assert max(abs(x) for x in track["lat"]) < 5 and max(track["lon"]) - min(track["lon"]) < 5
    assert all(35_000 < h < 36_500 for h in track["height"]) and track["time"][0] == WHEN
    assert set(here) == set(beidou)


class _Made:
    """A made-up satellite whose elevation at one place is set by hand: elevation(minutes after WHEN) in degrees."""
    def __init__(self, elevation):
        self.elevation = elevation

    def __sub__(self, observer):
        return self

    def at(self, t):
        self.minutes = [(d - WHEN).total_seconds() / 60 for d in t.utc_datetime()]
        return self

    def altaz(self):
        return (SimpleNamespace(degrees=np.array([self.elevation(m) for m in self.minutes])),)


def test_view_windows_find_each_stretch_above_the_mask():
    made = {"rises": _Made(lambda m: 10 if m >= 150 else 0), "sets": _Made(lambda m: 20 if m < 61 else 0),
            "twice": _Made(lambda m: 20 if m < 30 or 100 <= m < 200 else 0),
            "always": _Made(lambda m: 40), "never": _Made(lambda m: -5), "at the mask": _Made(lambda m: MASK)}

    rows = {r["satellite"]: r for r in gd.view_windows(made, 0, 0, WHEN, MASK)}
    at = lambda minutes: WHEN + timedelta(minutes=minutes)   # noqa: E731
    end = at(gs.NEXT_HOURS * 60)

    assert rows["rises"]["windows"] == [(at(150), end)] and not rows["rises"]["in_view"]
    assert rows["sets"]["windows"] == [(WHEN, at(61))] and rows["sets"]["in_view"]   # to the first step below the mask
    assert rows["twice"]["windows"] == [(WHEN, at(30)), (at(100), at(200))]
    assert rows["always"]["windows"] == [(WHEN, end)] and rows["always"]["in_view"]
    assert rows["never"]["windows"] == [] and not rows["never"]["in_view"]
    assert rows["at the mask"]["windows"] == []   # exactly on the mask is not above it
    assert gd.next_rise(rows["rises"]) == at(150) and gd.next_rise(rows["twice"]) == at(100)
    assert gd.next_rise(rows["sets"]) is None and gd.next_rise(rows["never"]) is None   # a set one does not rise again in the day
    assert [name for name, row in rows.items() if row["throughout"]] == ["always"]   # it neither rises nor sets in the span


def test_a_pass_before_now_is_drawn_but_never_the_next_rise():
    made = {"was up": _Made(lambda m: 20 if -120 <= m < -60 else 0), "up": _Made(lambda m: 20 if -30 <= m < 30 else 0)}
    at = lambda minutes: WHEN + timedelta(minutes=minutes)   # noqa: E731

    rows = {r["satellite"]: r for r in gd.view_windows(made, 0, 0, WHEN, MASK, hours=2, before_hours=3)}

    assert rows["was up"]["windows"] == [(at(-120), at(-60))] and not rows["was up"]["in_view"]
    assert gd.next_rise(rows["was up"], WHEN) is None and rows["up"]["in_view"] and rows["up"]["windows"] == [(at(-30), at(30))]
    assert [r["satellite"] for r in gd.timeline_order(list(rows.values()), WHEN)] == ["up", "was up"]


def test_view_windows_for_real_satellites_stay_inside_the_day(beidou):
    rows = gd.view_windows(beidou, 39.9, 116.4, WHEN, MASK)

    assert {r["satellite"] for r in rows} == set(beidou)
    end = WHEN + timedelta(hours=gs.NEXT_HOURS)
    assert all(WHEN <= a <= b <= end for r in rows for a, b in r["windows"])
    geo = [r for r in rows if r["satellite"].startswith("BeiDou-3 G")]
    assert all(len(r["windows"]) <= 1 for r in geo)   # geostationary: up all day or never


def test_the_timeline_puts_those_in_view_first_then_by_the_next_rise_and_never_last():
    at = lambda hours: WHEN + timedelta(hours=hours)   # noqa: E731
    rows = [{"satellite": "never", "in_view": False, "windows": []},
            {"satellite": "late", "in_view": False, "windows": [(at(5), at(8))]},
            {"satellite": "soon", "in_view": False, "windows": [(at(1), at(3)), (at(20), at(22))]},
            {"satellite": "sets late", "in_view": True, "windows": [(WHEN, at(6))]},
            {"satellite": "sets soon", "in_view": True, "windows": [(WHEN, at(2)), (at(9), at(12))]}]

    assert [r["satellite"] for r in gd.timeline_order(rows)] == ["sets soon", "sets late", "soon", "late", "never"]


@pytest.mark.parametrize("text, place", [("28.61, 77.21", (28.61, 77.21)), ("28.61 77.21", (28.61, 77.21)),
                                         ("33.9 S, 151.2 E", (-33.9, 151.2)), ("-33.9;-70.6", (-33.9, -70.6)),
                                         (" 0,0 ", (0.0, 0.0)), ("90 N, 180 W", (90.0, -180.0)), ("12.5°N 80°E", (12.5, 80.0))])
def test_a_typed_place_is_read_in_degrees(text, place):
    assert gd.parse_place(text) == place


@pytest.mark.parametrize("text, words", [("", "Enter a latitude and a longitude"), ("28.61", "Enter two numbers"),
                                         ("1, 2, 3", "Enter two numbers"), ("abc, 77", "“abc” is not a number"),
                                         ("95, 77", "Latitude must be between -90 and 90"),
                                         ("28, 181", "Longitude must be between -180 and 180"),
                                         ("77 E, 28 N", "Latitude is N or S, not E"), ("-28 S, 77", "not both")])
def test_a_typed_place_that_cannot_be_read_says_why(text, words):
    with pytest.raises(ValueError, match=words):
        gd.parse_place(text)


def test_in_service_names_from_snapshot():
    from ui import almanac_status

    reading = {"snapshot": None, "live": False, "error": None}
    assert almanac_status.in_service_names("NavIC", reading) == set()   # not read: none is known to be in service
    reading = {"snapshot": {"satellites": [], "decisions": [
        {"entity": "I002", "kind": "operating_status", "value": "in service"},
        {"entity": "I003", "kind": "operating_status", "value": "not usable"},
    ]}, "live": True, "error": None}
    found = almanac_status.in_service_names("NavIC", reading)
    assert "IRNSS-1B" in found and "IRNSS-1C" not in found   # I003 not usable
    assert "IRNSS-1D" not in found   # no decision: not in service


def test_in_service_leaves_out_satellites_set_aside_or_marked_not_in_service():
    names = ["IRNSS-1B", "IRNSS-1C", "IRNSS-1D", "NVS-01"]
    in_service = {"IRNSS-1B", "NVS-01"}

    assert gd.chosen_satellites(names, ["IRNSS-1D"], "In service", in_service) == ["IRNSS-1B", "NVS-01"]
    assert gd.chosen_satellites(names, ["IRNSS-1D"], "All") == names
    assert gd.chosen_satellites(names, ["IRNSS-1D"], "In service") == []   # none known to be: none counted


def _history(rows):
    return pd.DataFrame(rows, columns=["satellite", "EPOCH", "TLE_LINE1", "TLE_LINE2", "type"])


def test_satellites_are_placed_from_their_newest_element_set():
    rows = (load_orbit_history("beidou3") or {}).get("satellites", {}).get("BeiDou-3 G2") or []
    newest = max(rows, key=lambda row: row["EPOCH"])
    line1, line2 = newest["TLE_LINE1"], newest["TLE_LINE2"]
    history = _history([("BeiDou-3 G2", pd.Timestamp("2026-01-01"), None, None, "GEO"),
                        ("BeiDou-3 G2", pd.Timestamp("2026-10-01"), line1, line2, "GEO"),
                        ("Other", pd.Timestamp("2026-10-01"), line1, line2, "GEO")])

    placed = gd.satellites_from_history(history, ["BeiDou-3 G2"])

    assert list(placed) == ["BeiDou-3 G2"] and placed["BeiDou-3 G2"].model.satnum == BEIDOU3_SATS["BeiDou-3 G2"]


def test_central_longitude_is_weekly_and_sits_at_the_slot_for_a_geostationary_satellite():
    from analysis.history_run import load_orbit_history_as_dataframes
    history = pd.concat(load_orbit_history_as_dataframes("beidou3", BEIDOU3_SATS), ignore_index=True)
    since = history["EPOCH"].max() - pd.Timedelta(days=28)

    table = gd.central_longitudes(history, ["BeiDou-3 G2"], since)

    assert 4 <= len(table) <= 5
    slot = gd.targets("BeiDou-3", "BeiDou-3 G2", "GEO", {})["central_lon"]
    assert all(slot[0] - 2 <= lon <= slot[1] + 2 for lon in table["central_lon"])


def test_heights_are_above_the_equator(monkeypatch):
    """25 Dec: every altitude read 7.1 km high, from the mean radius (6371 km) under a nominal height above the equator."""
    assert R_EARTH == 6378.137
    assert R_EARTH + GEO_NOMINAL_ALTITUDE == pytest.approx(42164.0, abs=0.5)   # the geosynchronous orbit's radius
    monkeypatch.setattr(history_run, "load_orbit_history", lambda constellation: {})
    rows = [{"EPOCH": f"2026-12-2{day}T00:00:00", "INCLINATION": 0.1, "MEAN_MOTION": 1.0027, "SEMIMAJOR_AXIS": 42164.137} for day in (1, 2)]
    [read] = history_run.load_orbit_history_as_dataframes("QZSS", {"A": 1}, {1: rows})
    assert read["altitude_km"].tolist() == pytest.approx([35786.0, 35786.0])


def test_targets_come_from_config_and_the_thresholds():
    qzss = gd.targets("QZSS", "QZS-2 (Michibiki-2)", "QZO", {})
    navic = gd.targets("NavIC", "IRNSS-1B", "IGSO", {"inclination_tolerance": 2.0, "drift_tolerance_gso": 0.1})
    geo = gd.targets("NavIC", "NVS-01", "GEO", {"drift_tolerance_gso": 0.1})

    assert qzss["INCLINATION"] == (39.0, 47.0)
    assert qzss["altitude_km"] == (42164.0 - R_EARTH - 10, 42164.0 - R_EARTH + 10)
    assert qzss["central_lon"] == (134.0, 144.0)
    assert navic["INCLINATION"] == (27.0, 31.0) and "altitude_km" not in navic
    assert navic["central_lon"] == (55.0, 55.0)
    assert navic["LonDrift_deg_per_day"] == (-gs.DRIFT_TOLERANCE_IGSO, gs.DRIFT_TOLERANCE_IGSO)
    assert geo["LonDrift_deg_per_day"] == (-0.1, 0.1)


def test_three_pages_hold_each_satellite_to_the_same_inclination():
    """25 Dec: Overview had BeiDou-3 G1 inside "under 3°" while the Station-keeping gauge had it outside 0° ±1°, and
    Orbit trends had QZS-7 outside ±0.5° while Overview had it inside ±4°. All three read the limit the score uses."""
    for system, table, tolerance in (("NavIC", NAVIK_SERVICE_REQUIREMENTS, 1.0), ("QZSS", QZSS_SERVICE_REQUIREMENTS, 4.0),
                                     ("BeiDou-3", BEIDOU3_SERVICE_REQUIREMENTS, 1.0)):
        for name, wanted in table.items():
            low, high = score_rules.allowed_inclination(wanted, tolerance)
            assert gd.targets(system, name, "GEO", {"inclination_tolerance": tolerance})["INCLINATION"] == (low, high)
            for tilt in (low - 0.1, low, (low + high) / 2, high, high + 0.1):
                shown = measures.inclination({"Incl. (°)": tilt}, wanted, {"inclination_tolerance": tolerance})
                assert (shown["status"] == "ok") == (low <= tilt <= high), (name, tilt)
    assert score_rules.allowed_inclination(BEIDOU3_SERVICE_REQUIREMENTS["BeiDou-3 G1"], 1.0) == (-3.0, 3.0)
    assert score_rules.allowed_inclination(QZSS_SERVICE_REQUIREMENTS["QZS-7 (Michibiki-7)"], 4.0) == (-4.0, 4.0)
    assert score_rules.allowed_inclination({}, 1.0) is None


def test_orbit_types_fall_back_to_the_history_for_satellites_set_aside():
    health = pd.DataFrame({"Satellite": ["A"], "Type": ["QZO"]})
    history = _history([("A", pd.Timestamp("2026-01-01"), "", "", "IGSO"), ("B", pd.Timestamp("2026-01-01"), "", "", "GEO")])

    assert gd.orbit_types(health, history) == {"A": "QZO", "B": "GEO"}


# ---- grids ----

def test_quality_words_and_status():
    assert gf.quality("GDOP", 1.5) == ("excellent", "ok")
    assert gf.quality("GDOP", 7.0) == ("moderate", "warn")
    assert gf.quality("VDOP", 16.0) == ("poor", "bad")
    assert gf.quality("PDOP", None, seen=3) == ("no fix", "bad")
    assert gf.quality("PDOP", None, seen=4) == ("unusable", "bad")
    assert gf.quality("TDOP", 1.2) == ("", "idle")


def test_should_be_comes_from_the_bands_and_tdop_has_none():
    assert gf.should_be("GDOP") == "below 5, 2 excellent"
    assert gf.should_be("VDOP") == "below 5, 3 excellent"
    assert gf.should_be("TDOP") == ""


def test_the_help_names_every_measure_with_its_meaning_and_says_once_what_a_metre_figure_is():
    from ui import geometry_help

    body = geometry_help.body()

    assert all(f"<b>{k}</b>" in body for k, _, _ in gs.DOP_MEASURES)
    assert body.count(">Should be</span>") == 5 and "no set target" in body
    assert body.count("Selective Availability ended on 2 May 2000") == 1 and "about 9 m horizontal" in body
    assert "weighted least squares" in body and "four rows under it compare multi-constellation and dual frequency" in body
    assert "× 5 m" not in body and "Satellite orbit and clock error" in body and "measured, published" in body
    assert body.count('class="how well') == len(gs.HELP) and "<svg" not in body   # the sketches as images
    for heading in ("Spread across the sky", "Bunched together", "Ground map", "Sky", "Plane spacing", "The map"):
        assert f">{heading}<" in body


def test_the_grid_has_a_line_per_place_escapes_names_and_marks_too_few():
    rows = [{"place": "<b>X</b>", "seen": 3, **{k: None for k in gd.DOP_KEYS}},
            {"place": "Y", "seen": 7, "GDOP": 3.1, "PDOP": 2.8, "HDOP": 1.5, "VDOP": 2.3, "TDOP": 1.4}]

    grid = gf.dop_grid(rows)

    assert grid.count('<div class="gr">') == 2
    assert "&lt;b&gt;X&lt;/b&gt;" in grid and "<b>X</b>" not in grid
    assert '<span class="gc bad"><b class="num">3</b>' in grid and "no fix" in grid
    assert "3.10" in grid and "good" in grid


def test_the_summary_says_best_worst_and_average_or_nothing():
    series = pd.DataFrame({"GDOP": [2.0, 4.0, None]})

    summary = gf.gdop_summary(series)

    assert "2.00" in summary and "4.00" in summary and "3.00" in summary
    assert gf.gdop_summary(pd.DataFrame({"GDOP": [None]})) == ""


def test_short_names_drop_the_bracketed_part():
    assert gf.short("QZS-2 (Michibiki-2)") == "QZS-2" and gf.short("IRNSS-1B") == "IRNSS-1B"


def test_by_orbit_puts_geostationary_first():
    assert gf.by_orbit(["I1", "G1", "I2"], {"I1": "IGSO", "G1": "GEO", "I2": "IGSO"}) == [("GEO", ["G1"]), ("IGSO", ["I1", "I2"])]


# ---- pictures ----

def test_the_trend_draws_four_dop_lines_and_the_count(beidou):
    fig = gf.dop_trend(gd.dop_series(beidou, 39.9, 116.4, WHEN, MASK), "Beijing")

    assert [t.name for t in fig.data] == ["GDOP", "PDOP", "HDOP", "VDOP", "In view"]


def test_the_limit_lines_sit_above_the_data_and_are_named_in_the_key(beidou):
    """26 Dec: written on the lines, "good below 5" and its neighbours ran into each other once the values were high, and
    "fair", which a tile said, was nowhere."""
    fig = gf.dop_trend(gd.dop_series(beidou, 39.9, 116.4, WHEN, MASK), "Beijing")
    limits = fig.layout.shapes

    assert [s.y0 for s in limits] == [2, 5, 10, 20] and all(s.layer == "above" for s in limits) and not fig.layout.annotations
    said = re.sub("<[^>]+>", " ", gf.band_key())
    assert all(words in said for words in ("excellent below 2", "good below 5", "moderate below 10", "fair below 20"))


def test_the_sky_page_gets_every_step_and_every_satellite_with_its_path(beidou):
    from ui.components.sky_view import sky_payload, sky_view_html

    frames = gd.sky_frames(beidou, 39.9, 116.4, WHEN, MASK)
    paths = gd.sky_paths(beidou, 39.9, 116.4, WHEN)

    payload = sky_payload(frames, paths, TYPES, MASK, INDIA)

    assert len(payload["steps"]) == len(frames) == gs.SKY_HOURS * 60 // gs.SKY_STEP_MINUTES + 1
    assert payload["steps"][0]["when"].startswith("4 Oct 11:30 IST") and payload["steps"][0]["tick"] == "11:30"
    assert {s["name"] for s in payload["satellites"]} == set(beidou)
    assert all(len(s["az"]) == len(s["el"]) == len(frames) for s in payload["satellites"])
    first = {s["name"]: s["el"][0] for s in payload["satellites"]}
    assert {n for n, _, _ in frames[0]["satellites"]} == {n for n, e in first.items() if e > MASK}   # the same sky
    assert [k["words"] for k in payload["key"]] == ["geostationary", "inclined geosynchronous"]
    page = sky_view_html(frames, paths, {**TYPES, "BeiDou-3 G1": "<GEO>"}, MASK, INDIA)
    assert "__" not in page.split("const DATA")[0] and "<GEO>" not in page


def test_a_track_across_the_date_line_is_broken():
    lats, lons, words = gf._unwrapped([0, 1, 2], [179.0, -179.0, -178.0], ["a", "b", "c"])

    assert lons == [179.0, None, -179.0, -178.0] and lats == [0, None, 1, 2] and words == ["a", None, "b", "c"]


def test_the_map_holds_land_tracks_now_places_a_click_grid_and_the_chosen_place(beidou):
    tracks, here = gd.ground_tracks(beidou, WHEN, gs.TRACK_WINDOWS[1])

    fig = gf.ground_map(tracks, here, TYPES, CHINA_KEY_POINTS, ("Lhasa", 29.7, 91.1))

    assert [t.name for t in fig.data[-3:]] == ["key places", "click", "chosen place"]
    assert len(fig.data) == 1 + len(tracks) + 4 and len(fig.data[-3].x) == len(CHINA_KEY_POINTS)
    track = fig.data[1]
    assert "Altitude</span>  %{customdata[2]:,.0f} km" in track.hovertemplate and track.customdata[0][0].endswith("UTC")
    cells, step = fig.data[-2], gs.CLICK_GRID_DEG
    x_range, y_range = fig.layout.xaxis.range, fig.layout.yaxis.range
    assert min(cells.x) - step / 2 <= x_range[0] and max(cells.x) + step / 2 >= x_range[1]
    assert min(cells.base) <= y_range[0] and max(cells.base) + step >= y_range[1]
    assert all(lat == base + step / 2 and lon == x for (lat, lon), base, x in zip(cells.customdata, cells.base, cells.x))


def test_a_chosen_place_far_away_widens_the_map(beidou):
    tracks, here = gd.ground_tracks(beidou, WHEN, gs.TRACK_WINDOWS[0])

    fig = gf.ground_map(tracks, here, TYPES, CHINA_KEY_POINTS, ("Sydney", -33.9, 151.2))

    assert fig.layout.yaxis.range[0] < -33.9 and fig.layout.xaxis.range[1] > 151.2


def test_one_satellites_trends_share_one_time_axis_so_a_hover_reads_them_all():
    epochs = pd.to_datetime(["2026-09-01", "2026-09-15"])
    series = {"INCLINATION": pd.DataFrame({"satellite": ["A", "A"], "EPOCH": epochs, "INCLINATION": [29.0, 29.1]}),
              "altitude_km": pd.DataFrame({"satellite": ["A", "B"], "EPOCH": epochs, "altitude_km": [35786.0, 1.0]})}
    bands = {"INCLINATION": (28.0, 30.0), "central_lon": (55.0, 55.0)}

    fig = gf.satellite_trends(series, "A", bands, epochs[0], epochs[1])

    assert fig.layout.hovermode == "x unified" and fig.layout.hoversubplots == "axis"
    assert {t.xaxis or "x" for t in fig.data} == {"x"} and fig.layout.xaxis.showspikes
    lines = [t for t in fig.data if t.hoverinfo != "skip"]
    assert [t.name for t in lines] == ["Inclination", "Altitude"] and list(lines[1].y) == [35786.0]
    assert "(should be 28 to 30)" in lines[0].hovertemplate and "Altitude</span>  %{y:,.1f}" in lines[1].hovertemplate
    assert sum(t.fill == "toself" for t in fig.data) == 1 and sum(1 for t in fig.data if t.line.dash == "dash") == 1
    labels = [a.text.split("  ")[0] for a in fig.layout.annotations if a.x == 0]
    assert labels == [name for _, name, _, _ in gs.TRENDS]          # each strip named, with its unit, above it
    assert [a.text for a in fig.layout.annotations if a.x == 1] == ["now 29.100", "now 35,786.0"]   # latest beside the name
    assert fig.layout.height == gf.TREND_ROW_PX * len(gs.TRENDS) + gf.TREND_PAD_PX   # the same for every satellite


def _altitudes(values):
    epochs = pd.date_range("2026-09-01", periods=len(values))
    return {"altitude_km": pd.DataFrame({"satellite": "A", "EPOCH": epochs, "altitude_km": values})}, epochs


@pytest.mark.parametrize("values, ticks", [([20182.81, 20182.84, 20182.86], ",.2f"), ([20182.0, 20182.5, 20183.1], ",.1f"),
                                           ([19000.0, 19100.0, 19130.0], ",.0f"), ([19130.0], ",.0f")])
def test_no_two_ticks_of_the_altitude_axis_read_the_same(values, ticks):
    """26 Dec: every medium orbit's axis read "20,183 / 20,183 / 20,183"."""
    series, epochs = _altitudes(values)
    fig = gf.satellite_trends(series, "A", {}, epochs[0], epochs[-1], gs.MEO_TRENDS)
    assert fig.layout.yaxis2.tickformat == ticks


def test_a_trend_is_said_with_true_minus_signs_and_commas_and_never_as_within_nothing():
    series, epochs = _altitudes([20182.81, 20182.82])
    assert "altitude steady within 0.1 km" in gf.trend_line(series, "A", {}, 90, gs.MEO_TRENDS)
    assert "altitude 19,129.8 km" in gf.trend_line(_altitudes([19129.8])[0], "A", {}, 90, gs.MEO_TRENDS)
    drift = {"LonDrift_deg_per_day": pd.DataFrame({"satellite": "A", "EPOCH": epochs, "LonDrift_deg_per_day": [-0.004, -0.006]})}
    bands = {"LonDrift_deg_per_day": (-3.0, 3.0)}
    fig = gf.satellite_trends(drift, "A", bands, epochs[0], epochs[-1])
    assert [a.text for a in fig.layout.annotations if a.x == 1] == ["now −0.006"]
    assert any("(should be −3 to 3)" in (t.hovertemplate or "") for t in fig.data)
    assert "; now −0.006 degrees a day; target −3 to 3 degrees a day" in gf.trends_key(drift, "A", bands)


def test_the_names_of_two_satellites_that_cross_do_not_run_into_each_other():
    apart = gf._name_sides([(55.0, 10.0, "IRNSS-1B"), (110.0, 10.0, "IRNSS-1I")], 2.0)
    assert apart == ["top center", "top center"]
    assert gf._name_sides([(55.0, 10.0, "IRNSS-1B"), (57.0, 12.0, "IRNSS-1I")], 2.0) == ["bottom center", "top center"]
    assert len(set(gf._name_sides([(55.0, 10.0, "IRNSS-1B")] * 3, 2.0))) == 3


@pytest.mark.parametrize("typed, used", [(45, 30), (-5, 0), (12, 12)])
def test_an_elevation_mask_past_its_range_is_brought_into_it_and_said(typed, used):
    """26 Dec: 45, 90 or −5 stayed in the box while the page kept the answer for the mask before."""
    def typing(value):
        def setup(at):
            _on("Geometry")(at)
            at.run()
            at.switch_page("views/geometry.py")   # AppTest's next run starts from the dashboard's first page otherwise
            at.number_input(key="geo_mask").set_value(value)
        return setup

    at = run(typing(typed))
    assert not at.exception and at.number_input(key="geo_mask").value == used
    said = [body for body in htmls(at) if "The elevation mask can be set from 0° to 30°" in body]
    assert len(said) == (typed != used)


def test_trends_mark_readings_outside_the_band_and_name_them_when_the_latest_is_outside():
    epochs = pd.to_datetime(["2026-09-01", "2026-09-08", "2026-09-15"])
    series = {"INCLINATION": pd.DataFrame({"satellite": ["A"] * 3, "EPOCH": epochs, "INCLINATION": [29.0, 31.0, 30.5]}),
              "central_lon": pd.DataFrame({"satellite": ["A"] * 3, "EPOCH": epochs, "central_lon": [54.0, 56.0, 55.0]})}
    bands = {"INCLINATION": (28.0, 30.0), "central_lon": (55.0, 55.0)}   # one value: no tolerance, so never outside

    fig = gf.satellite_trends(series, "A", bands, epochs[0], epochs[-1])

    off = [t for t in fig.data if t.name and t.name.endswith("outside")]
    assert [t.name for t in off] == ["Inclination outside"] and list(off[0].y) == [31.0, 30.5]
    assert off[0].marker.color == palette.BAD and off[0].hoverinfo == "skip"
    ends = {a.text: a.font.color for a in fig.layout.annotations if a.x == 1}
    assert ends == {"now 30.500": palette.BAD, "now 55.000": palette.INK}
    assert any(a.text == "now outside: Inclination" and a.font.color == palette.BAD for a in fig.layout.annotations)


# ---- when each satellite is in view ----

def test_the_timeline_has_a_bar_per_stretch_with_its_rise_or_set_time_and_a_lane_for_every_satellite():
    at = lambda hours: WHEN + timedelta(hours=hours)   # noqa: E731
    rows = [{"satellite": "never <b>", "in_view": False, "windows": []},
            {"satellite": "QZS-2 (Michibiki-2)", "in_view": False, "windows": [(at(1.5), at(3)), (at(20), at(24))]},
            {"satellite": "up", "in_view": True, "windows": [(WHEN, at(2))]},
            {"satellite": "always", "in_view": True, "windows": [(WHEN, at(24))]}]
    lanes = ("up · GEO", "always · GEO", f"QZS-2 · {gs.OTHER_ORBIT}", f"never <b> · {gs.OTHER_ORBIT}")

    fig = gf.view_timeline(rows, {"up": "GEO", "always": "GEO"}, WHEN, INDIA)

    rises, sets = fig.data   # a rise time at its bar's start; a set time, for a bar already under way, at its end
    assert list(rises.y) == [lanes[2]] * 2 and list(rises.text) == ["rises 13:00", "rises 07:30"] and rises.insidetextanchor == "start"
    assert list(sets.y) == [lanes[0]] and list(sets.text) == ["sets 13:30"] and sets.insidetextanchor == "end"
    assert list(sets.base)[0] == datetime(2026, 10, 4, 6, 0) and sets.x[0] == 2 * 3600 * 1000   # placed in UTC; words in the viewer's clock
    assert sets.customdata[0][2] == "before 04 Oct 11:30" and rises.customdata[1][3] == "after 05 Oct 11:30"   # neither a rise nor a set
    assert fig.layout.yaxis.categoryarray == lanes and list(fig.layout.yaxis.range) == [3.5, -0.5]
    # every lane is named above its bar, the orbit type in full; one without a bar says why, and none is a full unlabelled bar
    names = [a.text for a in fig.layout.annotations]
    assert names[0] == "<b>up</b> · geostationary" and names[2] == "<b>QZS-2</b> · inclined geosynchronous"
    assert names[1].startswith("<b>always</b> · geostationary<br>") and gs.IN_VIEW_THROUGHOUT in names[1]
    assert names[3].startswith("<b>never &lt;b&gt;</b>") and gs.BELOW_THROUGHOUT in names[3]
    assert [a.y for a in fig.layout.annotations] == [0, 1, 2, 3] and not fig.layout.yaxis.showticklabels
    assert fig.layout.height == gf.LANE_PX * 4 + gf.TIME_AXIS_PX + 8 and fig.layout.xaxis.fixedrange   # a lane each: the page scrolls
    assert fig.layout.uniformtext.mode == "hide"   # a time that does not fit its bar is left to the hover
    assert any(s.line.color == palette.ACCENT for s in fig.layout.shapes)               # the line for now
    assert "<b>now</b>" in fig.layout.xaxis.ticktext[0] and "11:30" in fig.layout.xaxis.ticktext[0]   # and its word, on the axis


def test_the_bar_under_way_now_is_two_parts_that_meet_at_now_so_the_line_crosses_no_time():
    at = lambda hours: WHEN + timedelta(hours=hours)   # noqa: E731
    rows = [{"satellite": "up", "in_view": True, "windows": [(at(-3), at(5))]},
            {"satellite": "since before", "in_view": True, "windows": [(at(-24), at(2))]}]

    rises, sets = gf.view_timeline(rows, {}, WHEN, timezone.utc, hours=24, before_hours=24).data

    now = datetime(2026, 10, 4, 6, 0)
    assert list(rises.text) == ["", "rises 03:00"] and list(sets.text) == ["sets 08:00", "sets 11:00"]
    assert [base + timedelta(milliseconds=x) for base, x in zip(rises.base, rises.x)] == [now, now]   # each ends at now...
    assert list(sets.base) == [now, now]                                                              # ...where its other part starts
    assert rises.customdata[1] == sets.customdata[1]   # either part's hover is the whole pass


def test_the_timelines_one_line_says_how_many_are_in_view_and_the_next_to_rise():
    rows = [{"satellite": "never", "in_view": False, "windows": []},
            {"satellite": "soon", "in_view": False, "windows": [(WHEN + timedelta(hours=1), WHEN + timedelta(hours=2))]},
            {"satellite": "up", "in_view": True, "windows": [(WHEN, WHEN + timedelta(hours=1))]}]

    assert gf.next_summary(rows, WHEN, timezone.utc) == "1 of 3 in view now · next: soon 4 Oct 07:00 UTC"
    rows[2]["throughout"] = True
    assert gf.next_summary(rows, WHEN, timezone.utc) == "1 of 3 in view now · 1 in view throughout · next: soon 4 Oct 07:00 UTC"


def test_when_nothing_rises_or_sets_one_line_says_so_with_the_numbers():
    up = {"in_view": True, "windows": [(WHEN, WHEN)], "throughout": True}
    down = {"in_view": False, "windows": [], "throughout": False}
    passing = {"in_view": False, "windows": [(WHEN, WHEN)], "throughout": False}
    three = [{"satellite": name, **up} for name in ("IRNSS-1B", "IRNSS-1I", "NVS-01")]

    assert gf.nothing_rises_or_sets(three) and gf.nothing_rises_or_sets([*three, {"satellite": "far", **down}])
    assert not gf.nothing_rises_or_sets([*three, {"satellite": "MEO", **passing}]) and not gf.nothing_rises_or_sets([])
    assert gf.steady_view_line("NavIC", three, 5, "Hyderabad, India", "In service") == (
        "All 3 NavIC satellites in service stay above the 5° elevation mask at Hyderabad, India for the whole 48 hours "
        "(24 h back, 24 h ahead): none rises or sets.", "ok")
    words, status = gf.steady_view_line("NavIC", [*three[:2], {"satellite": "NVS-01 (x)", **down}], 10.0, "Istanbul", "All")
    assert words.startswith("2 of 3 NavIC satellites stay above the 10° elevation mask at Istanbul for the whole 48 hours")
    assert words.endswith("; NVS-01 stays below it. None rises or sets.") and status == "idle"
    assert gf.steady_view_line("QZSS", [{"satellite": "a", **down}, {"satellite": "b", **down}], 5, "Lima", "All")[0].startswith(
        "None of the 2 QZSS satellites rises above the 5° elevation mask at Lima in the whole 48 hours")


# ---- position quality in metres ----

def test_the_bands_follow_the_configured_pdop_bands():
    rows = dict(gf.band_rows())

    assert rows["Excellent"] == "1 to 2" and rows["Poor"] == "over 20" and set(rows) == set(gs.DOP_BANDS["PDOP"])
    assert "m<" not in gf.band_table()   # no metres per band: a range error is each satellite's own
    assert gf.metres_words(6.46) == "6.5 m" and gf.metres_words(12.4) == "12 m" and gf.metres_words(None) == "no position"


def test_every_city_is_on_the_earth_and_every_default_place_is_a_city():
    assert len(gs.CITIES) >= 50 and len(set(gs.CITIES)) == len(gs.CITIES)
    assert all(-90 <= lat <= 90 and -180 <= lon <= 180 for lat, lon in gs.CITIES.values())
    assert {"Hyderabad, India", "Chongqing, China"} <= set(gs.CITIES)
    assert all(city in gs.CITIES for pair in [*gs.DEFAULT_PLACES.values(), gs.GLOBAL_DEFAULT_PLACES] for city in pair)
    assert gs.default_places("GPS") == gs.GLOBAL_DEFAULT_PLACES and gs.default_places("NavIC")[0] == "Hyderabad, India"


def _row(place, seen, pdop, metres="pdop"):
    """A place's row as the page gives it: metres from the daily file (a stand-in, 5 × PDOP, unless given)."""
    metres = (None if pdop is None else 5 * pdop) if metres == "pdop" else metres
    return {"place": place, "lat": 17.39, "lon": 78.49, "seen": seen, "PDOP": pdop, "metres": metres}


def test_place_cards_show_satellites_in_view_and_metres_and_compare_the_two():
    here, there = _row("Hyderabad, India", 9, 1.5), _row("<Chongqing>", 6, 3.0)

    cards = gf.place_cards(here, there)

    assert cards.count('class="geo-place ') == 2 and "&asymp; 7.5 m" in cards and "&asymp; 15 m" in cards
    assert "9 satellites in view" in cards and "&lt;Chongqing&gt;" in cards and "<Chongqing>" not in cards
    assert "Hyderabad, India is pinned down about 2.0 times more tightly than &lt;Chongqing&gt;" in cards
    assert "no position" in gf.place_cards(_row("A", 3, None), here) and "cannot be compared" in gf.compare_words(_row("A", 3, None), here)
    assert "about equally" in gf.compare_words(here, _row("Same", 9, 1.5))
    # a position now but no file figure: "no data" with the reason, never "no position"
    stale = {**_row("Delhi, India", 9, 1.5, metres=None), "error_note": "the position-error file is for 17 Dec"}
    cards = gf.place_cards(stale, here)
    assert ">no data<" in cards and "the position-error file is for 17 Dec" in cards
    assert gf.compare_words(stale, here) == "No position error for now to compare the two places by."


READ = {"status": "ok", "day": "2026-12-18", "made": "2026-12-18T07:02:11Z", "km": 0.0, "letter": "I", "mask": 5.0,
        "sis_source": "published", "missing": ["GLONASS"],
        "sources": {"ionosphere": {"day": "2026-12-17", "name": "CODE rapid global ionosphere map"},
                    "signals_day": "2026-12-16"},
        "models": {"I": {"iono_words": "GPS Klobuchar, standing in for NavIC's own coefficients, which are not used",
                         "sis_published_from": "Montenbruck, Steigenberger and Riley 2015"},
                   "G": {"iono_words": "IS-GPS-200 Klobuchar (GPSA/GPSB)", "sis_published_from": "x"}}}


def _case(kind, metres=None, pdop=None, seen=8, no_data=None, used=12, read=READ):
    terms = {"sis": 5.0, "iono": 1.23, "tropo": 0.31, "noise": 0.25} if seen else {}
    share = {"sis": 0.9, "iono": 1.4, "tropo": 0.3, "noise": 0.2} if metres else {}
    return {"kind": kind, "metres": metres, "pdop": pdop, "seen": seen, "terms": terms, "share": share, "used": used,
            "counted": 30,
            "constellations": "NavIC, GPS", "day": "16 Dec", "no_data": no_data, "flagged": [], "read": read,
            "missing": "GLONASS" if kind.startswith("multi") else ""}


def test_each_place_card_compares_four_cases():
    # 16 Dec IGS file: every NavIC satellite tracked on L5 only, so NavIC alone has no dual-frequency case (no data)
    kinds = [kind for kind, *_ in gs.CASE_ROW_LABELS]
    here, there = _row("<Kolkata>", 6, 9.0), _row("Hanoi, Vietnam", 2, None)
    cases = {"<Kolkata>": [_case(kinds[0], 45.0, 9.0), _case(kinds[1], 100.0, 20.0), _case(kinds[2], no_data="none", used=0),
                           _case(kinds[3], 2.3, 1.2, seen=20)],
             "Hanoi, Vietnam": [_case(kinds[0], seen=2), _case(kinds[1], seen=5),
                                _case(kinds[2], no_data="unreadable"), _case(kinds[3], no_data="unreadable")]}

    cards = gf.place_cards(here, there, cases, "NavIC")

    assert cards.count('class="geo-case"') == 8 and cards.count('class="geo-cases"') == 2   # the same rows in both
    # the number after a square in its position-error step's colour (gs.METRE_SCALE), no bars (the founder, 18 Dec)
    assert f'background:{gs.METRE_SCALE[-1][1]}"></i><span class="geo-case-num num">&asymp; 100 m</span>' in cards
    assert f'background:{gs.METRE_SCALE[2][1]}"></i><span class="geo-case-num num">&asymp; 2.3 m</span>' in cards
    assert "geo-case-track" not in cards
    assert "<b>NavIC alone</b><span>single frequency</span>" in cards and "<b>Multi-constellation</b><span>dual frequency" in cards
    assert "NavIC alone · dual frequency" in cards
    no_data = '<span class="geo-case-num num idle">no data</span><small>{}</small>'
    assert no_data.format("no satellite tracked on two civil bands on 16 Dec") in cards
    assert no_data.format("the IGS tracking file could not be read") in cards
    assert '<span class="geo-case-num num idle">no position</span><small>2 in view, 4 needed</small>' in cards
    assert "<small>5 in view: 3 plus one per constellation needed, or the layout too poor</small>" in cards   # multi
    assert "&lt;Kolkata&gt;" in cards and "<Kolkata>" not in cards
    # each row's card, at a glance: on top the metres and the term that weighs most; a table of each term's share
    # with its kind, the largest marked; short facts; definitions only in the help (the founder, 19 Dec)
    assert ('<span class="geo-tip-top"><span class="geo-tip-num num">≈ 45 m</span><span class="geo-tip-say">mostly the '
            "ionospheric delay error (1.40 m, shared across the sky)</span>") in cards   # the metres alone, large
    assert ('<span class="geo-tip-row top"><span class="geo-tip-name">Ionospheric delay error</span>'
            '<span class="num">1.40 m</span>') in cards
    assert ">Satellite orbit and clock error<" in cards and ">Tropospheric delay error<" in cards
    assert ">Receiver noise and multipath<" in cards
    assert ">measured</a>" in cards and ">modelled</a>" in cards and ">assumed</a>" in cards
    assert ('Ionosphere map: <a class="tt-src" href="https://zhw-b.s3.cloud.switch.ch/aiub/CODE/'
            'COD0OPSRAP_20263510000_01D_01H_GIM.INX.gz" target="_blank"') in cards
    assert "about 25 % under the error measured there" in cards and "Need help reading this page?" in cards
    assert "Kaplan and Hegarty" not in cards and "PDOP × UERE" not in cards and "position dilution" not in cards
    assert "0 of 30 counted were tracked on two civil bands" in cards or "tracked on two civil bands on 16 Dec" in cards
    assert gs.CASE_MISSING.format(parts="GLONASS") in cards
    assert "geo-cases" not in gf.place_cards(_row("A", 9, 1.5), _row("B", 9, 2.0))


def test_each_case_s_card_names_what_was_checked_at_iisc():
    """The 17 Dec check was GPS alone and every constellation together: NavIC's card never reads as NavIC's check."""
    for kind, checked in (("own_single", "GPS alone"), ("own_dual", "GPS alone"),
                          ("multi_single", "every constellation together"), ("multi_dual", "every constellation together")):
        cards = gf.place_cards(_row("A", 9, 1.5), _row("B", 9, 2.0), {"A": [_case(kind, 7.5, 1.5)]}, "NavIC")
        assert f" on 17 Dec, {checked}: worked out about 25 % under the error measured there" in cards, kind


def test_a_case_without_the_days_file_says_so_with_its_date():
    kinds = [kind for kind, *_ in gs.CASE_ROW_LABELS]
    for read, words in (({"status": "missing"}, "the position-error file could not be read"),
                        ({"status": "stale", "day": "2026-12-17"}, "the position-error file is for 17 Dec"),
                        ({"status": "settings", "mask": 5.0}, "worked out daily at 5° for in-service satellites")):
        cards = gf.place_cards(_row("A", 9, 1.5), _row("B", 9, 2.0),
                               {"A": [{"kind": k, "read": read, "constellations": "GPS", "used": 0, "counted": 0}
                                      for k in kinds]}, "GPS")
        assert cards.count('<span class="geo-case-num num idle">no data</span></span>') == 4   # the reason once, below
        assert cards.count(f"<b>No data</b> {words}") == 4 or cards.count(words) >= 4   # and in each row's card


def test_a_far_place_reads_the_nearest_point_and_says_how_far():
    far = {**READ, "km": 412.0}
    cards = gf.place_cards(_row("A", 9, 1.5), _row("B", 9, 2.0), {"A": [_case("own_single", 7.5, 1.5, read=far)]}, "NavIC")
    assert "Read at the nearest point worked out, 412 km away" in cards


def test_a_place_card_names_the_test_overview_counts_a_place_served_by():
    # 18 Dec live, NavIC: Overview said "no position anywhere, 0%" while Geometry said "about 45 m at Kolkata". Both
    # were right: a place counts as served at PDOP 6 or less; Kolkata's PDOP was about 9. Each card now says so.
    from ui import nutshell_settings as ns
    kolkata, port_blair = _row("Kolkata, India", 4, 9.0), _row("Port Blair, India", 4, 8.8)
    cards = gf.place_cards(kolkata, port_blair)
    assert f"PDOP 9.0 now, over the {ns.GEO_MAX_PDOP:g} a place needs to count as served" in cards
    assert f"PDOP 1.5 now, within the {ns.GEO_MAX_PDOP:g} a place needs to count as served" in gf.place_cards(
        _row("Hyderabad, India", 9, 1.5), kolkata)
    # 45 m against 44 m is not "1.0 times more tightly": a ratio under 1.15 reads as about equal
    assert "about equally" in gf.compare_words(kolkata, port_blair) and "1.0 times" not in cards
    # the DOP table's line counts the places over that PDOP too
    assert gf.dop_summary([kolkata, port_blair, _row("Delhi, India", 9, 1.5)]) == \
        f"a position at every place now · PDOP over {ns.GEO_MAX_PDOP:g} at 2"
    assert gf.dop_summary([_row("A", 3, None), kolkata]) == f"1 without a position · PDOP over {ns.GEO_MAX_PDOP:g} at 1"
    assert gf.dop_summary([_row("Delhi, India", 9, 1.5)]) == "a position at every place now"
    # a zero error never divides (DeepSeek and Grok): two zeros are equal, a zero against more is simply tighter
    zero = {"place": "A", "metres": 0.0, "PDOP": 1.0}
    assert "about equally" in gf.compare_words(zero, {"place": "B", "metres": 0.0, "PDOP": 1.0})
    assert gf.compare_words(zero, {"place": "B", "metres": 45.0, "PDOP": 9.0}) == "A is pinned down more tightly than B."


def test_bunched_satellites_leave_a_bigger_patch_where_the_receiver_could_be():
    assert gf.overlap_area(gs.BUNCHED_ANGLES) > 2 * gf.overlap_area(gs.SPREAD_ANGLES) > 0
    corners = gf.where_you_could_be(gs.SPREAD_ANGLES)
    assert len(corners) == 4 and all(abs(x) < 0.3 and abs(y) < 0.3 for x, y in corners)   # the patch sits round the receiver
    sketch = gf.spread_svg(gs.BUNCHED_ANGLES, "Bunched together")
    assert re.findall(r'<polygon points="[^"]*" fill="([^"]+)"', sketch)[:3] == [palette.TRACK, palette.TRACK, palette.WARN]
    assert 'aria-label="Bunched together: the patch where the receiver could be is ' in sketch
    assert gf.spread_pictures().count('<figure class="geo-sketch">') == 2 and "<svg" not in gf.spread_pictures()


def test_the_quality_map_draws_a_dot_per_city_by_its_band_and_rings_the_two_chosen(beidou):
    rows = gd.dop_rows(beidou, {"Beijing, China": (39.9, 116.4), "Chongqing, China": (29.56, 106.55)}, WHEN, MASK)

    fig = gf.quality_map(rows, rows[0], rows[1], ([90, 130], [15, 50]))
    assert fig.layout.xaxis.constrain == "domain"   # drawn first in a lower box, it keeps its range and its size

    dots = [t for t in fig.data if t.mode == "markers" and t.hovertemplate]
    assert sum(len(t.x) for t in dots) == 2 and {t.marker.symbol for t in dots} == {"circle", "diamond", "square"}
    assert [a.text for a in fig.layout.annotations] == ["<b>Beijing</b>", "<b>Chongqing</b>"]   # city only, on a backing
    assert all(a.bgcolor for a in fig.layout.annotations) and {"Your place", "Compare with"} <= {t.name for t in fig.data}
    assert [t.name for t in dots] == [words for _, _, words in gf.quality_legend()]


# ---- orbit trends in a line ----

def _readings(column, values, start="2026-09-01"):
    epochs = pd.date_range(start, periods=len(values), freq="7D")
    return pd.DataFrame({"satellite": ["A"] * len(values), "EPOCH": epochs, column: values})


def test_the_trend_line_says_steady_rising_or_falling_and_when_outside_its_range():
    series = {"altitude_km": _readings("altitude_km", [35786.0, 35786.4, 35785.9, 35786.2]),
              "INCLINATION": _readings("INCLINATION", [1.00, 1.05, 1.10, 1.15]),
              "central_lon": _readings("central_lon", [60.0, 59.8, 59.6, 59.0])}
    measures = [m for m in gs.TRENDS if m[0] in series]

    line = gf.trend_line(series, "A", {"central_lon": (59.5, 60.5)}, 90, measures)

    assert line == ("Over the last 90 days: inclination rising 0.15° over 21 days; altitude steady within 0.5 km; "
                    "centre falling 0.96° over 21 days, now outside its range.")
    assert gf.trend_line(series, "B", {}, 90, measures) == ""


def test_spacing_card_and_wheel(beidou):
    group = analyze_raan_spacing(beidou)[0]

    card, table = gf.spacing_card(group), gf.spacing_table(group)
    wheel = gf.spacing_wheel(group)

    assert f'{group["ideal_spacing_deg"]:g}° apart' in card and table.count('<div class="sr">') == group["satellite_count"]
    assert len(wheel.data[-2].theta) == group["satellite_count"]   # the even-spacing rings


# ---- the page ----

@pytest.mark.parametrize("section", gs.SECTIONS)
def test_every_section_runs_for_beidou(section):
    def setup(at):
        at.session_state["scope"] = "BeiDou-3"
        at.session_state["geo_section"] = section
        _on("Geometry")(at)

    at = run(setup)

    if section == "Position quality":
        lines = [b for body in htmls(at) for b in body.split('<div class="gr">')[1:]]
        assert len(lines) == len(CHINA_KEY_POINTS)


def test_navic_in_service_says_who_is_left_out(monkeypatch):
    from almanac import snapshot as almanac_snapshot

    decisions = [{"entity": svn, "kind": "operating_status", "value": value}
                 for svn, value in (("I002", "in service"), ("I003", "not usable"), ("I004", "not usable"),
                                    ("I005", "not usable"), ("I006", "not usable"), ("I007", "not usable"),
                                    ("I009", "in service"), ("I012", "in service"))]
    monkeypatch.setattr(almanac_snapshot, "read_for_page", lambda now=None: {
        "snapshot": {"satellites": [], "decisions": decisions}, "live": True, "error": None,
    })
    at = run(_on("Geometry"))

    assert any("Left out, not known to be in service" in body for body in htmls(at))


def test_compare_draws_a_part_per_constellation_and_trends_only_for_the_picks():
    def setup(at):
        _compare(picks={"NavIC": ["IRNSS-1B"], "QZSS": ["QZS-3 (Michibiki-3)", "QZS-6 (Michibiki-6)"]})(at)
        at.session_state["geo_section"] = "Orbit trends"
        _on("Geometry")(at)

    at = run(setup)

    heads = [b for b in htmls(at) if b.startswith('<div class="geo-head">')]
    assert heads == ['<div class="geo-head">NavIC</div>', '<div class="geo-head">QZSS</div>']
    figures = [chart.proto.spec for chart in at.get("plotly_chart")]
    assert len(figures) == 3   # one per picked satellite
    cards = [b for b in htmls(at) if b.startswith('<div class="geo-card-head">')]
    assert [c.split("</b>")[0].split("<b>")[1] for c in cards] == ["IRNSS-1B", "QZS-3 (Michibiki-3)", "QZS-6 (Michibiki-6)"]
    assert all('class="geo-say">Over the last' in c for c in cards)


def _sky_and_ground(at):
    at.session_state["scope"] = "BeiDou-3"
    at.session_state["geo_section"] = "Sky and ground"
    _on("Geometry")(at)


def _heads(at):
    return [b for b in htmls(at) if b.startswith('<div class="geo-head">')]


def test_sky_and_ground_starts_at_your_place_and_says_when_each_satellite_is_in_view():
    at = run(_sky_and_ground)

    assert _heads(at)[0] == '<div class="geo-head">The sky above Beijing, China</div>'
    # Every tracked satellite is either a row or named as having no orbit data (the three added on 8 Nov 2026 have
    # none in the frozen test data).
    no_data = [n for body in htmls(at) if "No orbit data, so not drawn: " in body
               for n in body.split("No orbit data, so not drawn: ")[1].split("<")[0].split(", ")]
    timeline = next(chart.proto.spec for chart in at.get("plotly_chart") if '"categoryarray"' in chart.proto.spec)
    assert len(json.loads(timeline)["layout"]["yaxis"]["categoryarray"]) == len(BEIDOU3_SATS) - len(no_data)   # a lane each
    assert set(no_data) <= {"BeiDou-2 IGSO-6", "BeiDou-2 IGSO-7", "BeiDou-3S IGSO-2S"}
    assert any("in view now" in body and "position error</span>" in body and "worked out, not measured" in body
               for body in htmls(at))   # the place, in a line, the metre figure's caveat behind its words


# ---- the two places: where each starts ----

def _two_places(scope, **session):
    """(your place, the place to compare, the line under each) on Position quality for one constellation, with the
    session as given: "_zone" is the browser's time zone as ui.shell keeps it, "viewer_position" the browser's answer."""
    def setup(at):
        at.session_state["scope"] = scope
        for key, value in session.items():
            at.session_state[key] = value
        _on("Geometry")(at)

    at = run(setup)
    stands = [args["labels"][args["index"]] for args in (wheel(at, f"geo_{who}_{scope}") for who in ("you", "vs"))]
    why = [body.split(">")[1].split("<")[0] for body in htmls(at) if body.startswith('<p class="geo-why">')]
    return at, stands, why


def test_your_place_is_the_default_when_the_browser_gives_neither_a_position_nor_a_time_zone():
    at, stands, why = _two_places("BeiDou-3")   # in tests the frame that asks the browser answers nothing

    assert stands[0] == "Beijing, China" and why[0] == "default"
    assert "viewer_position" not in at.session_state   # nothing kept until the browser answers
    assert any(e.proto.component_name.endswith("browser_position") for e in at.get("component_instance"))   # it was asked


def test_your_place_follows_the_time_zone_and_says_so():
    _, stands, why = _two_places("NavIC", _zone="Asia/Tokyo")
    assert stands[0] == "Tokyo, Japan" and why[0] == "from your time zone: Asia/Tokyo"

    at, stands, why = _two_places("NavIC", _zone="America/Denver")   # no listed city near: the zone's own, by its name
    assert stands[0] == f"Denver ({gs.ZONE_CITY})" and why[0] == "from your time zone: America/Denver"
    assert any('<b class="gp">Denver (your time zone&#x27;s city)</b><small>39.74° N, 104.98° W</small>' in body for body in htmls(at))


def test_your_place_is_the_browsers_position_once_given_and_sky_and_ground_follows_it():
    def setup(at):
        at.session_state["viewer_position"] = (12.3, 77.6)   # as the frame's answer leaves it: to 0.1°, in the session
        at.session_state["_zone"] = "Asia/Tokyo"
        at.session_state["geo_section"] = "Sky and ground"
        _on("Geometry")(at)

    _, stands, why = _two_places("NavIC", viewer_position=(12.3, 77.6), _zone="Asia/Tokyo")
    assert stands[0] == "Your location (12.3° N, 77.6° E)" and why[0] == "from your browser&#x27;s location"

    sky = run(setup)
    assert _heads(sky)[0] == '<div class="geo-head">The sky above Your location (12.3° N, 77.6° E)</div>'
    assert sky.text_input(key="geo_coords_NavIC").value == "12.3, 77.6"
    assert not any(e.proto.component_name.endswith("browser_position") for e in sky.get("component_instance"))   # not asked twice
    assert not sky.query_params   # never in the address


def test_sky_and_ground_moves_with_your_place_until_another_place_is_picked_there():
    def setup(at):
        at.session_state["geo_section"] = "Sky and ground"
        _on("Geometry")(at)
        at.run()   # drawn first for the default, as before the browser has answered
        at.switch_page("views/geometry.py")
        at.session_state["viewer_position"] = (12.3, 77.6)

    def picked_first(at):
        setup(at)
        at.session_state["geo_where_NavIC"] = ("Capital (Delhi)", 28.61, 77.21)   # the reader's own pick in this section

    assert _heads(run(setup))[0] == '<div class="geo-head">The sky above Your location (12.3° N, 77.6° E)</div>'
    assert _heads(run(picked_first))[0] == '<div class="geo-head">The sky above Capital (Delhi)</div>'


@pytest.fixture
def todays_file(monkeypatch):
    """A daily position-error file for today for every constellation (ui/uere_data.py), its own figure rising
    through the places in file order: 3.0 m, 3.1 m, ... so the lowest is the first listed. It counts the satellites
    the job would (ui/coverage_data.py counted), as the job's file does."""
    from ui import coverage_data, uere_data
    from ui import data as ui_data

    def published(name, day):
        named = {**gs.PLACES[name], **gs.CITIES}
        grid = lambda value: [[value(i)] * 96 for i in range(len(named))]
        counted = coverage_data.counted(ui_data.load(name), name)
        case = {"satellites": counted, "no_data": None, "sigma_cm": grid(lambda i: 300 + 10 * i),
                "seen": grid(lambda i: 8), "pdop_x100": grid(lambda i: 150),
                "terms_cm": {t: grid(lambda i: 50) for t in uere_data.TERMS}, "iono_without_map": 0, "sis_assumed": [],
                "flagged": []}
        return {"version": 1, "day": day, "made": f"{day}T07:00:00Z", "start": f"{day}T00:00:00Z", "window_minutes": 15,
                "windows": 96, "mask_deg": float(gs.ELEVATION_MASK_DEG), "models": {}, "sources": {},
                "sis_source": "published", "missing": [],
                "points": {"lat": [p[0] for p in named.values()], "lon": [p[1] for p in named.values()],
                           "place": list(named)},
                "cases": {kind: case for kind, *_ in gs.CASE_ROW_LABELS}}

    monkeypatch.setattr(uere_data, "published", published)
    # the file counts in-service satellites, so the page must have read the operating status: every satellite in service
    from almanac import snapshot as almanac_snapshot
    from ui import data
    from ui.almanac_status import dashboard_registry_rows
    decisions = [{"entity": row["svn"], "kind": "operating_status", "value": "in service"}
                 for part in data.SATELLITES for row in dashboard_registry_rows(part).values()]
    monkeypatch.setattr(almanac_snapshot, "read_for_page", lambda now=None: {
        "snapshot": {"satellites": [], "decisions": decisions}, "live": True, "error": None})


def test_a_place_picked_by_hand_stands_for_the_session_whatever_the_browser_says(todays_file):
    _, stands, why = _two_places("BeiDou-3", viewer_position=(12.3, 77.6), geo_you_picked="Lima, Peru",
                                 **{"geo_vs_picked_BeiDou-3": "Cairo, Egypt"})

    assert stands == ["Lima, Peru", "Cairo, Egypt"] and why == ["chosen by you", "chosen by you"]
    _, other, why = _two_places("QZSS", geo_you_picked="Lima, Peru", **{"geo_vs_picked_BeiDou-3": "Cairo, Egypt"})
    assert other[0] == "Lima, Peru" and other[1] != "Cairo, Egypt"   # your place for every constellation; the other, for its own
    assert why[1] == "lowest position error from QZSS alone now"


def test_the_place_with_the_lowest_position_error_is_the_first_of_the_lowest_and_none_without_a_position():
    rows = [_row("far", 4, 9.0), _row("none", 3, None), _row("best", 9, 1.2), _row("as good", 9, 1.2)]

    assert gd.best_place(rows) == "best" and gd.best_place(rows[:2]) == "far"
    assert gd.best_place([_row("none", 3, None)]) is None and gd.best_place([]) is None


@pytest.mark.parametrize("scope", ["QZSS", "BeiDou-3"])
def test_compare_with_starts_at_the_listed_place_with_the_lowest_position_error_now(scope, todays_file):
    at, stands, why = _two_places(scope)

    assert unescape(why[1]) == f"lowest position error from {systems.full_name(scope)} alone now" and stands[1] in gs.CITIES and stands[1] != stands[0]
    cards = next(body for body in htmls(at) if body.startswith('<div class="geo-places">'))
    metres = [float(m.replace(",", "")) for m in re.findall(r'class="geo-metres[^"]*">&asymp; ([\d.,]+) m<', cards)]
    assert len(metres) == 2 and metres[1] <= metres[0]   # no worse than your place, which is a listed place too


def test_compare_with_keeps_the_default_and_says_why_when_no_listed_place_has_a_position(monkeypatch):
    _navic_operating_snapshot(monkeypatch)
    _, stands, why = _two_places("NavIC")   # fewer than 4 NavIC satellites in service in the test data

    assert stands == ["Hyderabad, India", "Chongqing, China"]
    assert why[1] == "default: no listed place has a position from NavIC alone now"
    _, stands, _ = _two_places("NavIC", geo_you_picked="Chongqing, China")   # never the same place twice
    assert stands == ["Chongqing, China", "Hyderabad, India"]


def test_navic_from_inside_its_service_area_says_all_stay_in_view_and_draws_no_timeline(monkeypatch):
    _navic_operating_snapshot(monkeypatch)

    def setup(at):
        at.session_state["geo_section"] = "Sky and ground"
        _on("Geometry")(at)

    at = run(setup)

    lines = [body for body in htmls(at) if "none rises or sets" in body]
    assert len(lines) == 1 and lines[0].startswith('<div class="notice ok" role="status">All ')
    assert "NavIC satellites in service stay above the 5° elevation mask at Hyderabad, India for the whole 48 hours" in lines[0]
    specs = [chart.proto.spec for chart in at.get("plotly_chart")]
    assert not any('"categoryarray"' in spec for spec in specs)   # no lanes and no bands: nothing rises or sets
    assert not any("is in view above" in str(box.label) for box in at.checkbox)
    nodes = [box for box in at.checkbox if "Each satellite's node" in str(box.label)]
    assert nodes and all(box.value for box in nodes)   # the node table is open until the reader closes it
    assert any("--map-wide:" in body and 'aria-label="Map key"' in body for body in htmls(at))   # the map's key and its shape


def test_a_typed_place_moves_the_sky_there_and_a_bad_one_says_why():
    def typed(text):
        def setup(at):
            at.session_state["geo_section"] = "Sky and ground"
            _on("Geometry")(at)
            at.run()
            at.switch_page("views/geometry.py")   # AppTest's next run starts from the dashboard's first page otherwise
            at.text_input(key="geo_coords_NavIC").input(text)
        return setup

    moved = run(typed("12.5 N, 80.25 E"))
    wrong = run(typed("120, 80"))

    assert _heads(moved)[0] == '<div class="geo-head">The sky above 12.50° N, 80.25° E</div>'
    assert moved.session_state["geo_pick_NavIC"] is None and wheel(moved, "geo_pick_NavIC")["index"] == -1   # the placeholder
    assert any("Latitude must be between -90 and 90" in body for body in htmls(wrong))
    assert _heads(wrong)[0] == '<div class="geo-head">The sky above Hyderabad, India</div>'


def _asked(scope, when, lat=22.5, lon=77.5, **session):
    """Geometry opened by the button on Overview's graph (ui/shell.py open_sky)."""
    def setup(at):
        at.session_state["scope"] = scope
        for key, value in session.items():
            at.session_state[key] = value
        at.session_state["geometry_jump"] = {"name": scope, "lat": lat, "lon": lon, "when": when}
        _on("Geometry")(at)
    return setup


def _sky_page(at):
    """What the sky's own page was given: its steps, in the frame's html."""
    page = next(e.proto.srcdoc for e in at.get("iframe") if 'id="sky"' in e.proto.srcdoc)
    return json.loads(re.search(r"const DATA = (.*);\n", page).group(1))


@pytest.mark.usefixtures("history_day")
def test_a_moment_asked_for_on_overview_shows_that_sky_there_and_then_and_a_way_back_to_now():
    when = (datetime.now(timezone.utc) + timedelta(hours=5)).replace(minute=15, second=0, microsecond=0)
    at = run(_asked("NavIC", when, geo_mask=30))

    said = gf.clock_words(when, timezone.utc)
    head = re.sub(r"<sup>..</sup>", "", _heads(at)[0])   # 26th Dec (ui/dates.py)
    assert head == f'<div class="geo-head">The sky above 22.50° N, 77.50° E at {said}</div>'
    assert at.session_state["geo_section"] == "Sky and ground" and at.session_state["geo_mask"] == gs.ELEVATION_MASK_DEG
    sky = _sky_page(at)
    assert sky["steps"][0]["when"] == said
    line = next(body for body in htmls(at) if body.startswith('<p class="geo-say">'))
    assert f": {sky['steps'][0]['seen']} in view, PDOP " in line and "now" not in line and gs.GRAPH_PLACE in line
    assert line.count("22.50° N") == 1   # the place is said once

    at.switch_page("views/geometry.py")
    at.button(key="geo_now_NavIC").click().run()
    assert _heads(at)[0] == '<div class="geo-head">The sky above 22.50° N, 77.50° E</div>'
    assert not [b for b in at.button if b.key == "geo_now_NavIC"]


@pytest.mark.usefixtures("history_day")
def test_the_sky_asked_for_has_the_pdop_the_graph_s_job_works_out_for_the_same_place_and_moment():
    from ui import coverage_data, data
    when = datetime.now(timezone.utc).replace(minute=15, second=0, microsecond=0)
    at = run(_asked("NavIC", when))
    _, _, satellites = coverage_data.counted_set("NavIC", data.load("NavIC"))
    pdop, seen = coverage_data.day_grid(satellites, [22.5], [77.5], [when], gs.ELEVATION_MASK_DEG)
    line = next(body for body in htmls(at) if body.startswith('<p class="geo-say">'))
    assert f": {seen[0, 0]} in view, PDOP {pdop[0, 0]:.2f} (" in line


def test_the_sky_asked_for_says_so_when_beidou_s_other_part_has_no_orbit_data():
    at = run(_asked("BeiDou-3", datetime.now(timezone.utc)))   # the test data has no BeiDou-3 MEO
    line = next(body for body in htmls(at) if body.startswith('<p class="geo-say">'))
    assert "Only BeiDou-3 is counted; the graph counts both parts of BeiDou." in line


def test_the_button_on_overview_s_graph_opens_geometry(monkeypatch):
    when = datetime(2026, 12, 26, 15, 15, tzinfo=timezone.utc)
    state = {"scope": "NavIC", "compare": True, "page": "Overview"}
    monkeypatch.setattr(shell.st, "session_state", state)
    shell.open_sky("NavIC", 22.5, 77.5, when)
    assert state["page"] == "Geometry" and not state["compare"]
    assert state["geometry_jump"] == {"name": "NavIC", "lat": 22.5, "lon": 77.5, "when": when}


def test_coming_back_to_the_section_the_inputs_show_the_place_still_chosen():
    def setup(at):   # as after another section: the place is kept, the inputs' own state is gone
        _sky_and_ground(at)
        at.session_state["geo_where_BeiDou-3"] = ("Westernmost (Pamirs, Xinjiang)", 39.38, 73.5)

    at = run(setup)

    args = wheel(at, "geo_pick_BeiDou-3")
    assert args["labels"][args["index"]] == "Westernmost (Pamirs, Xinjiang)"
    assert at.text_input(key="geo_coords_BeiDou-3").value == "39.38, 73.5"


def test_a_click_on_a_satellite_marker_uses_its_position_not_its_words():
    from ui import geometry_data
    assert geometry_data.clicked_place({"customdata": [12.0, 80.0], "x": 1, "y": 2}) == (12.0, 80.0)            # a square
    assert geometry_data.clicked_place({"customdata": ["NVS-01", "0.0° N, 129.5° E"], "x": 129.5, "y": 0.0}) == (0.0, 129.5)
    assert geometry_data.clicked_place({"customdata": ["2026-10-20 05:00", "over …", "35,800 km"], "x": 55, "y": 9}) == (9, 55)
    assert geometry_data.clicked_place({"x": 55, "y": 9}) == (9, 55)


def test_too_few_satellites_say_so_once_for_the_constellation_and_name_them():
    line = gf.too_few_line("NavIC", ["IRNSS-1B", "NVS-01", "<x>"], "In service", more=True)

    assert "NavIC has" in line and "3 satellites</span>" in line and "needs 4" in line and "Choose All" in line
    assert "NavIC: 3 satellites in service now</span>" in line   # the count opens their names under a lead line
    assert all(f"<b>{name}</b>" in line for name in ("IRNSS-1B", "NVS-01", "&lt;x&gt;"))
    assert "Choose All" not in gf.too_few_line("NavIC", ["A"], "In service") and "1 satellite<" in gf.too_few_line("NavIC", ["A"], "All")
    assert gf.too_few_line("NavIC", list("ABCD"), "All") == ""


def test_the_city_map_is_exactly_as_wide_as_the_card_shape_and_stays_on_the_earth():
    for places, picks in (([(6, 68), (35, 97)], [(17, 78), (29, 106)]), ([(30, 130), (45, 145)], [(17, 78)]),
                          ([(-30, 30), (60, 170)], [(51, -0.1)]), ([(36, 120)], [(37, 125)])):
        (x0, x1), (y0, y1) = gf.map_ranges(places, picks)
        assert abs((x1 - x0) - gf.MAP_ASPECT * (y1 - y0)) < 1e-9 and -180 <= x0 and x1 <= 180 and -90 <= y0 and y1 <= 90
        assert x0 <= min(lon for _, lon in [*places, *picks]) and x1 >= max(lon for _, lon in [*places, *picks])
        assert y0 <= min(lat for lat, _ in [*places, *picks]) and y1 >= max(lat for lat, _ in [*places, *picks])
    assert gf.map_ranges([(-30, 30), (60, 170)], [(51, -0.1)]) == ([-180, 180], [-90, 90])


def test_the_maps_key_is_a_row_of_marks_with_words_and_no_hex():
    key = gf.quality_legend_html()

    assert key.count("<li>") == 5 and "swatch diamond" in key and "swatch square" in key and "swatch ring" in key
    assert "PDOP under 5" in key and "Your place" in key and not re.search(r"#[0-9a-fA-F]{3,6}\b", key)
    assert 'class="lead"' in key and "PDOP</span>" in key and " m<" not in key   # the dots are the layout's band


def test_a_one_step_pass_has_a_width_and_a_stretch_ends_at_the_first_step_below():
    from datetime import datetime, timedelta, timezone

    times = [datetime(2026, 11, 18, tzinfo=timezone.utc) + timedelta(minutes=10 * i) for i in range(6)]
    assert gd.windows_from([False, True, False, False, True, True], times) == [(times[1], times[2]), (times[4], times[5])]


def test_a_measure_without_a_range_is_never_called_outside_it():
    from ui.figures.geometry import outside

    assert not outside(5.0, None) and not outside(5.0, (3.0, 3.0)) and outside(5.0, (0.0, 4.0))


def test_a_pass_seen_only_at_the_last_step_still_has_a_bar():
    rows = [{"satellite": "late", "in_view": False, "windows": [(WHEN + timedelta(hours=24), WHEN + timedelta(hours=24))]}]
    fig = gf.view_timeline(rows, {}, WHEN, INDIA)
    bars = fig.data[0]
    assert bars.x[0] == gs.NEXT_STEP_MINUTES * 60 * 1000
    right = fig.layout.xaxis.range[1]
    right = datetime.fromisoformat(right) if isinstance(right, str) else right
    assert bars.base[0] + timedelta(milliseconds=bars.x[0]) <= right   # inside the axis, not clipped


def test_the_timeline_axis_is_labelled_in_the_viewers_clock():
    fig = gf.view_timeline([{"satellite": "up", "in_view": True, "windows": [(WHEN, WHEN + timedelta(hours=2))]}], {}, WHEN, INDIA)
    assert fig.layout.xaxis.ticktext[1].startswith(f"{(WHEN + timedelta(hours=6)).astimezone(INDIA):%H:%M}")


def test_a_bar_keeps_its_length_across_a_clock_change():
    """New York leaves daylight saving at 06:00 UTC on 1 Nov 2026: a 4-hour pass across it is still 4 hours long and
    starts where it does in UTC; only the labels are in the viewer's clock."""
    from zoneinfo import ZoneInfo

    now = datetime(2026, 11, 1, 3, 0, tzinfo=timezone.utc)
    rows = [{"satellite": "up", "in_view": False, "windows": [(datetime(2026, 11, 1, 4, 0, tzinfo=timezone.utc),
                                                             datetime(2026, 11, 1, 8, 0, tzinfo=timezone.utc))]}]
    fig = gf.view_timeline(rows, {}, now, ZoneInfo("America/New_York"))
    bars = fig.data[0]
    assert bars.x[0] == 4 * 3600 * 1000 and bars.base[0] == datetime(2026, 11, 1, 4, 0)
    assert list(bars.text) == ["rises 00:00"]   # 04:00 UTC is midnight in New York, still on daylight time


# ---- in view by plane, and planes in colour ----

def test_each_planes_share_in_view_runs_from_a_day_before_now_to_a_day_after():
    satellites = {"A1": _Made(lambda m: 20 if m >= 0 else 0), "A2": _Made(lambda m: 20 if m < 0 else 0),   # rises, sets at now
                  "B1": _Made(lambda m: 40), "B2": _Made(lambda m: -5), "B3": _Made(lambda m: -5)}
    groups = [("MEO · plane A", ["A1", "A2", "gone"]), ("MEO · plane B", ["B1", "B2", "B3"]), ("MEO · plane C", ["gone"])]

    times, shares = gd.share_in_view(satellites, groups, 0, 0, WHEN, MASK)

    assert times[0] == WHEN - timedelta(hours=gs.SHARE_HOURS) and times[-1] == WHEN + timedelta(hours=gs.SHARE_HOURS)
    assert len(times) == 2 * gs.SHARE_HOURS * 60 // gs.SHARE_STEP_MINUTES + 1
    assert [s["group"] for s in shares] == ["MEO · plane A", "MEO · plane B"]   # a plane with no positions is left out
    assert shares[0]["names"] == ["A1", "A2"] and set(shares[0]["share"]) == {0.5}   # one of the two up at every step
    assert set(shares[1]["share"]) == {1 / 3}

    fig = gf.share_bands(times, shares, WHEN, INDIA)

    assert [t.name for t in fig.data] == ["plane A", "plane B"] and fig.data[0].line.color == palette.PLANE_COLOURS[0]
    # each band's name and count above it, never in a column beside it where a long name was cut off
    assert [a.text for a in fig.layout.annotations] == ["<b>plane A</b>  1 of 2 in view now", "<b>plane B</b>  1 of 3 in view now"]
    assert [a.y for a in fig.layout.annotations] == [fig.layout.yaxis.domain[1], fig.layout.yaxis2.domain[1]]
    assert not fig.layout.yaxis.showticklabels and fig.layout.yaxis.domain[0] > fig.layout.yaxis2.domain[1]   # room for the words
    assert any(s.line.color == palette.ACCENT for s in fig.layout.shapes)
    assert fig.layout.height == (gf.BAND_PX + gf.BAND_LABEL_PX) * 2 + gf.TIME_AXIS_PX + 8
    now_tick = fig.layout.xaxis.ticktext[len(fig.layout.xaxis.ticktext) // 2]
    assert "<b>now</b>" in now_tick and "var(--accent-ink)" in now_tick and not any("now" == a.text for a in fig.layout.annotations)
    lanes = gf.view_timeline([], {}, WHEN, INDIA, hours=gs.SHARE_HOURS, before_hours=gs.SHARE_HOURS)
    assert lanes.layout.margin.l == fig.layout.margin.l and not lanes.layout.margin.autoexpand   # one time axis for both
    assert lanes.layout.xaxis.range[0] == fig.layout.xaxis.range[0] and lanes.layout.xaxis.tickvals == fig.layout.xaxis.tickvals


def test_the_ground_map_has_no_height_of_its_own_and_its_card_takes_the_shape_of_its_degrees(beidou):
    tracks, here = gd.ground_tracks(beidou, WHEN, gs.TRACK_WINDOWS[1])

    fig = gf.ground_map(tracks, here, TYPES, CHINA_KEY_POINTS, ("Lhasa", 29.7, 91.1), [("Beijing", 39.9, 116.4)])
    style = gf.map_shape_style(fig, "geo_gmap_BeiDou_3")
    key = gf.ground_map_key(list(tracks), TYPES)

    assert fig.layout.height is None and fig.layout.showlegend is False and fig.layout.yaxis.scaleanchor == "x"
    (west, east), (south, north) = fig.layout.xaxis.range, fig.layout.yaxis.range
    assert f"--map-wide:{(east - west) / (north - south):.4f}" in style and style.startswith("<style>.st-key-geo_gmap_BeiDou_3{")
    assert f"--map-sides:{gf.MAP_MARGIN['l'] + gf.MAP_MARGIN['r']}px" in style and f"--map-ends:{gf.MAP_MARGIN['t'] + gf.MAP_MARGIN['b']}px" in style
    assert key.count("<li>") == 5 and "swatch diamond" in key and "geostationary" in key and "inclined geosynchronous" in key
    assert gs.MAP_KEY["places"] in key and gs.MAP_KEY["places"] not in gf.ground_map_key(list(tracks), TYPES, places=False)
    assert not re.search(r"#[0-9a-fA-F]{3,6}\b", key)


def test_every_tooltip_body_is_a_lead_line_and_short_lines_in_spans():
    bands = {"INCLINATION": (27.0, 31.0), "central_lon": (55.0, 55.0)}
    series = {"INCLINATION": _readings("INCLINATION", [28.9, 29.125])}
    cards = [gf.trends_key(series, "A", bands), gf.trends_key({}, "A", {}, gs.MEO_TRENDS), gf.dop_tip("GDOP"), gf.dop_tip("TDOP"),
             gf.dop_grid([]), gf.too_few_line("NavIC", ["IRNSS-1B"], "All"), gf.error_tip("position error")]

    for card in cards:
        assert '<span class="tt-lead">' in card and '<span class="tt-item">' in card
        assert not re.search(r'role="tooltip"[^>]*>(?:(?!</span></span></span>).)*<(?:ul|p|div|li)\b', card)   # spans only
    assert "; now 29.125 degrees; target 27 to 31 degrees" in cards[0]   # the latest reading, then what it should be
    assert "target 55 degrees east" in cards[0] and cards[0].count("tt-item\"") == 4
    assert cards[1].count("tt-item\"") == len(gs.MEO_TRENDS) and "; target" not in cards[1] and "; now" not in cards[1]
    assert "GDOP: geometric dilution of precision" in cards[2] and "Should be" in cards[2] and "Should be" not in cards[3]


def test_a_plane_has_one_colour_on_the_map_in_the_sky_and_in_the_lanes(beidou):
    names = list(beidou)
    types = {name: f"MEO · plane {'ABC'[i % 3]}" for i, name in enumerate(names)}
    tracks, here = gd.ground_tracks(beidou, WHEN, gs.TRACK_WINDOWS[1], hours=gs.TAIL_HOURS)

    fig = gf.ground_map(tracks, here, types, {}, ("Delhi", 28.6, 77.2), labels=False)

    drawn = fig.data[1:1 + len(tracks)]
    assert {t.name: t.line.color for t in drawn} == {"plane A": palette.PLANE_COLOURS[0], "plane B": palette.PLANE_COLOURS[1],
                                                     "plane C": palette.PLANE_COLOURS[2]}
    assert sum(t.showlegend for t in drawn) == 3   # one legend entry per plane
    now = next(t for t in fig.data if t.name == "now")
    assert now.mode == "markers" and "key places" not in {t.name for t in fig.data}   # names on hover only; no key places
    assert gf.colour("MEO · plane 2") == palette.PLANE_COLOURS[1] and gf.colour("MEO · plane Extended") == palette.INK
    from ui.components.sky_view import sky_payload
    payload = sky_payload(gd.sky_frames(beidou, 28.6, 77.2, WHEN, MASK, hours=0),
                          gd.sky_paths(beidou, 28.6, 77.2, WHEN, hours=0), types, MASK, INDIA)
    assert [k["words"] for k in payload["key"]] == ["plane A", "plane B", "plane C"]
    assert payload["labels"] == (len(beidou) <= gs.LABEL_MAX)   # with many satellites, names on hover only
    assert [k["colour"] for k in payload["key"]] == ["var(--plane-1)", "var(--plane-2)", "var(--plane-3)"]
    rows = [{"satellite": name, "in_view": False, "windows": []} for name in names]
    planes = [lane.split(" · ")[1] for lane in gf.view_timeline(rows, types, WHEN, INDIA).layout.yaxis.categoryarray]
    assert planes == sorted(planes)   # each satellite's lane under its plane


def test_without_the_days_position_error_file_the_cards_say_no_data_and_why():
    at, _, _ = _two_places("BeiDou-3")   # tests publish no file (tests/conftest.py)
    cards = next(body for body in htmls(at) if body.startswith('<div class="geo-places">'))
    assert cards.count('class="geo-metres num') == 2 and "the position-error file could not be read" in cards
    assert "&asymp;" not in cards and "× 5 m" not in cards
    assert '<span class="geo-metres num idle">no data</span>' in cards   # grey: no data is no verdict, never green


def test_with_the_days_file_the_cards_show_its_metres(todays_file):
    at, stands, _ = _two_places("BeiDou-3")
    cards = next(body for body in htmls(at) if body.startswith('<div class="geo-places">'))
    assert re.search(r'class="geo-metres[^"]*">&asymp; \d+\.\d m<', cards) and "could not be read" not in cards


def test_the_map_named_is_the_one_used_and_the_dual_factor_is_not_one_constellations():
    esa = {**READ, "sources": {"ionosphere": {"day": "2026-12-16", "name": "ESA rapid global ionosphere map"},
                               "signals_day": "2026-12-16"}}
    cards = gf.place_cards(_row("A", 9, 1.5), _row("B", 9, 2.0),
                           {"A": [_case("own_single", 7.5, 1.5, read=esa), _case("own_dual", 3.0, 1.5, read=esa)]}, "NavIC")
    assert ">ESA rapid global ionosphere map (© Navigation Support Office at ESA/ESOC 2026)</a>, 16 Dec" in cards and "CODE rapid" not in cards
    assert "ESA0OPSRAP_20263500000_01D_01H_GIM.INX.gz" in cards
    assert "2.6 for L1 and L5" not in cards
    assert "CODE global ionosphere map of the day before" not in gs.POSITION_ERROR[2][1]


def test_satellites_off_the_map_are_said_to_be_assumed():
    case = {**_case("own_single", 7.5, 1.5), "no_map": 2}
    cards = gf.place_cards(_row("A", 9, 1.5), _row("B", 9, 2.0), {"A": [case]}, "NavIC")
    assert "2 had no ionosphere map value: half the broadcast correction, assumed" in cards


def test_a_place_read_at_a_nearby_point_says_so_on_the_card_and_in_its_line():
    row = {**_row("Your location (22.0° N, 87.0° E)", 9, 1.5), "read_km": 75.0}
    assert "at the nearest point worked out, 75 km away" in gf.place_cards(row, _row("B", 9, 2.0))
    assert "at the nearest point worked out, 75 km away" in gf.place_line(row)


def test_broadcast_signal_in_space_names_urasisa_and_the_assumed_share():
    # Grok: with SIS_SOURCE "broadcast" the tooltip still cited the published papers, and never said assumed
    sent = {**READ, "sis_source": "broadcast"}
    case = {**_case("multi_single", 1.9, 0.6, read=sent), "sis_assumed": 22}
    cards = gf.place_cards(_row("A", 9, 1.5), _row("B", 9, 2.0), {"A": [case]}, "NavIC")
    assert ">broadcast<" in cards and "each satellite&#x27;s own URA/SISA" in cards
    assert "22 broadcast no accuracy and take the published figure, assumed" in cards


def test_without_the_operating_status_the_page_counts_no_satellite_and_says_why(monkeypatch):
    """25 Dec: it counted every satellite, so a position looked better than it is."""
    from almanac import snapshot as almanac_snapshot
    monkeypatch.setattr(almanac_snapshot, "read_for_page", lambda now=None: {"snapshot": None, "live": False, "error": "x"})
    bodies = [unescape(body) for body in htmls(run(_on("Geometry")))]
    assert any(gs.NO_STATUS in body for body in bodies) and not any('class="geo-' in body for body in bodies)


def test_a_single_frequency_case_with_nothing_left_is_not_called_a_dual_frequency_gap():
    words = gf._case_words({"kind": "own_single", "no_data": "none", "read": READ, "day": "16 Dec"})
    assert words == gs.CASE_NO_DATA_NONE_LEFT and "two civil bands" not in words[1]


def test_a_file_window_without_a_position_says_so_where_the_page_has_one(todays_file, monkeypatch):
    # Grok: live PDOP but no position in the file's 15 minutes showed "no data" with no reason
    from ui import uere_data
    full = uere_data.published

    def blank(name, day):
        payload = full(name, day)
        for case in payload["cases"].values():
            case["sigma_cm"] = [[None] * 96 for _ in case["sigma_cm"]]
            case["seen"] = [[3] * 96 for _ in case["seen"]]
        return payload

    monkeypatch.setattr(uere_data, "published", blank)
    at, _, _ = _two_places("BeiDou-3")
    cards = next(body for body in htmls(at) if body.startswith('<div class="geo-places">'))
    you = cards.split('<div class="geo-place ')[1]
    assert re.search(r"<small>at \d\d:(00|15|30|45) UTC: 3 counted, 4 needed</small>", you)
    assert re.search(r'class="geo-metres num idle">no position<', you) and "no data" not in you   # one answer, not two


def test_the_sky_line_and_a_window_without_a_position_say_why():
    row = {**_row("Kolkata, India", 9, 1.3, metres=None), "error_note": "the position-error file could not be read"}
    assert "the position-error file could not be read" in gf.place_line(row)
    assert gf.window_note(5, "08:45 UTC") == "at 08:45 UTC: layout too poor"
    assert gf.window_note(3, "08:45 UTC") == "at 08:45 UTC: 3 counted, 4 needed"
    assert gf.file_words({"status": "satellites", "differ": "GPS BIIF-1"})[1] == (
        "worked out for other satellites than the page counts now: GPS BIIF-1")


def test_a_place_whose_satellites_all_flag_themselves_says_so_not_a_window_gap():
    # Grok: "0 counted, 4 needed" where every counted satellite broadcast an accuracy over 6,144 m
    read = {"status": "ok", "cases": {"own_single": {"no_data": "none", "used": 0}}}
    assert gf.error_note(read, _row("Hyderabad, India", 6, 2.0, metres=None)) == gs.CASE_NO_DATA_NONE_LEFT[1]
    gap = {"status": "ok", "at": "08:45 UTC", "cases": {"own_single": {"no_data": None, "metres": None, "seen": 3}}}
    assert gf.error_note(gap, _row("Hyderabad, India", 6, 2.0, metres=None)).endswith("3 counted, 4 needed")
    case = {**_case("own_single", seen=6), "live_seen": 3}
    assert gf._case_words(case)[1] == "3 in view, 4 needed"


def test_multi_constellation_no_position_counts_a_clock_per_constellation_and_dual_shares_only_the_troposphere():
    # Grok: 3 GPS + 1 Galileo is "no position" because 5 are needed, not a poor layout
    case = {**_case("multi_single", seen=4), "metres": None}
    assert gf._case_words(case)[1] == gs.CASE_NO_POSITION_MULTI[1].format(seen=4)
    dual = gf.place_cards(_row("A", 9, 1.5), _row("B", 9, 2.0), {"A": [_case("multi_dual", 0.8, 0.7)]}, "NavIC")
    assert "mostly the ionospheric delay error (1.40 m)" in dual   # on dual frequency its residual is not shared
    assert ('href="https://www.gsc-europa.eu/sites/default/files/sites/all/files/Galileo-OS-SDD_v1.3.pdf" '
            'target="_blank" rel="noopener noreferrer" aria-label="assumed: Galileo OS Service Definition Document 1.3, Table 34">'
            'assumed</a>') in dual


def test_a_card_without_shares_still_leads_with_its_metres_and_an_all_off_map_ionosphere_is_assumed():
    # Grok: a file made before the shares showed a card without its metres
    plain = {**_case("own_single", 7.5, 1.5), "share": {}}
    cards = gf.place_cards(_row("A", 9, 1.5), _row("B", 9, 2.0), {"A": [plain]}, "NavIC")
    assert '<span class="geo-tip-top"><span class="geo-tip-num num">≈ 7.5 m</span></span>' in cards
    # Grok: every satellite off the map leaves the half-model guess: assumed, not measured, and not shared
    off = {**_case("own_single", 7.5, 1.5), "no_map": 8, "seen": 8}
    cards = gf.place_cards(_row("A", 9, 1.5), _row("B", 9, 2.0), {"A": [off]}, "NavIC")
    assert "mostly the ionospheric delay error (1.40 m)" in cards and "shared across the sky" not in cards
    assert '<span class="geo-tip-kind k-assumed">assumed</span>' in cards
    assert gs.CASE_FACT_NO_MAP.format(n=8) in cards and "Ionosphere map:" not in cards   # said once, as a fact


def test_every_source_a_card_names_is_a_link_that_opens_in_a_new_tab():
    # the founder (19 Dec), a standing rule: any source named in a tooltip gets a dotted-underline link
    cards = gf.place_cards(_row("A", 9, 1.5), _row("B", 9, 2.0),
                           {"A": [_case("own_single", 7.5, 1.5), _case("own_dual", 3.0, 1.5)]}, "NavIC")
    for href in ("https://ilrs.gsfc.nasa.gov/docs/2015/IONITM_15_IRNSS_Montenbruck.pdf",     # NavIC's published error
                 "https://gssc.esa.int/navipedia/GNSS_Book/ESA_GNSS-Book_TM-23_Vol_I.pdf",  # DO-229 troposphere
                 "https://ec.europa.eu/docsroom/documents/15641/",                           # ARAIM receiver
                 "https://network.igs.org/IISC00IND"):                                        # the IISC check
        assert f'href="{href}' in cards
    assert all('target="_blank" rel="noopener noreferrer"' in link for link in cards.split("<a ")[1:]
               if "data-open" not in link)
    assert 'class="tt-src geo-tip-kind k-measured"' in cards and 'class="tt-src geo-tip-kind k-modelled"' in cards


def test_nothing_inside_a_case_card_opens_a_hover_box_and_its_foot_leads_to_the_help_that_says_it():
    # the founder (20 Dec): the browser's own hover boxes inside the card; their words are in the page's help instead
    from ui import geometry_help
    off = {**_case("own_single", 7.5, 1.5), "no_map": 8, "seen": 8}
    cards = gf.place_cards(_row("A", 9, 1.5), _row("B", 9, 2.0), {
        "A": [_case(kind, 7.5, 1.5) for kind, *_ in gs.CASE_ROW_LABELS], "B": [off, _case("own_dual", seen=2)]}, "NavIC")
    tips = cards.split('<span class="geo-tip">')[1:]
    assert len(tips) == 6 and " title=" not in "".join(tips)
    foot = f'href="#{gs.CASE_HELP_ID}" data-open="{gs.HELP_KEY}"'
    assert all(foot in tip for tip in tips)
    body = geometry_help.body()
    assert body.count(f'id="{gs.CASE_HELP_ID}"') == 1   # the entry the foot goes to
    for term, name, meaning, _ in gs.CASE_TERM_ROWS:
        assert body.count(f'<span class="how-lab">{name}</span>') == 1 and f"<span>{escape(meaning)}</span>" in body
    assert "NavIC: 2 m inside the service area, 5 m outside it; the area is India and 1,500 km around" in body
    for tag in ("Measured", "Modelled", "Broadcast", "Assumed"):
        assert f'<span class="how-lab">{tag}</span>' in body
    for href in {href for href, _ in gs.CASE_SIS_PAPERS.values()} | {
            kind[1] for kinds in gs.CASE_KIND.values() for at, kind in kinds.items() if kind[1] and at != "broadcast"}:
        assert f'href="{escape(href)}" target="_blank"' in body, href   # each source by name, as a link
    said = {label: body.count(f'<span class="how-lab">{label}</span>') for label, _ in gs.POSITION_ERROR}
    assert all(n == (label not in gs._SAID_THERE) for label, n in said.items())   # each error once, by the card's name


def test_a_card_says_when_galileo_was_corrected_with_gps_s_model():
    from ui import uere_data
    file = {letter: uere_data.model_words(letter, {}) for letter in "EG"}   # a day without Galileo's coefficients
    own = {letter: uere_data.model_words(letter, {"GAL": [80.0, 0.0, 0.0]}) for letter in "EG"}
    before = {"E": {"iono_model": "klobuchar-gps", "iono_words": "GPS Klobuchar, not yet built"}}   # made before 27 Dec
    said = escape(gs.CASE_FACT_GALILEO)
    def tip(kind, letter, models):
        return gf._case_tip(_case(kind, metres=2.0, read={**READ, "letter": letter, "models": models}), "x")
    assert said in tip("own_single", "E", file) and said in tip("multi_single", "G", file)
    assert said in tip("own_single", "E", before) and "not yet built" not in tip("own_single", "E", before)
    assert said not in tip("own_single", "G", file) and said not in tip("own_dual", "E", file)
    assert said not in tip("own_single", "E", own) and said not in tip("multi_single", "G", own)


@pytest.mark.parametrize("days", [22, 74, 90])
def test_any_time_range_shows_the_files_metres(todays_file, days):
    # live, 20 Dec: the range shrinks itself to the days held (74 for Galileo, 22 for BeiDou), and every page then
    # said "no data"; the range never changes which satellites are counted
    at, _, _ = _two_places("BeiDou-3", window_days=days)
    cards = next(body for body in htmls(at) if body.startswith('<div class="geo-places">'))
    assert re.search(r'class="geo-metres[^"]*">&asymp; \d+\.\d m<', cards) and "no data" not in cards


@pytest.mark.parametrize("days", [22, 90])
def test_a_file_that_counted_other_satellites_gives_no_metres_of_its_own_and_names_them(todays_file, monkeypatch, days):
    from ui import uere_data
    full = uere_data.published

    def other(name, day):
        payload = full(name, day)
        for case in payload["cases"].values():
            case["satellites"] = [*case["satellites"][1:], "BEIDOU-3 M99"]
        return {**payload, "made": "2026-12-20T07:43:30Z"}

    monkeypatch.setattr(uere_data, "published", other)
    at, _, _ = _two_places("BeiDou-3", window_days=days)
    cards = next(body for body in htmls(at) if body.startswith('<div class="geo-places">'))
    assert "worked out for other satellites than the page counts now" in cards
    cards = re.sub(r"<sup>\w\w</sup>", "", cards)   # "20th", as the page writes a day
    # 26 Dec, live: three GLONASS satellites changed status after the file was made, and every error read "no data"
    rows = [row for row in cards.split('<div class="geo-case">')[1:]]
    assert len(rows) == 8
    for at_row, row in enumerate(rows):
        value = row.split('<span class="geo-case-value">')[1].split("</div>")[0]
        if at_row % 4 in [i for i, (kind, *_) in enumerate(gs.CASE_ROW_LABELS) if kind.startswith("multi")]:
            assert "&asymp;" in value and re.search(r"for \d\d:\d\d UTC, worked out 20 Dec 07:43 UTC with the satellites counted then", value)
        else:
            assert "no data" in value and "&asymp;" not in value
    assert "BEIDOU-3 M99" in cards


@pytest.mark.usefixtures("history_day")
def test_a_days_file_is_read_once_until_the_almanac_has_another(todays_file, monkeypatch):
    from ui import uere_data
    full, read, current = uere_data.published, [], ["a"]
    sent = lambda name, day: {**full(name, day), "sha256": current[0]}
    monkeypatch.setattr(uere_data, "published", lambda name, day: read.append(day) or sent(name, day))
    monkeypatch.setattr(uere_data.last_good, "version", lambda name, day=None: current[0])
    day, at = "2026-12-20", datetime(2026, 12, 20, 0, 10, tzinfo=timezone.utc)
    for hour in range(20):   # a new quarter hour each time
        assert uere_data.window("BeiDou-3", day, at + timedelta(hours=hour))["windows"] == 1
    assert len(read) == 1
    for version, reads in (("b", 2), (None, 2), ("b", 2)):   # made again; then the Almanac does not answer
        current[0] = version
        uere_data.window.clear()
        assert uere_data.window("BeiDou-3", day, at)["cases"] and len(read) == reads
    uere_data.window("BeiDou-3", "2026-12-21", at + timedelta(days=1))
    assert len(read) == 3 and list(uere_data._kept) == ["BeiDou-3"]   # one day held, not two
    # another file is listed and its download fails: the older copy from disk is shown, never taken for the new one
    for answer, metres in (({"sha256": None}, 300), (None, 300), ({"sha256": "d"}, 999)):
        def published(name, day):
            whole = full(name, day)
            grid = [[metres] * 96 for _ in whole["points"]["place"]]
            return answer and {**whole, **answer, "cases": {"own_single": {**whole["cases"]["own_single"], "sigma_cm": grid}}}
        monkeypatch.setattr(uere_data, "published", lambda name, day: published(name, day) or {})
        current[0] = "d"
        uere_data.window.clear()
        assert uere_data.window("BeiDou-3", "2026-12-21", at + timedelta(days=1))["cases"]["own_single"]["sigma_cm"][0] == [metres]
    # None and a figure past 16 bits come back as they were
    monkeypatch.setattr(uere_data, "published", lambda name, day: {**(whole := full(name, day)), "cases": {
        "own_single": {**whole["cases"]["own_single"], "sigma_cm": [[None, 40_000] * 48]}}})
    current[0] = "c"
    uere_data.window.clear()
    assert [uere_data.window("BeiDou-3", day, at + timedelta(minutes=m))["cases"]["own_single"]["sigma_cm"] for m in (0, 15)] == [[[None]], [[40_000]]]


def test_the_waiting_cards_have_the_real_cards_layout():
    """What the reader sees first is the layout the numbers then fill, so nothing moves when they come."""
    def layout(html):   # each tag and its classes, without what a number, its verdict and a tooltip bring
        html = re.sub(r'<span class="tt-card".*?</span></span>(?=</)', "", html, flags=re.S)
        return [(tag, *re.findall(r"\bgeo-[a-z-]+", "".join(re.findall('class="([^"]*)"', rest))))
                for tag, rest in re.findall(r"<(small|b|p|div|i)\b([^>]*)>", html)]

    rows = [{**_row(place, 9, 1.5), "metres": 1.2} for place in ("Kolkata, India", "Lima, Peru")]
    cases = {row["place"]: [_case(kind, 1.5, 1.5) for kind, *_ in gs.CASE_ROW_LABELS] for row in rows}
    waiting = gf.waiting_cards(*((row["place"], (row["lat"], row["lon"]), known) for row, known in zip(rows, (True, False))), "GPS")
    assert waiting.count("to-come") == 2 * (1 + 4 + 1) and waiting.count('aria-busy="true"') == 2
    assert not re.search(r"&asymp; [\d.]+ m", waiting)   # no number of ours before it is worked out
    assert 'class="later" aria-hidden="true">Lima, Peru' in waiting and '<b class="gp">Kolkata, India</b>' in waiting
    assert layout(waiting) == layout(gf.place_cards(*rows, cases, "GPS"))
    assert ("div", "geo-place") in {each[:2] for each in layout(waiting)}


def test_the_layout_comes_before_the_work_and_only_the_first_time(monkeypatch):
    from ui import coverage_data
    done, grid, cards = [], coverage_data.day_grid, gf.waiting_cards
    monkeypatch.setattr(coverage_data, "day_grid", lambda *args: done.append("work") or grid(*args))
    monkeypatch.setattr(gf, "waiting_cards", lambda *args: done.append("layout") or cards(*args))
    monkeypatch.setattr("ui.next_step_data.geometry_lines", lambda *args: done.append("next steps") or {})   # Orbit trends' own
    monkeypatch.setattr(shell, "DEFAULT_PAGE", "Geometry")   # each run is this page's
    st.cache_resource.clear()   # the cities worked out for another test

    def then(**state):
        def setup(at):
            assert done == ["layout", "work"]   # NavIC, on opening
            for key, value in state.items():
                at.session_state[key] = value
        at = run(setup)
        assert not any("to-come" in body for body in htmls(at) if "geo-place" in body)
        return done.count("layout"), done.clear(), st.cache_resource.clear()

    assert then()[0] == 1   # what is shown stays until its successor is ready
    assert then(scope="QZSS")[0] == 2   # another constellation's places are not on the page yet
    picks = {"NavIC": ["IRNSS-1B"], "QZSS": ["QZS-3 (Michibiki-3)"]}
    assert then(compare=True, compare_picks=picks)[0] == 3   # a heading now stands above NavIC, so both are in new places

    def one_leaves(at):
        at.session_state["compare"], at.session_state["compare_picks"] = True, picks
        at.run()
        done.clear()
        at.run()
        assert "layout" not in done   # both stay where they are
        at.session_state["compare_picks"] = {"QZSS": picks["QZSS"]}
    run(one_leaves)
    assert done.count("layout") == 1   # QZSS moves up to where NavIC's numbers were


@pytest.mark.usefixtures("history_day")
def test_the_page_keeps_one_window_of_a_file_not_the_whole_day(todays_file):
    from ui import uere_data
    whole = uere_data.published("BeiDou-3", "2026-12-20")
    at = datetime(2026, 12, 20, 17, 40, tzinfo=timezone.utc)
    kept = uere_data.window("BeiDou-3", "2026-12-20", at)
    assert kept["windows"] == 1 and kept["start"] == "2026-12-20T17:30:00Z"
    w = 17 * 4 + 2
    case, full = kept["cases"]["own_single"], whole["cases"]["own_single"]
    assert case["sigma_cm"] == [row[w:w + 1] for row in full["sigma_cm"]] and case["satellites"] == full["satellites"]
    assert uere_data.at_place(kept, "Delhi, India", 0, 0, at)["cases"] == uere_data.at_place(whole, "Delhi, India", 0, 0, at)["cases"]
    assert uere_data.window("BeiDou-3", "2026-12-20", at) is kept   # one shared copy, not one per call


def test_counted_names_come_from_the_multi_constellation_case_when_its_own_has_none_and_odd_files_read_as_none(
        monkeypatch):
    # Grok: every satellite of its own flagging itself leaves the own case without names; the multi-constellation
    # case still names them, among the others
    from ui import uere_data
    own = {"G01", "G02"}
    every = {"cases": {"own_single": {"satellites": [], "no_data": "none"},
                       "multi_single": {"satellites": ["E01", "R01"], "flagged": ["G01", "G02"], "no_data": None}}}
    assert uere_data.counted(every, own | {"G03"}) == own
    usable = {"cases": {"own_single": {"satellites": ["G01"], "flagged": ["G02"], "no_data": None}}}
    assert uere_data.counted(usable, own) == own
    assert uere_data.counted({"cases": {"own_single": {"satellites": None, "no_data": None}}}, own) is None
    assert uere_data.counted({}, own) is None
    # Grok: a window of 0 minutes, rows shorter than the windows said, or none at all, read as unreadable
    at = datetime(2026, 12, 20, 17, 30, tzinfo=timezone.utc)
    base = {"start": "2026-12-20T00:00:00Z", "window_minutes": 15, "windows": 96,
            "cases": {"own_single": {"satellites": ["G01"], "no_data": None, "sigma_cm": [[1] * 96]}}}
    for bad in ({"window_minutes": 0}, {"windows": 0},
                {"cases": {"own_single": {"satellites": ["G01"], "no_data": None, "sigma_cm": [[1] * 10]}}}):
        uere_data.window.clear()
        monkeypatch.setattr(uere_data, "published", lambda name, day, bad=bad: {**base, **bad})
        assert uere_data.window("GPS", "2026-12-20", at) == {}, bad


def test_a_place_with_a_dop_but_no_metres_has_no_position_error_not_no_position():
    """24 Dec, GLONASS: "no listed place has a position" stood over a PDOP of 1.7; only the metres were missing."""
    import ast
    source = (Path(gd.__file__).parents[1] / "views" / "geometry.py").read_text(encoding="utf-8")
    wanted = next(n for n in ast.parse(source).body if isinstance(n, ast.FunctionDef) and n.name == "_compare_place")
    space = {"st": SimpleNamespace(session_state={}), "gs": gs, "gd": gd, "systems": systems}
    exec(compile(ast.Module([wanted], []), "views/geometry.py", "exec"), space)
    cities = list(gs.CITIES)

    fixed = {name: _row(name, 9, None) | {"PDOP": 1.7} for name in cities}
    assert space["_compare_place"]("GLONASS", cities[0], fixed)[1] == (
        "default: no listed place has a position error from GLONASS alone now")
    none = {name: _row(name, 2, None) | {"PDOP": None} for name in cities}
    assert space["_compare_place"]("GLONASS", cities[0], none)[1] == (
        "default: no listed place has a position from GLONASS alone now")


def test_geometry_names_the_part_of_beidou_it_counts():
    at, _, why = _two_places("BeiDou-3")
    text = " ".join(htmls(at))
    assert "BeiDou-3 IGSO &amp; GEO alone" in text and "BeiDou-3 alone" not in text
    assert not why[1].endswith("from BeiDou-3 alone now")


def test_the_position_errors_card_is_four_lines_at_most_and_the_help_says_the_whole_of_it():
    from ui import geometry_help
    card = gf.error_tip("expected position error")
    assert card.count('class="tt-item"') <= 4 and "1.7 m" in card and "2.2 m" in card
    assert sum(len(label) + len(words) for label, words in gs.POSITION_ERROR_TIP) <= 260
    body = geometry_help.body()
    for label, words in gs.POSITION_ERROR:
        assert label in gs._SAID_THERE or escape(words) in body, label
    for fact in ("1.7 m", "2.2 m", "Selective Availability", "weighted least squares", "IISC"):
        assert fact in body
