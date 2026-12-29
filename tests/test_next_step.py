"""ui/next_step.py: the look ahead from a satellite's own element sets, and the words it is said in."""
import re

import numpy as np
import pandas as pd
import pytest

from analysis import burn_classes, burn_context
from analysis.forecast_settings import DRIFT_PER_KM
from analysis.slot_forecast import longitude_acceleration, own_box_half_width
from ui import next_step as N
from ui.figures import forecast_marks

NOW = pd.Timestamp("2026-11-18 12:00")
CLASS_COLUMNS = ["satellite", "kind", "window_end", "when", "burn_class", "delta_a_km", "delta_i_deg"]


def history(name, station=0.0, x0=0.0, v0=0.0, days=6, per_day=4, inc=0.05, kink=None):
    """Element sets whose mean longitude follows its station + x0 + v0 t + a t^2 / 2 (t in days before the newest).
    With `kink` it sits on its station until then (days before the newest) and drifts from it to x0 after."""
    slot = burn_context.designated_longitude(name)
    acc = longitude_acceleration(slot + station, inc)
    epoch = NOW - pd.to_timedelta(np.arange(days * per_day, -1, -1) / per_day, unit="D")
    t = -(NOW - epoch).total_seconds().to_numpy() / 86400
    lon = slot + station + x0 + v0 * t + 0.5 * acc * t ** 2
    if kink:
        lon = slot + station + np.where(t < -kink, 0.0, x0 * (t + kink) / kink)
    return pd.DataFrame({"satellite": name, "EPOCH": epoch, "RA_OF_ASC_NODE": 0.0, "ARG_OF_PERICENTER": 0.0,
                         "MEAN_ANOMALY": (lon + burn_context.gmst_deg(epoch)) % 360, "INCLINATION": inc,
                         "LonDrift_deg_per_day": 0.0}), acc


def burns(name, sizes_km, kind="east-west"):
    """Routine east-west burns, one every 25 days up to a week ago."""
    when = [NOW - pd.Timedelta(days=7 + 25 * i) for i in range(len(sizes_km))]
    return pd.DataFrame({"satellite": name, "kind": kind, "window_end": when, "when": when,
                         "burn_class": burn_classes.ROUTINE_EW, "delta_a_km": sizes_km, "delta_i_deg": 0.0})


NO_BURNS = pd.DataFrame(columns=CLASS_COLUMNS)
NAME = "IRNSS-1C"   # a GEO slot at 83 E, where the pull is gentle


def test_the_fit_finds_where_it_is_and_how_fast_it_drifts_with_the_pull_taken_out():
    frame, acc = history(NAME, station=0.1, x0=0.12, v0=-0.03)
    f = N.satellite_forecast(NAME, frame, NO_BURNS, NOW, constellation="NavIC")
    assert f["status"] == "ok"
    assert f["v0"] == pytest.approx(-0.03, abs=2e-3)
    assert f["pos"] == pytest.approx(0.1 + 0.12, abs=0.05)
    assert f["as_of"] == NOW


def test_nothing_due():
    frame, _ = history(NAME, x0=0.0, v0=0.0)
    f = N.satellite_forecast(NAME, frame, NO_BURNS, NOW, constellation="NavIC")
    text, tone, as_of = N.satellite_line(f, NOW)
    assert text.startswith(f"Nothing due for {NAME} in 30 days")
    assert tone == "ok" and as_of == "18 Nov"
    assert "assumed" in text                      # no burns to read its own box from
    assert N.constellation_line([f], NOW)[0].startswith(
        f"No satellite needs an east-west manoeuvre within 30 days to stay inside the ±0.5° deadband; {NAME} is first, by ")


def test_tile_line_on_an_expected_date_is_short_enough_to_show_the_date():
    f = {"status": "ok", "confirm": True, "pos": 0.0, "box": 0.5,
         "rows": {"ideal": {"date": NOW + pd.Timedelta(days=3), "delta_lambda_dot_deg_per_day": -0.01},
                  "last_chance": {"date": NOW + pd.Timedelta(days=20), "delta_lambda_dot_deg_per_day": -0.01}}}
    text, tone = N.tile_line(f, NOW)
    assert text == "E-W manoeuvre expected 20–22 Nov"
    assert tone == "accent"


