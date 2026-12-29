"""The pages for GPS, GLONASS and Galileo, driven without a browser, and what they ask CelesTrak for. No network."""
import pytest

from data import celestrak
from test_dashboard_shell import FROZEN, htmls, run, segmented_controls_rerun, tiles  # noqa: F401 (a fixture)
from test_meo_data import COSMOS_2620, GSAT0101, GSAT0102


@pytest.fixture(autouse=True)
def celestrak_answers_with_two_galileo_satellites(monkeypatch):
    found = {row["NORAD_CAT_ID"]: celestrak.as_history_row(row) for row in (GSAT0101, GSAT0102)}
    held = {norad: [row] for norad, row in found.items()}
    monkeypatch.setattr(celestrak, "state", {"rows": held, "listed": set(found), "tried": FROZEN, "fetched": FROZEN,
                                             "ok": True, "failing_since": None, "copy_at": FROZEN})
    monkeypatch.setattr(celestrak, "fetch_copy", lambda norads: (found, set(found), FROZEN))


def scope(name, page="Overview"):
    def setup(at):
        at.session_state["scope"], at.session_state["page"] = name, page
    return setup


def test_galileo_shows_its_planes_and_says_what_is_missing(reviewed_registry):
    at = run(scope("Galileo"))
    bodies = htmls(at)

    assert any('<div class="part-title">Plane B · 2</div>' in body for body in bodies)
    assert any("2 of 2</span>" in body and "healthy and in step" in body for body in bodies)
    assert any("Orbit history: only the newest element set" in body for body in bodies)
    assert any("No orbit data: GSAT0210" in body for body in bodies)


def test_the_limits_table_is_closed_with_its_result_on_the_closed_line_and_the_settings_name_it_as_it_is(reviewed_registry):
    """25 Dec: GPS's 32 rows took 2,121 of the page's 8,017 pixels; the settings sent the reader to a section that no page has."""
    from ui import threshold_settings
    at = run(scope("Galileo"))
    box = next(box for box in at.checkbox if "Every satellite against its limits" in str(box.label))
    assert not box.value and "2 satellites · " in str(box.label)
    assert '"Every satellite against its limits" on its Overview' in threshold_settings.BY_PLANE
    assert any(">broadcasts healthy" in body for body in htmls(at) if 'class="ovh"' in body)   # the flag, not our count


def test_a_recent_addition_is_listed_in_the_inbox_in_the_accent_colour_before_warnings(monkeypatch):
    from evidence import registry_tables

    monkeypatch.setattr(registry_tables, "recently_added", lambda constellation, today: [("GSAT0999", "2026-10-26")])
    bodies = htmls(run(scope("Galileo")))
    new_at = next(i for i, body in enumerate(bodies) if "New on the dashboard: GSAT0999" in body)
    missing_at = next(i for i, body in enumerate(bodies) if "No orbit data: GSAT0210" in body)

    assert "ic accent" in bodies[new_at]
    assert "New on the dashboard: GSAT0999 (added 26<sup>th</sup> Oct 2026 after an approved registry proposal)." in bodies[new_at]
    assert new_at < missing_at


def test_a_system_with_no_orbit_data_yet_says_so_and_the_page_still_runs():
    bodies = htmls(run(scope("GPS")))

    assert any("No orbit data for GPS yet" in body for body in bodies)


def gps_row(norad, name, mean_anomaly):
    """A made-up GPS element set: circular, plane D's node, at argument of latitude `mean_anomaly`."""
    return {**GSAT0101, "OBJECT_NAME": name, "NORAD_CAT_ID": norad, "MEAN_MOTION": 2.00563, "ECCENTRICITY": 0.0001,
            "INCLINATION": 55.0, "RA_OF_ASC_NODE": 100.0, "ARG_OF_PERICENTER": 0.0, "MEAN_ANOMALY": mean_anomaly}


