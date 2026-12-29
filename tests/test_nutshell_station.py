"""The Station-keeping card's numbers (ui/nutshell_station.py): rows in order, dates in order, titles from the data."""
import re
from base64 import b64decode

import pandas as pd

from ui import next_step, outlook
from ui import nutshell_station as st_card

NOW = pd.Timestamp("2026-12-04 06:00")
AS_OF = pd.Timestamp("2026-12-03 06:00")   # a day before NOW: edge_days counts from here


def _f(name, edge_days, pos=0.1, box=0.5, status="ok", confirm=False, last_chance=None):
    out = {"name": name, "status": status, "pos": pos, "box": box, "confirm": confirm, "edge_days": edge_days, "off": confirm or abs(pos) > box,
           "as_of": AS_OF}
    if last_chance is not None:
        out["rows"] = {"last_chance": last_chance}
    return out


def test_rows_order_and_dates():
    forecasts = [_f("late", 91), _f("never", None), _f("soon", 11), _f("kept", 21, confirm=True),
                 _f("out", 0, pos=0.6), _f("new", None, status="settling")]
    drawn = st_card.rows(forecasts, NOW)
    assert [r["name"] for r in drawn] == ["out", "soon", "late", "never", "kept"]   # the settling one is not drawn
    soon, late = drawn[1], drawn[2]
    assert (soon["edge"], late["edge"]) == (10, 90)                                  # counted from NOW, not as_of
    assert soon["date"] == NOW + pd.Timedelta(days=10) and soon["date"] < late["date"]
    assert (soon["spread"], late["spread"]) == (1, 4)                                 # ±5 %, at least 1 day
    assert drawn[0]["outside"] and drawn[0]["edge"] == 0 and drawn[3]["date"] is None


def _last(days):
    """A forecast's latest date to manoeuvre, `days` from NOW."""
    return {"date": NOW + pd.Timedelta(days=days), "delta_lambda_dot_deg_per_day": -0.02}


def test_slot_titles():
    due = [_f("IRNSS-1G", 14), _f("IRNSS-1C", 70)]
    assert st_card.slot_title("NavIC", due, NOW) == "IRNSS-1G reaches its longitude deadband edge about 17 December"
    assert "within 30 days to stay inside its longitude deadband; IRNSS-1C is first, by 12 February" in (
        st_card.slot_title("NavIC", [_f("IRNSS-1C", 71)], NOW))
    assert st_card.slot_title("NavIC", [_f("A", None)], NOW).startswith("Every NavIC satellite")
    out = [_f("QZS-2", 0, pos=5.1, box=5.0), _f("QZS-7", 0, pos=-0.6), _f("QZS-3", 15)]
    assert st_card.slot_title("QZSS", out, NOW) == "QZS-2 and QZS-7 are outside their longitude deadbands"


def test_slot_title_names_deadband_edge_and_last_chance_on_the_same_calendar():
    assert st_card.slot_title("NavIC", [_f("IRNSS-1F", 32, last_chance=_last(29))], NOW) == (
        "IRNSS-1F leaves its longitude deadband about 4 January unless it manoeuvres by 2 January")


def test_the_next_satellite_is_the_one_that_must_manoeuvre_first_not_the_one_at_its_edge_first():
    """25 Dec: the pages chose by different dates, so on the same orbits they could name different satellites."""
    forecasts = [_f("edge first", 21, last_chance=_last(18)), _f("acts first", 25, last_chance=_last(12)),
                 _f("no latest date", 40, status="weak"), _f("kept", 5, confirm=True), _f("out", 0, pos=0.6),
                 _f("never", None), {"name": "new", "status": "settling"}]
    assert [(d.name, d.days) for d in next_step.due_dates(forecasts, NOW)] == [
        ("acts first", 12), ("edge first", 18), ("no latest date", 39)]
    figures = outlook.figures([_f("no latest date", 11, status="weak")], NOW)
    assert "deadband edge reached · no latest date" in figures and "latest date to manoeuvre" not in figures


def test_a_latest_date_already_passed_says_so_wherever_it_is_shown():
    """Its newest orbit record is of 3 Dec and the latest date fell on that day; today is 4 Dec and it is still inside."""
    late = {**_f("X", 3, last_chance={**_last(-1), "delta_v_m_s": 0.1, "delta_a_km": 1.0}), "v0": 0.1, "own_known": True, "own_half": 0.4}
    late["rows"]["ideal"] = {**_last(2), "delta_v_m_s": 0.1, "delta_a_km": 1.0}
    said = [st_card.slot_title("NavIC", [late], NOW), next_step.constellation_line([late], NOW)[0], outlook.figures([late], NOW),
            next_step.tile_line(late, NOW)[0], next_step.satellite_line(late, NOW)[0], next_step.geometry_line(late, NOW),
            next_step.satellite_card(late, NOW)]
    for text in said:
        assert "passed" in text and "3 Dec" in text and "by 3 Dec" not in text, text
    assert said[0] == "X's latest date to manoeuvre passed on 3 December; it leaves its longitude deadband about 6 December"
    assert [e["kind"] for e in next_step.expected_burns({"X": late}, NOW)] == ["expected"]   # no mark drawn at today for it
    assert 'class="ol-last"' not in outlook.outlook([late], NOW)