def test_due_soon_says_when_it_reaches_the_edge_and_the_last_chance():
    frame, _ = history(NAME, x0=0.0, v0=-0.04)    # about 12 days to the edge
    f = N.satellite_forecast(NAME, frame, NO_BURNS, NOW, constellation="NavIC")
    text, tone, _ = N.satellite_line(f, NOW)
    assert f"{NAME} reaches the ±0.5° deadband edge in 1" in text and "the last day a manoeuvre can still keep it inside" in text
    assert tone in ("warn", "accent")
    assert "1 of 1 satellites needs an east-west manoeuvre within 30 days to stay inside the ±0.5° deadband" in N.constellation_line([f], NOW)[0]
    short = N.tile_line(f, NOW)
    assert re.fullmatch(r"Manoeuvre by \d+ \w{3}, or it leaves its deadband in \d+ d", short[0])   # a tile cuts its end off


def test_the_constellations_line_gives_the_date_each_satellite_was_picked_by():
    """25 Dec, Home: "2 of 9 satellites need an east-west manoeuvre within 30 days ... BeiDou-3 G4 in 31 days": picked by
    the latest date to manoeuvre, printed with the days to the deadband edge."""
    def ahead(name, edge, last, status="ok"):
        row = {"date": NOW + pd.Timedelta(days=last), "delta_lambda_dot_deg_per_day": -0.01, "delta_v_m_s": 0.1}
        return {"name": name, "status": status, "off": False, "confirm": False, "pos": 0.0, "box": 0.5, "as_of": NOW, "edge_days": edge,
                "rows": {"ideal": row, "last_chance": row} if status == "ok" else None}

    text, tone, _ = N.constellation_line([ahead("G4", 31, 29), ahead("G3", 30, 28), ahead("I1", 90, 88)], NOW)
    assert text == ("2 of 3 satellites need an east-west manoeuvre within 30 days to stay inside the ±0.5° deadband: "
                    "G3 by 16 Dec, G4 by 17 Dec.")
    assert tone == "accent"
    # one whose drift cycle cannot be modelled has no latest date: it is picked by its edge, so its edge date is given
    assert N.constellation_line([ahead("C1", 10, 0, "weak")], NOW)[0].endswith("deadband: C1 by 28 Nov.")


def test_a_tiles_next_step_opens_short_lines_with_every_number_of_the_sentence_not_a_paragraph():
    import re
    frame, _ = history(NAME, x0=0.0, v0=-0.04)    # about 12 days to the edge
    f = N.satellite_forecast(NAME, frame, NO_BURNS, NOW, constellation="NavIC")
    text, card = N.satellite_line(f, NOW)[0], N.satellite_card(f, NOW)

    assert card.startswith(f'<span class="tt-lead">{NAME} · next east-west manoeuvre</span>')          # the satellite, in bold, first
    assert re.findall(r"<b>([^<]+)</b>", card) == ["Longitude now", "Edge reached", "Expected", "Latest date", "Based on"]
    row = '<span class="tt-item">'
    assert card.index('class="tt-num') < card.index("inside its") < card.index(row)   # its longitude now, large, over the rows
    longest = max(len(line) for line in re.findall(r'class="tt-v">([^<]+)</span>', card))
    assert card.count('class="tt-foot"') == 1 and "/library?term=east-west-manoeuvre" in card   # one link, where the page has no help on it
    card = re.sub(r"</?span[^>]*>", "", card)                                # the words, as read
    days = re.search(r"deadband edge in (\d+) days", text).group(1)          # every number the sentence gives
    speed = re.search(r"\(about ([\d.]+) m/s\)", text).group(1)
    when, by = re.search(r"Ideal manoeuvre ([^(]+) \(", text).group(1), text.split("inside is ")[1].split(".")[0]
    assert f"in {days} d, if it does not manoeuvre" in card and f"{when} · Δa" in card and f"Δv {speed} m/s" in card
    assert f"<b>Latest date</b> {by} · Δa" in card and "inside its ±0.5° deadband" in card
    assert "° a day, element sets to 18 Nov" in card
    assert "0.8 of ours assumed. It changes if the operator manoeuvres." in card   # an assumption never hides the caveat
    assert longest < 80 and "<div" not in card and "<p" not in card
    # the outlook's row opens the same card, its link to the page's own help, and no caller escapes it a second time
    from ui import outlook
    from ui.station_story import help_foot
    assert N.satellite_card(f, NOW, help_foot("dated")) in outlook.outlook([f], NOW) and "&lt;span" not in outlook.outlook([f], NOW)