def test_gps_opens_on_its_planes_without_tiles_and_the_switch_shows_the_tiles(monkeypatch, reviewed_registry):
    rows = {row["NORAD_CAT_ID"]: celestrak.as_history_row(row)
            for row in (gps_row(62339, "NAVSTAR 83", 258.0), gps_row(39741, "NAVSTAR 70", 167.4))}   # D2A, D4
    monkeypatch.setattr(celestrak, "state", {"rows": {norad: [row] for norad, row in rows.items()},
                                             "listed": set(rows), "tried": FROZEN, "fetched": FROZEN,
                                             "ok": True, "failing_since": None, "copy_at": FROZEN})
    monkeypatch.setattr(celestrak, "fetch_copy", lambda norads: (rows, set(rows), FROZEN))

    at = run(scope("GPS"))
    bodies = htmls(at)
    assert at.session_state["meo_view"] == "Planes"
    assert tiles(at) == []
    card = next(body for body in bodies if '<div class="part-title">Plane D · 2</div>' in body)
    assert all(words in card for words in ("2 of 2", "none", "0.0° · within 5°", "steady", "· within 8°"))
    assert any("Every satellite against its limits" in str(e.label) for e in at.checkbox)

    at.button_group(key="meo_view").set_value("Satellites").run()
    assert len(tiles(at)) == 2
    assert all("orbit " in tile and "days old" in tile for tile in tiles(at))
    assert any("Plane D</span><span class=\"muted\">2 satellites · 2 of 2 in step" in body for body in htmls(at))
    assert not any("part-title\">Plane D" in body for body in htmls(at))


def test_a_satellite_with_no_plane_in_the_registry_is_shown_with_no_score(monkeypatch, reviewed_registry):
    from ui import orbit_section
    drawn = []
    monkeypatch.setattr(orbit_section, "render_belt", lambda rows, *args, **kwargs: drawn.extend(rows))
    row = celestrak.as_history_row(COSMOS_2620)
    monkeypatch.setattr(celestrak, "state", {"rows": {100744: [row]}, "listed": {100744}, "tried": FROZEN,
                                             "fetched": FROZEN, "ok": True, "failing_since": None, "copy_at": FROZEN})
    monkeypatch.setattr(celestrak, "fetch_copy", lambda norads: ({100744: row}, {100744}, FROZEN))

    at = run(scope("GLONASS"))
    assert not at.exception and not any("COSMOS" in row["name"] for row in drawn)   # the 3D view is drawn only when asked for
    assert any('<div class="part-title">No plane in the IGS satellite file · 1</div>' in body for body in htmls(at))
    assert any("0 of 1</span>" in body for body in htmls(at))
    at.button_group(key="meo_view").set_value("3D").run()
    assert drawn[-1]["unjudged"][1] == "no slot to check against: no plane in the IGS satellite file"   # the 3D view's words

    at.button_group(key="meo_view").set_value("Satellites").run()
    tile = next(tile for tile in tiles(at) if "COSMOS 2620" in tile)
    assert "no score" in tile.lower() and "no plane in the IGS satellite file" in tile and "set aside" not in tile.lower()


def test_a_plane_card_says_which_way_its_node_drifts():
    from ui import meo_overview

    members = [{"plane": "A", "plane_agrees": True, "signal_id": "G01", "name": "S", "u": 10.0, "slot": "A1",
                "score": 100, "parts": {"plane": 100, "spacing": 100},
                "slot_at": 10.0, "checks": [("plane", 0.0, 1.2, 1.2, 100), ("spacing", 60.0, 61.0, 1.0, 100)]}]
    drift = {"offset": 1.2, "offset_limit": 2.0, "rate": 0.3, "gap": 1.0, "gap_limit": 8.0}

    assert "0.30° a year, away" in meo_overview._plane_card("A", members, drift)
    assert "0.30° a year, back" in meo_overview._plane_card("A", members, {**drift, "rate": -0.3})
    assert "6.0° · over 2°" in meo_overview._plane_card("A", members, {**drift, "offset": -6.0})


def test_a_plane_card_colours_its_average_age_by_the_design_life_used():
    from ui import meo_overview

    def said(*ages):
        return meo_overview._average_age([{"name": name} for name in "STU"], dict(zip("STU", ages)))

    assert said((10.0, 7.5), (20.0, 12.0), (12.0, 15.0)) == ("14.0 years · design life 11.5", "bad")
    assert said((8.0, 10), (8.0, 10), (8.0, 10)) == ("8.0 years · design life 10.0", "warn")
    assert said((7.9, 10), (7.9, 10), (7.9, 10)) == ("7.9 years · design life 10.0", "ok")
    assert said((2.0, 10), (2.0, 10), (20.0, None)) == ("8.0 years · design life 10.0", "ok")   # like for like
    assert said((10.0, None), (20.0, None)) == ("15.0 years, 2 of 3 satellites", "idle")
    assert said() == ("no data", "idle")


