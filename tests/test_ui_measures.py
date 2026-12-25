"""Each measure as "is" next to "should be": read from the health row and the settings, never a new score."""
import pandas as pd
import pytest

from config.config import DEFAULT_PARAMS
from ui import limits, measures, surfaces

GEO = {"Satellite": "IRNSS-1C", "Type": "GEO", "Current Drift (°/day)": -0.0203, "Incl. (°)": 6.784,
       "Target Incl. (°)": 5.0, "Incl. Dev. (°)": 1.784, "Designated Lon (°)": 83.0, "Current Mean Lon (°)": 82.64,
       "Lon Slot Deviation (°)": -0.36, "Lon Deviation Score": 100.0, "Altitude (km)": 35794.8,
       "Expected Interval (days)": 48.0, "Days Since Last": 80, "_last_maneuver": pd.Timestamp("2026-10-06 04:00"),
       "_maintenance_score": 82.0,
       "EW Maneuvers": 6, "NS Maneuvers": 0}
P = measures.thresholds("NavIC", {})


def test_drift_is_judged_against_the_gear_for_geo_and_two_degrees_for_tilted_orbits():
    assert measures.drift(GEO, P) == measures.cell("−0.0203°/d", "±0.05°/day", "ok", "drifting west",
                                                   {"value": -0.0203, "low": -0.05, "high": 0.05})
    fast = measures.drift({**GEO, "Current Drift (°/day)": 0.08}, P)
    assert fast["status"] == "warn" and fast["should"].endswith("outside")
    assert measures.drift({**GEO, "Type": "IGSO", "Current Drift (°/day)": 0.08}, P)["should"] == "±2°/day"
    assert measures.drift(GEO, measures.thresholds("NavIC", {"drift_tolerance_gso": 0.01}))["status"] == "warn"


def test_inclination_uses_the_target_and_tolerance_or_the_band_as_the_score_does():
    off = measures.inclination(GEO, measures.requirement("IRNSS-1C"), P)
    assert (off["now"], off["should"], off["status"]) == ("6.78°", "5° ±1° · outside", "warn")
    band = {"Incl. (°)": 40.0, "Target Incl. (°)": 43.0, "Incl. Dev. (°)": 0.0}
    assert measures.inclination(band, measures.requirement("QZS-2 (Michibiki-2)"), P)["should"] == "39 to 47°"
    assert measures.inclination({"Incl. (°)": 2.87}, measures.requirement("BeiDou-3 G1"), P)["should"] == "under 3°"


def test_qzss_takes_its_wider_tolerance_unless_the_gear_moves_it():
    assert measures.thresholds("QZSS", {})["inclination_tolerance"] == 4.0
    assert measures.thresholds("QZSS", {"inclination_tolerance": 2.0})["inclination_tolerance"] == 2.0
    assert measures.thresholds("NavIC", {})["inclination_tolerance"] == DEFAULT_PARAMS["inclination_tolerance"]


def test_longitude_is_in_its_slot_only_with_the_full_longitude_score():
    assert measures.longitude(GEO) == measures.cell("82.64°E", "slot 83.00°E ±0.5°", "ok", "−0.36° from its slot",
                                                    {"value": 82.64, "low": 82.5, "high": 83.5})
    assert measures.longitude({**GEO, "Lon Deviation Score": 42.3})["status"] == "warn"
    assert measures.longitude({**GEO, "Type": "IGSO"})["should"] == "slot 83.00°E ±5°"
    unknown = measures.longitude({**GEO, "Current Mean Lon (°)": "N/A"})
    assert (unknown["now"], unknown["note"]) == ("not known", "scored without this part")


def test_eccentricity_against_its_limit_when_one_is_set():
    assert measures.eccentricity(0.0002, {"ecc_max": 0.099})["status"] == "ok"
    assert measures.eccentricity(0.12, {"ecc_max": 0.099})["status"] == "warn"
    assert measures.eccentricity(0.0002, {})["should"] == "no limit set"


def test_upkeep_says_when_a_burn_is_late():
    assert measures.upkeep(GEO)["should"] == "every 48 d · overdue since day 72"
    assert measures.upkeep({**GEO, "Days Since Last": 50})["should"] == "every 48 d, overdue after 72"
    assert measures.upkeep({**GEO, "Expected Interval (days)": "N/A"})["should"] == "no pattern yet"