def test_the_card_of_a_satellite_outside_its_deadband_gives_the_correction_and_one_to_confirm_says_so():
    import re
    words = lambda card: re.sub(r"</?span[^>]*>", "", card)
    frame, _ = history(NAME, x0=-0.8, days=60, kink=7.5)
    outside = words(N.satellite_card(N.satellite_forecast(NAME, frame, NO_BURNS, NOW, constellation="NavIC", off=True), NOW))
    assert "west of its slot: outside its ±0.5° deadband" in outside and "<b>Correction</b> Δa" in outside
    assert "turns it back" in outside and "Latest date" not in outside and "Edge reached" not in outside
    frame, _ = history(NAME, station=-1.98, x0=0.0, days=100, kink=0.01)
    confirm = words(N.satellite_card(N.satellite_forecast(NAME, frame, NO_BURNS, NOW, constellation="NavIC", off=True), NOW))
    assert "at its station: inside" in confirm and "<b>Latest date</b> slot to confirm" in confirm
    assert "the table may be out of date (to confirm)." in confirm


def test_already_outside_our_box_is_said_without_blame():
    frame, _ = history(NAME, x0=-0.8, days=60, kink=7.5)   # parked on its slot, then drifting west
    f = N.satellite_forecast(NAME, frame, NO_BURNS, NOW, constellation="NavIC", off=True)
    assert abs(f["station"]) < 0.05 and f["pos"] == pytest.approx(-0.8, abs=0.1)
    text, tone, _ = N.satellite_line(f, NOW)
    assert f"{NAME} is 0.8° west of its slot, outside the ±0.5° deadband; a correction of about" in text and tone == "warn"
    assert N.tile_line(f, NOW) == ("Outside its deadband", "warn")


def test_parked_steadily_off_the_slot_in_our_table_is_a_slot_to_confirm_not_a_fault():
    frame, _ = history(NAME, station=-1.98, x0=0.0, days=100, kink=0.01)   # parked on it
    f = N.satellite_forecast(NAME, frame, NO_BURNS, NOW, constellation="NavIC", off=True)
    assert f["confirm"] and f["station_lon"] == pytest.approx(81.02, abs=0.05)
    text, tone, _ = N.satellite_line(f, NOW)
    assert text.startswith(f"{NAME} is kept at 81.0° E, 2.0° west of the 83° E in our slot table; "
                           "the table may be out of date (to confirm). Its next east-west manoeuvre")
    assert "outside" not in text and "last chance" not in text and tone == "idle"
    assert N.geometry_line(f, NOW).endswith("(to confirm).")
    assert "slot to confirm" in outlook_html([f])
    assert [m["kind"] for m in N.expected_burns({NAME: f}, NOW)] == ["expected"]   # no latest date against a deadband it is not centred on
    line = N.constellation_line([f], NOW)[0]
    assert "slot to confirm" in line and "outside" not in line


def test_a_slot_to_confirm_stays_to_confirm_while_the_satellite_settles_or_its_orbit_is_old():
    """NVS-01, 19 and 20 Dec 2026: for the days after each burn it was counted outside its deadband instead."""
    frame, _ = history(NAME, station=-1.98, x0=0.0, days=100, kink=0.01)
    recent = burns(NAME, [-2.0])
    recent["window_end"] = NOW - pd.Timedelta(hours=6)
    for status, found, now in (("settling", recent, NOW), ("stale", NO_BURNS, NOW + pd.Timedelta(days=30))):
        f = N.satellite_forecast(NAME, frame, found, now, constellation="NavIC", off=True)
        assert (f["status"], f["confirm"], N.is_outside(f)) == (status, True, False)
        assert f["station_lon"] == pytest.approx(81.02, abs=0.05) and f["slot"] == 83   # what the tile says it with
    inside = N.satellite_forecast(NAME, frame, recent, NOW, constellation="NavIC", off=False)
    assert not inside["confirm"]   # moved back onto the slot in our table since: nothing to confirm