def test_a_plane_card_averages_the_health_of_its_usable_satellites_and_names_the_ones_left_out():
    """26 Dec: Galileo's planes A, B and C each hold one not usable, its orbit kept (health 100) and its score 0."""
    from ui import meo_overview

    def said(*reads):
        return meo_overview._average_health([{"name": name} for name in "STUV"[:len(reads)]], dict(zip("STUV", (
            {"health": health, "status": status} for health, status in reads))))

    assert said((100.0, ""), (99.0, "")) == ("99.5", "ok")
    assert said((90.0, ""), (100.0, "not usable")) == ("90.0 · 1 not usable", "ok")
    assert said((90.0, ""), (100.0, "no data"), (None, "")) == ("90.0 · 2 no data", "ok")
    assert said((None, "not usable"), (90.0, ""), (100.0, "no data"), (80.0, "silent")) == \
        ("90.0 · 1 not usable · 1 silent · 1 no data", "ok")
    assert said((79.96, "")) == ("80.0", "ok")   # coloured as printed
    assert said((79.9, "")) == ("79.9", "warn")
    assert said((60.0, "")) == ("60.0", "warn")
    assert said((59.9, "")) == ("59.9", "bad")
    assert said((100.0, "not usable")) == ("1 not usable", "idle")
    assert said((None, ""), (100.0, "no data")) == ("no data", "idle")
    assert meo_overview._average_health([{"name": "S"}], None) == ("no data", "idle")


def test_ages_come_from_what_each_satellites_risk_was_worked_out_with(monkeypatch):
    from datetime import date

    from ui import almanac_risk

    used = {"G001": {"launch": {"date": "2016-12-26"}, "design_life": {"years": 12.0}}, "G002": None}
    monkeypatch.setattr(almanac_risk.almanac_status, "svns", lambda name, snapshot: {"S": "G001", "T": "G002"})
    monkeypatch.setattr(almanac_risk.risk, "card", lambda snapshot, svn: {"inputs": used[svn]})
    assert almanac_risk.ages("GPS", {"satellites": []}, date(2026, 12, 26)) == {"S": (pytest.approx(10.0, abs=0.01), 12.0)}
    assert almanac_risk.ages("GPS", None, date(2026, 12, 26)) == {}


def test_station_keeping_says_how_much_history_there_is():
    at = run(scope("Galileo", "Station-keeping"))
    bodies = htmls(at)

    assert any("Galileo. Orbit history: only the newest element set" in body
               and "Manoeuvres show here once weeks of it have built up." in body for body in bodies)
    # a medium orbit holds no slot: one line says so, and the slot-keeping sections are not drawn empty
    assert any("holds no longitude slot (medium orbit)" in body for body in bodies)
    assert not any('<div class="rh">' in body or 'class="fu"' in body for body in bodies)
    assert not at.get("plotly_chart")
    assert any("Medium-orbit constellations" in body and "how-p" in body for body in bodies)
    # the chapters that apply: the manoeuvres found, then its planes and why no manoeuvre is dated
    chapters = [body.split('class="ch-name">')[1].split("<")[0] for body in bodies if '<span class="ch-n">' in body]
    assert chapters == ["Manoeuvre detection and history", "Manoeuvre patterns and safety limits"]
    assert any("<h2>Galileo: too little orbit history to find a manoeuvre yet</h2>" in body for body in bodies)
    assert not any("to project yet" in body for body in bodies)   # nothing is ever projected for one: one line says why
    assert any("holds no longitude deadband" in body for body in bodies)
    assert any("one along-track manoeuvre" in body and "one out-of-plane manoeuvre" in body for body in bodies)   # how one is found


def test_station_keeping_says_no_manoeuvre_found_for_a_medium_orbit_constellation_with_records_but_no_burns(monkeypatch):
    import pandas as pd
    from ui import data

    load = data.load

    def with_weeks_of_records(name, *args, **kwargs):
        """The same result with each satellite's element set also held from 40 days before: records, and no burn."""
        result = load(name, *args, **kwargs)
        earlier = result["history"].assign(EPOCH=pd.to_datetime(result["history"]["EPOCH"]) - pd.Timedelta(days=40))
        return {**result, "history": pd.concat([earlier, result["history"]], ignore_index=True)}

    monkeypatch.setattr(data, "load", with_weeks_of_records)
    bodies = htmls(run(scope("Galileo", "Station-keeping")))

    assert any("<h2>No manoeuvre found for Galileo in any of its orbit records</h2>" in body for body in bodies)
    assert not any("Manoeuvres show here once weeks of it have built up." in body for body in bodies)
    assert not any('class="bl"' in body or '<div class="rh">' in body for body in bodies)   # nothing drawn empty


