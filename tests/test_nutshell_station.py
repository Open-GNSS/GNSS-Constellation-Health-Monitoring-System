"""The Station-keeping card's numbers (ui/nutshell_station.py): rows in order, dates in order, titles from the data."""
import re
from base64 import b64decode

import pandas as pd

from ui import nutshell_station as st_card

NOW = pd.Timestamp("2026-12-04 06:00")
AS_OF = pd.Timestamp("2026-12-03 06:00")   # a day before NOW: edge_days counts from here


def _f(name, edge_days, pos=0.1, box=0.5, status="ok", confirm=False, last_chance=None):
    out = {"name": name, "status": status, "pos": pos, "box": box, "confirm": confirm, "edge_days": edge_days,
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
    assert st_card.soonest(drawn)["name"] == "soon"


def test_slot_titles():
    due = st_card.rows([_f("IRNSS-1G", 14), _f("IRNSS-1C", 70)], NOW)
    assert st_card.slot_title("NavIC", due) == "IRNSS-1G reaches its longitude deadband edge about 17 December"
    later = st_card.rows([_f("IRNSS-1C", 71)], NOW)
    assert "within 30 days; IRNSS-1C is first, in about 70 days" in st_card.slot_title("NavIC", later)
    assert st_card.slot_title("NavIC", st_card.rows([_f("A", None)], NOW)).startswith("Every NavIC satellite")
    out = st_card.rows([_f("QZS-2", 0, pos=5.1, box=5.0), _f("QZS-7", 0, pos=-0.6), _f("QZS-3", 15)], NOW)
    assert st_card.slot_title("QZSS", out) == "QZS-2 and QZS-7 are outside their longitude deadbands"


def test_slot_title_names_deadband_edge_and_last_chance_on_the_same_calendar():
    jan2, jan4 = pd.Timestamp("2027-01-02"), pd.Timestamp("2027-01-04")
    with_last = [{"name": "IRNSS-1F", "edge": 17, "date": jan4, "last": jan2, "outside": False, "confirm": False}]
    assert st_card.slot_title("NavIC", with_last) == (
        "IRNSS-1F leaves its longitude deadband about 4 January unless it manoeuvres by 2 January")
    without_last = [{"name": "IRNSS-1F", "edge": 17, "date": jan4, "last": None, "outside": False, "confirm": False}]
    assert st_card.slot_title("NavIC", without_last) == "IRNSS-1F reaches its longitude deadband edge about 4 January"


def test_rows_carry_last_chance_when_a_manoeuvre_is_due():
    last = {"date": NOW + pd.Timedelta(days=8), "delta_lambda_dot_deg_per_day": -0.02}
    drawn = st_card.rows([_f("A", 14, last_chance=last)], NOW)
    assert drawn[0]["last"] == pd.Timestamp(last["date"]).tz_localize(None)
    assert st_card.rows([_f("A", 14, last_chance={"date": last["date"], "delta_lambda_dot_deg_per_day": None})],
                        NOW)[0]["last"] is None


def test_planes():
    drift = {"A": {"offset": -1.5, "offset_limit": 5.0, "rate": -0.25},    # moving out: (5 - 1.5) / 0.25 = 14 years
             "E": {"offset": 0.0, "offset_limit": 5.0, "rate": 0.5},       # on the pattern, moving: 10 years
             "F": {"offset": -2.3, "offset_limit": 5.0, "rate": 0.08}}     # moving back towards the pattern
    assert st_card.years_to_limit(drift["A"]) == 14.0
    assert st_card.years_to_limit(drift["E"]) == 10.0
    assert st_card.years_to_limit(drift["F"]) is None
    assert st_card.closest_plane(drift)[0] == "F"
    assert st_card.plane_title("GPS", drift) == "GPS plane F sits closest to its RAAN limit: 2.3° of ±5°"
    drift["F"]["offset"] = -5.2
    assert st_card.years_to_limit(drift["F"]) == 0.0
    assert st_card.plane_title("GPS", drift) == "GPS plane F is past its ±5° RAAN limit"


def test_the_title_turns_due_when_the_card_does_on_the_last_date_not_only_the_edge():
    # DeepSeek's case: edge in 31 days, latest date to manoeuvre in 29. The card already says "Leaves its deadband in
    # 31 d unless it manoeuvres by ..."; the title must give the same "by" date, not "none within 30 days".
    last = {"date": NOW + pd.Timedelta(days=29), "delta_lambda_dot_deg_per_day": -0.02}
    drawn = st_card.rows([_f("X", 33, last_chance=last)], NOW)   # 32 days from NOW
    assert drawn[0]["edge"] > 30
    title = st_card.slot_title("NavIC", drawn)
    day = drawn[0]["last"]
    assert title.startswith("X leaves its longitude deadband about") and title.endswith(f"unless it manoeuvres by {day.day} {day:%B}")


def test_a_plane_moving_back_towards_its_pattern_is_not_steady():
    """24 Dec: GLONASS plane 1, 0.19° off and returning at 0.24° a year, read "steady"."""
    from ui import outlook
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