def test_off_the_slot_for_less_than_90_days_is_still_outside_the_box():
    frame, _ = history(NAME, station=-1.98, x0=0.0, days=20, kink=0.01)
    f = N.satellite_forecast(NAME, frame, NO_BURNS, NOW, constellation="NavIC", off=True)
    assert not f["confirm"] and "outside the ±0.5° deadband" in N.satellite_line(f, NOW)[0]


def test_too_few_routine_burns_assume_a_share_of_our_box_and_three_give_its_own():
    frame, acc = history(NAME, x0=0.0, v0=0.0)
    few = N.satellite_forecast(NAME, frame, burns(NAME, [-2.0, -2.0]), NOW, constellation="NavIC")
    assert few["own_known"] is False and few["own_half"] == pytest.approx(0.4)
    known = N.satellite_forecast(NAME, frame, burns(NAME, [-2.0, -2.2, -1.8]), NOW, constellation="NavIC")
    assert known["own_known"] is True
    assert known["own_half"] == pytest.approx(own_box_half_width(2.0 * abs(DRIFT_PER_KM), acc), rel=0.01)
    assert "assumed" not in N.satellite_line(known, NOW)[0]


def test_just_burned_waits_for_more_element_sets():
    frame, _ = history(NAME)
    recent = burns(NAME, [-2.0])
    recent["window_end"] = NOW - pd.Timedelta(hours=6)
    f = N.satellite_forecast(NAME, frame, recent, NOW, constellation="NavIC")
    assert f["status"] == "settling" and "next step follows" in N.satellite_line(f, NOW)[0]


def test_old_orbit_data_gives_no_look_ahead():
    frame, _ = history(NAME)
    f = N.satellite_forecast(NAME, frame, NO_BURNS, NOW + pd.Timedelta(days=30), constellation="NavIC")
    assert f["status"] == "stale" and "too little recent orbit data" in N.satellite_line(f, NOW)[0]


def test_the_ghost_marks():
    frame, _ = history(NAME, x0=0.0, v0=-0.04)
    f = N.satellite_forecast(NAME, frame, NO_BURNS, NOW, constellation="NavIC")
    marks = N.expected_burns({NAME: f}, NOW)
    assert {m["kind"] for m in marks} == {"expected", "latest"}
    import plotly.graph_objects as go
    base = go.Figure(go.Scatter(x=[NOW - pd.Timedelta(days=90), NOW], y=[0, 0]))
    base.update_layout(xaxis={"range": [NOW - pd.Timedelta(days=90), NOW]})
    out = forecast_marks.add_expected(base, marks, [NAME], NOW, NOW)
    assert len(out.data) == 3 and len(base.data) == 1                    # the kept figure is left as it was
    assert pd.Timestamp(out.layout.xaxis.range[1]) > NOW


def test_an_expected_mark_says_when_how_large_and_what_its_date_rests_on():
    frame, _ = history(NAME, x0=0.0, v0=-0.04)
    f = N.satellite_forecast(NAME, frame, NO_BURNS, NOW, constellation="NavIC")
    import plotly.graph_objects as go
    out = forecast_marks.add_expected(go.Figure(layout={"xaxis": {"range": [NOW - pd.Timedelta(days=90), NOW]}}),
                                      N.expected_burns({NAME: f}, NOW), [NAME], NOW, NOW)
    expected, latest = (next(t for t in out.data if t.name == name) for name in
                        ("expected east-west manoeuvre", "latest date for an east-west manoeuvre"))
    first, second = (t.hovertext[0].replace("<br>", " ") for t in (expected, latest))   # its lines are broken to fit a phone
    for card in (first, second):
        assert "Δa" in card and "Δv" in card and "m/s" in card
        assert "drift −0.0" in card and "° a day on 18<sup>th</sup> Nov 2026" in card
        assert card.count("<span") == 4                     # four short rows
    assert "assumed: 0.8 of its deadband" in first          # no routine burns to read its own from
    assert "Edge reached</span>" in second and "at ±0.5°" in second
    assert "last chance" not in str(out.to_dict()).lower()