def test_orbit_types_follow_the_tilt_and_group_in_order():
    assert [measures.orbit_type(t, c) for t, c in [(2.0, "NavIC"), (29.0, "NavIC"), (40.0, "QZSS"), (None, "QZSS")]] \
        == ["GEO", "IGSO", "QZO", "Unclassified"]
    groups = measures.grouped({"a": "Other", "b": "QZO", "c": "GEO", "d": "MEO", "e": "GEO"})
    assert list(groups.items()) == [("GEO", ["c", "e"]), ("QZO", ["b"]), ("MEO", ["d"]), ("Other", ["a"])]


def test_status_counts_use_the_score_bands():
    scores = pd.DataFrame({"Overall Score": [95, 80, 79.9, 41, 39, None]})
    assert measures.status_counts(scores) == [("Healthy", 2), ("Fair", 1), ("Degraded", 1), ("Critical", 1)]


def test_the_window_runs_back_from_today_to_the_end_of_today():
    history = pd.DataFrame({"EPOCH": pd.to_datetime(["2026-07-18 00:00", "2026-07-19 00:00", "2026-10-17 23:00", "2026-10-19 00:00"]),
                            "satellite": "x"})
    kept = measures.in_window(history, 90, pd.Timestamp("2026-10-17"))
    assert list(kept["EPOCH"].dt.day) == [19, 17]


def test_burn_row_counts_each_kind_and_reads_the_pattern():
    burns = pd.DataFrame({"satellite": ["a", "a", "a", "b"], "kind": ["east-west", "east-west", "north-south", "east-west"]})
    health = {"EW Expected Interval (days)": 30.0, "EW Days Since Last": 50, "EW Pattern Confidence": "High",
              "NS Expected Interval (days)": "N/A", "NS Days Since Last": "N/A", "NS Pattern Confidence": None}
    east, north, days, ew, ns = measures.burn_row("a", burns, 89, health)
    assert (east["now"], north["now"], days["now"]) == ("2", "1", "89")
    assert ew == measures.cell("50 d ago", "every 30 d · overdue since day 45", "warn", "confidence high")
    assert ns["now"] == "no manoeuvres"
    assert [c["now"] for c in measures.burn_row("b", burns, None, None)] == ["1", "0", "–", "set aside", "set aside"]


def test_the_table_escapes_its_words_and_sets_figures_in_the_number_face():
    html = surfaces.table([("<b>", "<i>")], [("<script>", [measures.cell("1.5°", "&"), measures.cell("set aside")])])
    assert "<script>" not in html and "&lt;b&gt;" in html and "&amp;" in html
    assert '<b class="num idle">1.5°</b>' in html and '<b class="idle">set aside</b>' in html


def test_a_gauge_shades_the_allowed_range_in_its_middle_half_and_points_out_past_its_scale():
    inside, out = surfaces.gauge(0.0, -0.05, 0.05, "ok")
    assert not out and 'left:25.0%;width:50.0%' in inside and 'class="" style="left:50.0%"' in inside
    past, out = surfaces.gauge(0.3, -0.05, 0.05, "warn")   # far past the scale: an arrow at its end
    assert out and 'class="hi" style="left:100.0%"' in past and "gg warn out" in past
    under, out = surfaces.gauge(-0.07, -0.05, 0.05, "warn")   # outside but on the scale: a dot past the band
    assert out and 'class="" style="left:15.0%"' in under
    floor, out = surfaces.gauge(0.001, 0.0, 0.004, "ok", floor=True)   # eccentricity starts at 0
    assert 'left:0.0%;width:66.7%' in floor
    height, out = surfaces.gauge(35794.0, None, 35986.0, "idle", tick=35786.0)   # no lower limit, nominal ticked
    assert not out and '<b style="left:33.3%">' in height and 'left:0.0%;width:66.7%' in height


def test_a_measured_cell_says_outside_in_words_and_opens_its_limit_in_the_tooltip():
    html = surfaces.table([("Satellite", ""), ("Inclination", "the angle")],
                          [("IRNSS-1C", [measures.inclination(GEO, measures.requirement("IRNSS-1C"), P)])], head_tips=True)
    assert "<small>outside</small>" in html and "IRNSS-1C · Inclination" in html and "Allowed" in html
    assert '<small>the angle</small>' not in html and 'tt-card' in html   # the heading's definition is in the tooltip


def test_eccentricity_in_km_and_the_geostationary_limit():
    assert limits.ecc_swing_km(0.0005) == pytest.approx(42.164)   # 2 e a
    assert limits.GEO_ECC_MAX == pytest.approx(0.0043633, rel=1e-4)   # half the 0.5 degree slot, in radians
    geo = measures.eccentricity(0.0005, {"ecc_max": 0.099}, "GEO")
    assert geo["status"] == "ok" and "±42 km" in geo["note"] and "(±368 km)" in geo["should"]
    assert measures.eccentricity(0.01, {"ecc_max": 0.099}, "GEO")["status"] == "warn"   # QZSS's tilted-orbit limit is not GEO's
    assert measures.eccentricity(0.01, {"ecc_max": 0.099}, "IGSO")["status"] == "ok"