def test_the_dashboard_asks_for_the_meo_satellites_it_tracks_and_not_the_retired_ones(monkeypatch):
    from ui import data

    asked = []
    monkeypatch.setattr(
        celestrak, "refresh",
        lambda norads, now, clicked, direct=False: (asked.extend(norads),
                                      {"rows": {}, "listed": set(), "tried": now, "fetched": None, "ok": True,
                                       "failing_since": None})[1],
    )
    monkeypatch.setattr(data.spacetrack, "refresh", lambda norads, now, login: None)
    data.refresh()
    assert {37846, 39533, 100460} <= set(asked)   # GSAT0101, NAVSTAR 69 and COSMOS 2619
    assert 10893 not in asked                     # a GPS-I satellite, retired


def test_a_listed_slot_without_a_spacing_check_says_why_not_that_the_slot_is_unlisted():
    from ui import meo_overview, palette

    def row(height_score, slot_at):
        return {"plane_agrees": True, "plane": "B", "slot": "B2", "slot_at": slot_at,
                "checks": [("plane", 0.0, 0.1, 0.1, 100), ("height", 26560.0, 26900.0, 340.0, height_score)]}

    assert meo_overview.state_of(row(40, 12.0)) == (palette.SLOT_UNKNOWN, "away from its working height", None)
    assert meo_overview.state_of(row(100, 12.0)) == (palette.SLOT_UNKNOWN, "no neighbour to space against", None)
    assert meo_overview.state_of(row(100, None)) == (palette.SLOT_UNKNOWN, "slot B2 not listed", None)
    # "no slot to check against" only where that is what is missing: these two have a slot of their own
    assert meo_overview.unjudged(row(40, 12.0)) == ("away from its working height",) * 2
    assert meo_overview.unjudged(row(100, 12.0)) == ("no neighbour to space against",) * 2
    assert meo_overview.unjudged(row(100, None)) == ("no slot to check against", "no slot to check against: slot B2 not listed")


@pytest.mark.parametrize("section", ["Position quality", "Sky and ground", "Orbit trends"])
def test_geometry_covers_a_meo_system_at_its_own_places(section):
    """Their static MEO app (ElectricPlant19/Static_MEO_GNSS_Monitor) works out DOP for the MEO systems; the Geometry
    page now does too, at its operating country's places (Galileo: the EU's), instead of saying it covers the regional
    systems only."""
    def setup(at):
        at.session_state["scope"], at.session_state["page"] = "Galileo", "Geometry"
        at.session_state["geo_section"] = section

    at = run(setup)
    bodies = htmls(at)

    assert not at.exception, [e.value for e in at.exception]
    assert not any("Geometry covers" in body for body in bodies)
    if section == "Position quality":
        assert any("Capital (Brussels)" in body for body in bodies) and any("Nuorgam" in body for body in bodies)
    if section == "Orbit trends":   # drift and centre mean nothing for a satellite that circles the globe
        specs = [chart.proto.spec for chart in at.get("plotly_chart")]
        assert specs and all("Inclination" in spec and "Altitude" in spec for spec in specs)
        assert not any("Drift" in spec or "Centre" in spec for spec in specs)


def test_the_meo_page_leaves_out_the_along_track_and_tilt_diagnostics_and_never_scores_them():
    from analysis.meo_geometry import WEIGHTS

    at = run(scope("Galileo"))
    labels = [str(e.label) for e in at.checkbox]
    assert not any("plane offset" in label for label in labels)   # the owner asked for it out (4 Dec): it said little
    assert not any("km/day</td>" in body for body in htmls(at))
    assert "along_track" not in WEIGHTS and "tilt" not in " ".join(WEIGHTS)