def test_now_is_marked_on_the_timeline_and_the_axis_reaches_it():
    import plotly.graph_objects as go
    base = go.Figure(layout={"xaxis": {"range": [NOW - pd.Timedelta(days=90), NOW - pd.Timedelta(days=3)]}})
    out = forecast_marks.add_expected(base, [], [NAME], NOW - pd.Timedelta(days=3), NOW)
    line, = [s for s in out.layout.shapes if s.name == forecast_marks.NOW]
    assert pd.Timestamp(line.x0) == pd.Timestamp(line.x1) == NOW and (line.y0, line.y1, line.yref) == (0, 1, "paper")
    assert [a.text for a in out.layout.annotations if a.name == forecast_marks.NOW] == ["now"]
    assert pd.Timestamp(out.layout.xaxis.range[1]) > NOW and not base.layout.shapes   # the kept figure is left as it was
    assert forecast_marks.add_expected(base, [], [NAME], NOW) is base                 # nothing to add: the same figure


MEO = {"A": {"offset": 0.5, "offset_limit": 5.0, "rate": 0.6}, "B": {"offset": -0.2, "offset_limit": 5.0, "rate": -0.1}}


def test_a_plane_s_years_to_its_limit():
    text, tone, as_of = N.meo_line("Galileo", MEO, "2026-11-15")
    assert text == "Galileo plane A reaches its 5° node limit in about 8 years at today's rate. No action needed."
    assert tone == "ok" and as_of == "15 Nov"
    steady = {"A": {"offset": 0.5, "offset_limit": 5.0, "rate": -0.3}}   # moving back towards the pattern
    assert N.meo_line("GPS", steady, "2026-11-15")[0].startswith("No plane of GPS is moving towards its node limit")
    soon = {"C": {"offset": 4.8, "offset_limit": 5.0, "rate": 0.4}}
    text, tone, _ = N.meo_line("GLONASS", soon, "2026-11-15")
    assert "about 6 months" in text and tone == "warn"


def test_fuel_draws_each_number_beside_its_bar_with_the_scale_and_says_what_is_a_guess():
    from ui import outlook
    f = {"status": "ok"}
    html = outlook.fuel({NAME: f}, {NAME: {"rate": 3.2, "years": (12.2, 18.7), "from_budget": False}}, NOW)
    assert ">3.2 m/s<" in html and ">12–19 yr<" in html
    assert "<span>0</span><span>55 m/s</span>" in html and "<span>30+ yr</span>" in html   # each bar's ends
    assert "a budget for 15 years, ±35%" in html and "registry/" not in html                # in the head's tooltip; no file of ours named
    assert ">&gt; 30 yr<" in outlook.fuel({NAME: f}, {NAME: {"rate": 0.5, "years": (40.0, 90.0), "from_budget": False}}, NOW)
    over = outlook.fuel({NAME: f}, {NAME: {"rate": 80.0, "years": (1.0, 2.0), "from_budget": True}}, NOW)
    assert 'fu-bar over"><i style="width:100.0%"' in over
    assert outlook.fuel({NAME: {"status": "stale"}}, {}, NOW) == ""   # nothing worked out: no table at all