def test_weakest_words_give_the_measured_value_and_its_limit_from_the_limits_table():
    # 18 Dec live, IRNSS-1C: its card said "Inclination is its weakest measure (0)"; the limits table had 6.98°
    params = measures.thresholds("NavIC", {})
    tol = params["inclination_tolerance"]
    health = {"Satellite": "IRNSS-1C", "Type": "GEO", "Incl. (°)": 6.98, "Incl. Dev. (°)": 1.98, "Target Incl. (°)": 5.0}
    assert measures.part_words("Inclination", health, "NavIC", params) == \
        f"Inclination 6.98°, outside its limit of 5° ±{tol:g}°"
    inside = {**health, "Incl. (°)": 5.3, "Incl. Dev. (°)": 0.3}
    assert measures.part_words("Inclination", inside, "NavIC", params).startswith("Inclination 5.30°, inside its limit")
    # no value, or a part with no single measured value: None, and the card says what its score is instead
    assert measures.part_words("Inclination", {"Satellite": "IRNSS-1C", "Type": "GEO"}, "NavIC", params) is None
    assert measures.part_words("Upkeep", health, "NavIC", params) is None
    # weak on longitude means off its slot: the card's slot sentence says it ("off its slot, 0.60°"), not this
    assert measures.part_words("Longitude", {**health, "Designated Lon (°)": 83.0, "Current Mean Lon (°)": 83.6}, "NavIC",
                               params) is None


def test_the_limits_tables_count_leaves_out_a_last_manoeuvre_that_is_not_overdue():
    """24 Dec: BeiDou-3 read "9 outside a limit" over 5 marked rows: a Last manoeuvre cell is coloured by its score."""
    from ui import measures

    health = lambda since: {"Expected Interval (days)": 100, "Days Since Last": since, "_last_maneuver": pd.Timestamp("2026-08-01"),
                            "_maintenance_score": 60}   # noqa: E731
    within = [measures.cell("", status="ok")] * 5
    early, late = measures.upkeep(health(120)), measures.upkeep(health(160))   # overdue after 150

    assert early["status"] == late["status"] != "ok"
    assert measures.outside([("A", [*within, early]), ("B", [*within, late])]) == (1, ["last manoeuvre"])
    none_found = measures.upkeep({"Expected Interval (days)": "N/A", "Days Since Last": "N/A", "_maintenance_score": 0})
    assert none_found["status"] == "bad" and measures.outside([("C", [*within, none_found])]) == (0, [])   # no interval, no limit


def test_the_last_manoeuvre_column_says_whose_reading_it_is():
    from ui import measures

    tip = str(dict(measures.COLUMNS)["Last manoeuvre"])
    assert "the score's own detector" in tip and "365 days" in tip and "Station-keeping" in tip
    assert "window" not in measures.upkeep({"EW Maneuvers": 3, "NS Maneuvers": 1})["note"]


def test_the_last_manoeuvre_is_a_date_and_the_scored_count_stays_beside_it():
    """25 Dec: IRNSS-1B read 45 days here and 49 on Station-keeping: each page counts to a different newest record. A
    date does not depend on what it is counted to."""
    last = measures.upkeep(GEO)
    assert last["now"] == "6 Oct 2026"
    assert last["note"].startswith("80 days before its newest element set")
    assert last["gauge"]["value"] == 80   # the count the score reads, unchanged
    assert measures.upkeep({**GEO, "Days Since Last": "N/A", "_last_maneuver": None})["now"] == "none"


def test_a_measure_with_no_value_is_not_known_never_a_pass():
    p = measures.thresholds("NavIC", None)
    cells = {"drift": measures.drift({"Type": "GEO"}, p),
             "inclination": measures.inclination({}, {"inclination_target_deg_range": (0, 5)}, p),
             "longitude": measures.longitude({"Type": "GEO", "Designated Lon (°)": 83.0}),
             "eccentricity": measures.eccentricity(None, {"ecc_max": 0.002}, "GEO"),
             "height": measures.height({})}
    assert {name: (cell["now"], cell["status"]) for name, cell in cells.items()} == dict.fromkeys(cells, ("not known", "idle"))


def test_the_graveyard_orbit_starts_at_its_height():
    edge = limits.SET_ASIDE_HEIGHT_KM
    assert [measures.height({"Altitude (km)": km})["status"] for km in (edge - 1, edge)] == ["idle", "bad"]