def test_outside_a_limit_counts_the_satellites_the_table_marks_outside_and_names_the_measures():
    """17 Dec: the plane card and the table's summary count what the table marks outside (part score under 100,
    not under 80) and say which measures, in the table's own terms."""
    from ui import meo_overview

    rows = [{"checks": [("plane", 0.0, 6.0, 6.0, 90.0), ("spacing", 30.0, 30.5, 0.5, 100.0)]},   # 1.2x: still under 100
            {"checks": [("plane", 0.0, 1.0, 1.0, 100.0), ("eccentricity", 0.02, 0.021, 0.001, 97.5)]},
            {"checks": [("plane", 0.0, 1.0, 1.0, 100.0)]}]
    assert meo_overview._outside(rows) == (2, ["RAAN offset", "eccentricity"])
    assert meo_overview._outside(rows[2:]) == (0, [])



def test_a_slot_overviews_table_counts_the_satellites_outside_a_limit_and_names_their_columns():
    from ui import measures

    cell = lambda status: measures.cell("", measures._outside("", status in ("ok", "idle")), status)   # noqa: E731
    within = [cell("ok")] * 6
    rows = [("A", [cell("warn"), *within[1:]]), ("B", [*within[:2], cell("bad"), *within[3:]]),
            ("C", within), ("D", [*within[:2], cell("idle"), *within[3:]])]   # "to confirm" is idle
    assert measures.outside(rows) == (2, ["longitude drift rate", "mean longitude"])
    assert measures.outside(rows[2:]) == (0, [])


def _in_step(name, signal_id):
    """One satellite of plane A, in step with its neighbours."""
    return {"plane": "A", "plane_agrees": True, "signal_id": signal_id, "name": name, "u": 10.0, "slot": "A1",
            "score": 100, "parts": {"plane": 100, "spacing": 100}, "slot_at": 10.0, "checks": [("plane", 0.0, 0.2, 0.2, 100), ("spacing", 60.0, 61.0, 1.0, 100)]}


def test_a_satellite_its_operator_marks_not_usable_is_not_counted_in_step():
    # 21 Dec: Galileo's plane counted E01 (GSAT0210, not usable per the GSC page) as in step
    from ui import meo_overview

    members = [_in_step("GSAT0210", "E01"), _in_step("GSAT0211", "E02")]
    drift = {"offset": 0.2, "offset_limit": 2.0, "rate": 0.0, "gap": 1.0, "gap_limit": 8.0}
    operating = {"GSAT0210": {"value": "not usable"}, "GSAT0211": {"value": "in service"}}

    card = meo_overview._plane_card("A", members, drift, operating=operating)
    assert "1 of 2" in card and "2 of 2" not in card
    assert "in service" in card   # the tooltip says who is counted and out of how many
    # testing, spare and retired are outside the count, as in the health header (ui/almanac_status.py COUNTED)
    assert "1 of 1" in meo_overview._plane_card("A", members, drift, operating={**operating, "GSAT0210": {"value": "testing"}})
    # one with no data is in the count, and not in step
    assert "1 of 2" in meo_overview._plane_card("A", members, drift, operating={**operating, "GSAT0210": {"value": "unknown"}})
    # COSMOS 2433's case, 25 Dec: our record holds it in service and its message stopped. The health section on the
    # same page drops it as silent, so its plane does not count it in step either
    silent = {row["name"]: {"score": 100.0, "health": 100.0, "status": ""} for row in members}
    silent["GSAT0210"] = {"score": 100.0, "health": 100.0, "status": "silent"}
    held = {row["name"]: {"value": "in service"} for row in members}
    assert "1 of 2" in meo_overview._plane_card("A", members, drift, silent, held)
    assert 'class="chip ok">100.0 · 1 silent' in meo_overview._plane_card("A", members, drift, silent, held)


def test_a_plane_short_only_because_its_operator_marks_one_not_usable_is_amber_and_its_tooltip_says_the_unread_case():
    # review 21 Dec: "8 of 9" was drawn grey, the colour of "not judged"; the tooltip said nothing of an unread status
    from ui import meo_overview

    members = [_in_step("GSAT0210", "E01"), _in_step("GSAT0211", "E02")]
    drift = {"offset": 0.2, "offset_limit": 2.0, "rate": 0.0, "gap": 1.0, "gap_limit": 8.0}
    card = meo_overview._plane_card("A", members, drift, operating={"GSAT0210": {"value": "not usable"},
                                                          "GSAT0211": {"value": "in service"}})
    assert 'class="chip warn">1 of 2' in card
    assert "could not be read, every satellite in step is counted" in card