def test_the_fuel_tables_heads_are_short_and_the_help_says_what_a_full_bar_is_and_what_years_left_is_worked_out_from():
    from ui import outlook
    html = outlook.fuel({NAME: {"status": "ok"}}, {NAME: {"rate": 27.5, "years": (12.2, 18.7), "from_budget": False}}, NOW)
    from ui import forecast_explainer
    notes = forecast_explainer.body(operator=2)

    # no paragraph in the table: full scale is the class's yearly budget, not the largest value, in the help
    assert "end-of-life raise" not in html and "55 m/s, an assumed budget; amber past it" in html
    assert ("55 m/s a year, the yearly station-keeping budget assumed for this class of satellite "
            "(50 m/s + 10% reserve): a typical budget&#x27;s share for one year of design life. "
            "Not this satellite&#x27;s own figure, which operators do not publish. Amber: over it") in notes
    assert ("(15-year design life × 55 m/s = 825 m/s, ±35%) − Δv spent since launch at this year&#x27;s rate − the "
            "end-of-life raise (7–11 m/s), ÷ this year&#x27;s rate. An estimate, not a measurement") in notes
    assert "said on its row: 2 here" in notes and "said on its row: none yet" in forecast_explainer.body()
    assert '<i style="width:50.0%"></i>' in html and "fu-own" not in html          # 27.5 of the class's 55 m/s


def test_a_satellites_own_budget_from_the_registry_is_its_bars_full_scale_and_its_row_says_so(monkeypatch):
    from ui import outlook
    monkeypatch.setattr(N, "_budgets", lambda: {NAME: {"satellite": NAME, "design_life_years": "10", "budget_m_s": "400"}})
    launched = NOW - pd.Timedelta(days=5 * 365.25)
    frame = history(NAME, days=200)[0].assign(LAUNCH_DATE=launched)
    made = burns(NAME, [-2.0, -2.0, -2.0, -2.0])
    f = N.fuel_forecast(NAME, frame, made, NOW)

    assert f["from_budget"] and f["yearly"] == pytest.approx(40.0)                  # 400 m/s over its 10 years
    assert f["years"][0] == f["years"][1] == pytest.approx((400 - f["rate"] * 5) / f["rate"], rel=0.01)
    html = outlook.fuel({NAME: {"status": "ok"}}, {NAME: {**f, "rate": 10.0}}, NOW)
    assert '<i style="width:25.0%"></i>' in html                                    # 10 of its own 40 m/s a year
    assert "of 40 m/s a year: its operator&#x27;s own budget over its design life" in html
    monkeypatch.setattr(N, "_budgets", lambda: {})
    assert N.fuel_forecast(NAME, frame, made, NOW)["yearly"] is None                # none in the registry: the class's


def test_the_line_always_says_as_of():
    html = N.line_html(("x", "ok", "15 Nov"))
    assert "as of 15 Nov" in html and "it changes if the operator manoeuvres" in html
    assert N.line_html(("x", "ok", "15 Nov"), short=True).count("as of 15 Nov") == 1


def test_the_explainer_is_one_line_a_picture_and_its_sources():
    from ui import forecast_explainer as E
    assert E.diagram().count("<polyline") == 4 and "<svg" in E.diagram()
    body = E.body()
    assert "Soop, Handbook of Geostationary Orbits" in body and "Not knowable" in body and "box" not in body
    assert "Latest date to manoeuvre" in body and "last chance" not in body.lower() and "How a manoeuvre is found" not in body
    from config.config import DEFAULT_PARAMS
    rule = E.body(slot=False, thresholds=DEFAULT_PARAMS)   # the rule a manoeuvre is found by, with the thresholds in use
    assert "How a manoeuvre is found" in rule and "|Δa| ≥ 1.5 km" in rule and "|Δi| ≥ 0.1°" in rule and "z-score of the step ≥ 3.5" in rule


@pytest.mark.usefixtures("history_day")
def test_a_real_constellation_gets_a_line_per_satellite_and_for_the_constellation():
    from ui import data, next_step_data
    result = data.load("NavIC")
    line = next_step_data.constellation_line("NavIC", result)
    assert line[1] in ("ok", "accent", "warn", "idle") and line[0]   # the frozen test data is old: words, maybe no date
    lines = next_step_data.satellite_lines("NavIC", result)
    assert set(lines) == set(result["health"]["Satellite"]) and all(text for text, _, _ in lines.values())
    assert next_step_data.look_ahead("NavIC", result) == next_step_data.look_ahead("NavIC", result)   # kept, not redone


def outlook_html(forecasts):
    from ui import outlook
    return outlook.outlook(forecasts, NOW)