def test_a_satellite_left_out_while_it_settles_is_named_with_the_reason():
    """25 Dec: IRNSS-1F burned on the 24th and dropped out of Home and Station-keeping without a word."""
    forecasts = [_f("IRNSS-1C", 71), _f("IRNSS-1F", None, status="settling"), _f("IRNSS-1B", None, status="no_data")]
    why = "IRNSS-1F (manoeuvred recently), IRNSS-1B (too little recent orbit data)."
    assert next_step.constellation_line(forecasts, NOW)[0].endswith("Not dated yet: " + why)
    assert "IRNSS-1F" not in [d.name for d in next_step.due_dates(forecasts, NOW)]


def test_one_outside_its_deadband_is_named_while_it_settles_too():
    """25 Dec: a satellite that had just burned was counted outside by the score and by no other page."""
    forecasts = [_f("QZS-3", 71), _f("QZS-7", None, pos=0.7, status="settling"), _f("QZS-1R", None, status="settling", confirm=True)]
    assert st_card.slot_title("QZSS", forecasts, NOW) == "QZS-7 is outside its longitude deadband"
    line = next_step.constellation_line(forecasts, NOW)[0]
    assert line.startswith("QZS-7 is outside the ±0.5° deadband.") and "QZS-1R: slot to confirm" in line
    forecasts[0].update(status="weak", v0=0.1, own_known=True, own_half=0.4)   # what its row in the page's picture reads
    for figures in (outlook.figures(forecasts, NOW), outlook.outlook(forecasts, NOW)):   # Home's, the Station-keeping page's
        assert '1</b><span>outside the longitude deadband now' in figures and '1</b><span>slot to confirm' in figures


def test_planes():
    drift = {"A": {"offset": -1.5, "offset_limit": 5.0, "rate": -0.25},    # moving out: (5 - 1.5) / 0.25 = 14 years
             "E": {"offset": 0.0, "offset_limit": 5.0, "rate": 0.5},       # on the pattern, moving: 10 years
             "F": {"offset": -2.3, "offset_limit": 5.0, "rate": 0.08}}     # moving back towards the pattern
    assert st_card.years_to_limit(drift["A"]) == 14.0
    assert st_card.years_to_limit(drift["E"]) == 10.0
    assert st_card.years_to_limit(drift["F"]) is None
    assert st_card.closest_plane(drift)[0] == "F"
    assert st_card.plane_title("GPS", drift) == "At today's drift, no GPS plane reaches its RAAN limit for about 10 years"
    soon = {**drift, "E": {"offset": 4.8, "offset_limit": 5.0, "rate": 0.4}}
    assert st_card.plane_title("GPS", soon) == "At today's drift, GPS plane E reaches its RAAN limit in about 6 months"
    assert st_card.plane_title("GPS", {"F": drift["F"]}).startswith("At today's drift, no GPS plane reaches its RAAN limit within ")
    drift["F"]["offset"] = -5.2
    assert st_card.years_to_limit(drift["F"]) == 0.0
    assert st_card.plane_title("GPS", drift) == "GPS plane F is past its ±5° RAAN limit"


def test_the_title_turns_due_when_the_card_does_on_the_last_date_not_only_the_edge():
    # DeepSeek's case: edge in 32 days, latest date to manoeuvre in 29. The card already says "Manoeuvre by ..., or it
    # leaves its deadband in 32 d"; the title must give the same "by" date, not "none within 30 days".
    title = st_card.slot_title("NavIC", [_f("X", 33, last_chance=_last(29))], NOW)
    assert title == "X leaves its longitude deadband about 5 January unless it manoeuvres by 2 January"


def test_a_plane_moving_back_towards_its_pattern_is_not_steady():
    """24 Dec: GLONASS plane 1, 0.19° off and returning at 0.24° a year, read "steady"."""
    drift = {"1": {"offset": -0.192, "offset_limit": 2.0, "rate": 0.242},
             "2": {"offset": 0.949, "offset_limit": 2.0, "rate": 0.002}}
    drawn = b64decode(re.search(r'base64,([^"]+)', st_card.plane_picture(drift, NOW)).group(1)).decode()
    for html in (drawn, outlook.planes("GLONASS", drift)):
        assert "moving back" in html and "steady" in html
        assert html.index("moving back") < html.index("steady")   # plane 1, then plane 2


def test_the_planes_as_of_date_is_the_element_sets_not_the_history_files():
    from ui import next_step_data
    result = {"rows": [], "data_time": "2026-12-20T00:02:42+00:00", "history": pd.DataFrame(
        {"EPOCH": [pd.Timestamp("2026-12-23 10:15")], "satellite": ["COSMOS 2456"]}),
        "burns": [], "health": pd.DataFrame({"Satellite": ["COSMOS 2456"]})}
    assert next_step_data.look_ahead("GLONASS", result)["as_of"] == "2026-12-23"