def test_outlook_draws_a_due_satellite_with_its_edge_and_counts_it():
    from ui import outlook
    frame, _ = history(NAME, x0=0.0, v0=-0.04)    # about 12 days to the edge
    f = N.satellite_forecast(NAME, frame, NO_BURNS, NOW, constellation="NavIC")
    html = outlook.outlook([f], NOW, "as of 17 Nov")
    assert 'class="ol-edge"' in html and 'class="ol-ideal"' in html and 'class="ol-last"' in html
    # each date by its full name, in the key and in the row's card; now marked where the axis starts
    assert "expected east-west manoeuvre" in html and "latest date to manoeuvre" in html and "deadband edge reached" in html
    assert "<b>Expected</b>" in html and "<b>Latest date</b>" in html and "<b>Edge reached</b>" in html
    assert "last chance" not in html.lower() and '<span style="left:0.0%">now</span>' in html
    assert '<b class="num">1</b><span>E-W manoeuvres due' in outlook.figures([f], NOW)
    assert "box" not in html.lower().replace("box-", "")


def test_a_weak_satellite_far_from_its_edge_is_not_due():
    from ui import outlook
    f = {"name": NAME, "status": "weak", "off": False, "pos": 0.1, "box": 0.5, "edge_days": 200, "as_of": NOW, "confirm": False}
    assert "1 of 1" not in N.constellation_line([f], NOW)[0]
    assert '<b class="num">0</b><span>E-W manoeuvres due' in outlook.figures([f], NOW)
    past = {**f, "pos": 0.6, "edge_days": 0}
    assert '<b class="num">1</b><span>E-W manoeuvres due' in outlook.figures([past], NOW)


def test_settling_without_a_recorded_manoeuvre_still_has_a_line():
    text, tone, _ = N.satellite_line({"name": NAME, "status": "settling", "as_of": NOW}, NOW)
    assert text.startswith(f"{NAME}: next step follows") and tone == "accent"


def test_outlook_keeps_the_manoeuvre_window_inside_its_track():
    """A window that starts before the track's end and ends after it is cut at the end (NVS-03 ran over its '> 60 d')."""
    import re
    from ui import outlook
    frame, _ = history(NAME, x0=0.0, v0=-0.04)
    f = N.satellite_forecast(NAME, frame, NO_BURNS, NOW, constellation="NavIC")
    seen = 0
    for horizon in range(4, 40):
        for left, width in re.findall(r'class="ol-ideal" style="left:([\d.]+)%;width:([\d.]+)%"', outlook.outlook([f], NOW, horizon=horizon)):
            seen += 1
            assert float(left) + float(width) <= 100.05, (horizon, left, width)
    assert seen


@pytest.mark.parametrize("days_ago, status", [(1, "settling"), (47, "no_data"), (None, "no_data")])
def test_only_a_recent_burn_is_settling(days_ago, status):
    """24 Dec: IRNSS-1B read "settling after a burn" 47 days after its last one; its newest days held too few element sets."""
    frame, _ = history(NAME, days=20)
    newest = frame["EPOCH"].max()
    thin = frame[(frame["EPOCH"] < newest - pd.Timedelta(days=8)) | (frame["EPOCH"] == newest)]
    found = NO_BURNS if days_ago is None else burns(NAME, [-2.0]).assign(window_end=newest - pd.Timedelta(days=days_ago))
    f = N.satellite_forecast(NAME, thin, found, NOW, constellation="NavIC")

    assert f["status"] == status
    assert ("too little recent orbit data" in N.satellite_line(f, NOW)[0]) == (status == "no_data")


def test_the_north_south_gauge_uses_the_range_a_satellite_is_allowed():
    """25 Dec: BeiDou-3 G1 at 2.87° read as outside 0° ±1° here and inside "under 3°" on Overview."""
    frame, _ = history("BeiDou-3 G1", inc=2.87)
    f = N.satellite_forecast("BeiDou-3 G1", frame, NO_BURNS, NOW, 1.0, "BeiDou-3")
    assert (f["target"], f["tolerance"]) == (0.0, 3.0)
    assert f["ns"]["reach_days"] == pytest.approx(0.13 / 0.85 * 365.25, rel=0.05)
