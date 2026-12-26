"""Station-keeping gives one answer to one question: one date for a manoeuvre, counts that agree, and where the score
reads something else, a line that says so. The cases are those of the orbit history of 25 Dec 2026."""
import re

import numpy as np
import pandas as pd

from analysis import burn_classes, commissioning
from analysis.history_run import DEFAULT_PARAMS, commissioning_burns
from ui import burn_groups, burn_record, measures, next_step, nutshell_station, outlook, surfaces
from ui import station_settings as W
from ui import station_story as story
from ui.figures import burns as figures

NOW = pd.Timestamp("2026-12-25 18:00")
DAY = pd.Timedelta(days=1)


def _burns(*rows):
    """(satellite, kind, window start, window end, Δa, Δi) -> the burns table."""
    return pd.DataFrame([(s, k, pd.Timestamp(a), pd.Timestamp(b), da, di) for s, k, a, b, da, di in rows],
                        columns=figures.COLUMNS)


QZS2 = _burns(("QZS-2", "east-west", "2026-05-01", "2026-05-04", 3.0, 0.0),
              ("QZS-2", "east-west", "2026-10-17", "2026-11-13 02:51", 3.0, 0.0))


# ---- 2: one date for one manoeuvre -------------------------------------------------------------------------------

def test_a_manoeuvre_has_one_date_the_end_of_its_window_on_the_chart_in_the_cycle_and_in_the_list():
    row = figures.rhythm(QZS2, ["QZS-2"], NOW)[0]
    assert row["last"] == pd.Timestamp("2026-11-13 02:51") and round(row["since_days"]) == 43
    figure = figures.burn_timeline(QZS2, ["QZS-2"], NOW - 365 * DAY, NOW)
    assert pd.Timestamp(figure.data[0].x[-1]) == pd.Timestamp("2026-11-13 02:51")       # its mark
    assert "17<sup>th</sup> Oct 2026" in figure.data[0].hovertext[-1]                           # both ends of the window, said on its card
    assert "end of the window" in dict(W.DETECT_RULE)["Dated"]


# ---- 3, 4: where the score reads another record ------------------------------------------------------------------

HEALTH = {"EW Expected Interval (days)": 96.0, "EW Days Since Last": 27, "EW Pattern Confidence": "High", "EW Maneuvers": 4,
          "NS Expected Interval (days)": "N/A", "NS Days Since Last": "N/A", "NS Pattern Confidence": None, "NS Maneuvers": 0}


def test_the_score_table_says_how_many_of_the_manoeuvres_found_the_score_reads():
    six = _burns(*[("IRNSS-1C", "east-west", NOW - (d + 1) * DAY, NOW - d * DAY, 3.0, 0.0) for d in (28, 79, 130, 181, 232, 283)])
    ew = measures.burn_row("IRNSS-1C", six, 89, HEALTH, year=six)[3]
    assert ew["should"].startswith("every 96 d, overdue after 144") and ew["should"].endswith("reads 4 of 6")
    same = measures.burn_row("IRNSS-1C", six[:4], 89, HEALTH, year=six[:4])[3]
    assert "reads" not in same["should"]
    one = measures.burn_row("IRNSS-1A", six[:1].assign(satellite="IRNSS-1A"), 89,
                            {**HEALTH, "EW Expected Interval (days)": 59.0, "EW Maneuvers": 1})[3]
    assert one["should"].startswith("one found, taken as every 59 d")
    assert "75%" in W.SCORE_READS and "longer" in W.SCORE_READS and "newest orbit record, not to today" in W.SCORE_READS


def test_overdue_starts_on_the_day_it_is_overdue_after():
    health = {**HEALTH, "EW Expected Interval (days)": 30.0, "EW Days Since Last": 45}
    cell = measures.burn_row("IRNSS-1B", QZS2, 89, health)[3]
    assert cell["status"] == "warn" and "overdue since day 45" in cell["should"]


# ---- 5: a satellite parked lately has no pattern yet -------------------------------------------------------------

NEW = {"NVS-03": {"parked": pd.Timestamp("2026-11-13 05:59"), "east-west": pd.Timestamp("2026-12-06 04:27")},
       "QZS-7": {"parked": pd.Timestamp("2026-11-03 17:14")}}


def test_a_new_satellites_manoeuvres_before_it_parked_give_it_no_pattern():
    health = {**HEALTH, "EW Expected Interval (days)": 5.0, "EW Days Since Last": 17, "NS Expected Interval (days)": 0.0,
              "NS Days Since Last": 51, "NS Pattern Confidence": "Low", "EW Maneuvers": 5, "NS Maneuvers": 2}
    *_, ew, ns = measures.burn_row("NVS-03", QZS2, 89, health, new=NEW["NVS-03"])
    assert (ew["now"], ew["should"], ew["status"]) == ("6 Dec 2026", "no pattern yet", "idle")    # the page's own date
    missed = {**health, "EW Days Since Last": "N/A", "EW Maneuvers": 0}        # the score has none of it: no crash
    assert measures.burn_row("NVS-03", QZS2, 89, missed, new=NEW["NVS-03"])[3]["now"] == "6 Dec 2026"
    assert (ns["now"], ns["should"], ns["status"]) == ("none since it parked", "no pattern yet", "idle")
    overview = {"Expected Interval (days)": 3.0, "Days Since Last": 90, "_last_maneuver": pd.Timestamp("2026-09-25"),
                "_maintenance_score": 36.0, "EW Maneuvers": 6, "NS Maneuvers": 3}
    cell = measures.upkeep(overview, NEW["QZS-7"])
    assert (cell["now"], cell["should"], cell["status"]) == ("none since it parked", "no pattern yet", "idle")
    assert "9 manoeuvres" in cell["note"] and "score still reads" in cell["note"]        # not hidden
    assert measures.upkeep(overview)["should"].startswith("every 3 d")                   # one that is not new: as before


def test_new_satellites_are_those_with_no_interval_since_they_parked():
    raised = pd.DataFrame({"satellite": ["NVS-03", "NVS-03", "OLD"], "parked": [NEW["NVS-03"]["parked"]] * 3})
    burns = _burns(("NVS-03", "east-west", "2026-12-03", "2026-12-06 04:27", -3.0, 0.0),
                   ("OLD", "east-west", "2026-11-20", "2026-11-21", 2.0, 0.0), ("OLD", "east-west", "2026-12-20", "2026-12-21", 2.0, 0.0))
    assert measures.new_satellites({"commissioning_burns": raised, "burns": burns}) == {"NVS-03": NEW["NVS-03"]}
    assert measures.new_satellites({"commissioning_burns": None, "burns": burns}) == {}


# ---- 6: one bad element set is not a launch ----------------------------------------------------------------------

def _history(name, days, e, inc, sma, drift, launched):
    return pd.DataFrame({"satellite": name, "EPOCH": pd.Timestamp("2026-02-08") + pd.to_timedelta(days, unit="D"),
                         "ECCENTRICITY": e, "INCLINATION": inc, "SEMIMAJOR_AXIS": sma, "MEAN_MOTION": 1.0027,
                         "LonDrift_deg_per_day": drift, "LAUNCH_DATE": launched})


def test_a_satellite_launched_years_ago_was_not_raised_and_parked_by_its_bad_first_records():
    days, bad = np.arange(0, 30), 6
    one = lambda launched: _history("BeiDou-3 I3", days, [0.33] * bad + [0.004] * 24, [59.0] * bad + [55.0] * 24,
                                    42163.3 + 0.01 * np.sin(days), 0.01, launched)
    assert commissioning.commissioned_on(one("2019-11-04"), "BeiDou-3 I3") is not None          # what the score reads: not changed
    assert len(commissioning_burns(one("2026-01-20"), DEFAULT_PARAMS)) > 0                      # a new one still is
    assert commissioning_burns(one("2019-11-04"), DEFAULT_PARAMS).empty


# ---- 7: a raise that holds is a raise ----------------------------------------------------------------------------

def _raised_history(after):
    """A geostationary satellite's records: 40 days in its slot, then 12 at `after` km above it."""
    days = np.arange(0, 52)
    sma = np.where(days < 40, 42164.0, 42164.0 + after(days))
    return pd.DataFrame({"satellite": "IRNSS-1G", "EPOCH": pd.Timestamp("2026-11-04") + pd.to_timedelta(days, unit="D"),
                         "SEMIMAJOR_AXIS": sma, "INCLINATION": 5.6, "ECCENTRICITY": 0.0002, "MEAN_MOTION": 1.0027,
                         "LonDrift_deg_per_day": np.where(sma > 42200, -9.5, 0.02), "altitude_km": sma - 6378.137,
                         "ARG_OF_PERICENTER": 0.0, "RA_OF_ASC_NODE": 0.0, "MEAN_ANOMALY": 0.0})


def _step(history):
    before, after = history[history["EPOCH"] < "2026-12-14"].iloc[-1], history[history["EPOCH"] >= "2026-12-14"].iloc[0]
    return pd.DataFrame([{"satellite": "IRNSS-1G", "kind": "east-west", "window_start": before["EPOCH"], "window_end": after["EPOCH"],
                          "d_sma_km": 765.6, "d_inc_deg": 0.0, "pre_sma_med": 42164.0, "post_sma_med": 42929.6,
                          "pre_inc_med": 5.6, "post_inc_med": 5.6}])


def test_a_raise_its_newest_records_still_hold_is_the_end_of_life_not_a_record_error():
    held = _raised_history(lambda d: 765.6)
    row = burn_classes.classify(_step(held), held, "NavIC").iloc[0]
    assert row["burn_class"] == burn_classes.DISPOSAL and not row["counted"] and "graveyard" in row["note"]
    both = pd.concat([_step(held), _step(held).assign(kind="north-south", d_inc_deg=-0.29, post_inc_med=5.31)], ignore_index=True)
    assert set(burn_classes.classify(both, held, "NavIC")["burn_class"]) == {burn_classes.DISPOSAL}   # one step, one answer
    undone = _raised_history(lambda d: np.where(d < 45, 765.6, 0.0))      # back at its old height since: a record error
    assert burn_classes.classify(_step(undone), undone, "NavIC").iloc[0]["burn_class"] == burn_classes.ARTEFACT


def test_a_satellite_set_aside_is_never_the_headline_and_the_page_says_what_became_of_it():
    burns = _burns(*[("IRNSS-1G", "east-west", NOW - (d + 1) * DAY, NOW - d * DAY, 3.0, 0.0) for d in (20, 40, 60)],
                   ("IRNSS-1F", "east-west", NOW - 6 * DAY, NOW - 5 * DAY, 3.0, 0.0), ("IRNSS-1F", "east-west", NOW - 31 * DAY, NOW - 30 * DAY, 3.0, 0.0))
    said = story.timeline_claim(burns, ["IRNSS-1F", "IRNSS-1G", "IRNSS-1D"], "90 days", aside=["IRNSS-1D", "IRNSS-1G"])
    assert said == "IRNSS-1F manoeuvred most often: 2 times in the last 90 days"
    table = pd.DataFrame([{"satellite": "IRNSS-1G", "kind": "east-west", "burn_class": burn_classes.DISPOSAL, "delta_a_km": 765.6,
                           "window_start": pd.Timestamp("2026-12-10 04:24"), "window_end": pd.Timestamp("2026-12-14 04:39")}])
    lines = re.sub(r"<[^>]+>", "", story.aside_lines(["IRNSS-1D", "IRNSS-1G"], [table, None]))
    assert "IRNSS-1G raised 766 km out of its slot between 10 and 14 Dec 2026; set aside, not scored" in lines
    assert "IRNSS-1D set aside, not scored" in lines and story.aside_lines([], [table]) == ""


# ---- 9: the newest record left the drift that was fitted ---------------------------------------------------------

def _drifting(step):
    """Fifteen records over a week, the newest `step` km off the others."""
    epoch = pd.Timestamp("2026-12-22 23:45") - pd.to_timedelta(np.linspace(40, 0, 80), unit="D")
    sma = np.full(80, 42172.0)
    sma[-1] += step
    return pd.DataFrame({"satellite": "QZS-4 (Michibiki-4)", "EPOCH": epoch, "SEMIMAJOR_AXIS": sma, "INCLINATION": 40.8,
                         "ECCENTRICITY": 0.07, "altitude_km": sma - 6378.137, "LonDrift_deg_per_day": -0.1})


def test_a_step_at_the_newest_record_gives_no_date_from_the_drift_before_it(monkeypatch):
    monkeypatch.setattr(next_step.burn_context, "position_records", lambda history, name: (
        history["EPOCH"].to_numpy("datetime64[ns]").astype("int64"), -3.0 - 0.1 * np.linspace(-40, 0, 80), np.full(80, -0.1)))
    look = lambda step: next_step.satellite_forecast("QZS-4 (Michibiki-4)", _drifting(step), pd.DataFrame(), NOW, constellation="QZSS")
    assert look(0.3)["status"] == "ok"
    stepped = look(-14.3)
    assert stepped["status"] == "settling" and stepped["last_burn"] == pd.Timestamp("2026-12-22 23:45")
    assert next_step.due_dates([stepped], NOW) == [] and "stepped on 22 Dec" in next_step.not_dated([stepped])


# ---- words and marks ---------------------------------------------------------------------------------------------

def _forecast(name, pos=0.0, **more):
    return {"name": name, "status": "ok", "pos": pos, "box": 0.5, "confirm": False, "off": abs(pos) > 0.5, "v0": 0.005,
            "orbit_type": "GEO", "edge_days": 27.0, "as_of": NOW, "station": 0.0, "station_lon": 83.0, "slot": 83.0,
            "inclination": 0.04, "own_known": True, "rows": None, **more}


def test_a_slot_to_confirm_close_to_its_deadband_edge_is_said_beside_the_heading():   # 11
    near = [_forecast("NVS-01", confirm=True), _forecast("IRNSS-1C", edge_days=60.0)]
    assert nutshell_station.confirm_near(near, NOW) == "NVS-01, slot to confirm, reaches its own deadband edge in 27 days"
    assert nutshell_station.confirm_near(near[1:], NOW) == ""


def test_an_inclined_satellites_inclination_is_shown_with_why_nothing_is_worked_out_from_it():   # 12
    html = outlook.fuel({"IRNSS-1B": _forecast("IRNSS-1B", inclination=28.9, orbit_type="IGSO")}, {"IRNSS-1B": None}, NOW)
    assert "28.90°" in html and "north-south manoeuvre is dated for a geostationary satellite only" in html


def test_a_satellite_inside_its_tolerance_needs_nothing_to_bring_it_back():   # 21
    ns = {"correction_delta_v_m_s": 2.1, "delay_cost_m_s_per_day": 0.12}
    inside = outlook.fuel({"A": _forecast("A", ns=ns, target=0.0, tolerance=4.0)}, {}, NOW)
    assert "bring it back" not in inside and "none needed" in inside
    assert "bring it back" in outlook.fuel({"A": _forecast("A", inclination=6.0, ns=ns, target=0.0, tolerance=4.0)}, {}, NOW)


def test_the_year_is_one_year_for_the_list_the_classes_and_the_bar():   # 13
    ends = [NOW - 364 * DAY, NOW - 10 * DAY]
    table = pd.DataFrame([{"satellite": "A", "kind": "east-west", "when": end - 3 * DAY, "window_end": end,
                           "burn_class": burn_classes.ROUTINE_EW, "counted": True} for end in ends])
    dated = story.dated(table)
    assert burn_record.record_of(dated, NOW)["routine"] == 2 and story.class_counts([dated], NOW)["A"]["routine"] == 2
    assert story.dated(None) is None


def test_a_range_of_a_year_begins_where_the_scores_year_does_and_a_longer_one_is_not_cut():
    midnight = NOW.normalize()
    assert story.range_start(365, midnight, NOW) == NOW - 365 * DAY
    assert story.range_start(90, midnight, NOW) == midnight - 90 * DAY
    assert story.range_start(700, midnight, NOW) == midnight - 700 * DAY


def test_the_classes_count_says_routine():   # 14
    html = story._classes("A", {"routine": 7, "planned": 0, "response": 6, "off": 0, "open": 1}, {})
    assert "7 of 13 routine<" in html and "classified<" not in html


def test_most_often_is_said_of_one_satellite_or_of_all_that_tie_and_once_is_once():   # 15
    twice = _burns(*[(s, "east-west", NOW - (d + 1) * DAY, NOW - d * DAY, 3.0, 0.0) for s in "AB" for d in (10, 40)])
    assert story.timeline_claim(twice, ["A", "B"], "90 days") == "A and B manoeuvred most often: 2 times each in the last 90 days"
    once = twice[pd.to_datetime(twice["window_end"]) > NOW - 20 * DAY]
    assert story.timeline_claim(once, ["A", "B", "C"], "30 days") == "A and B manoeuvred once in the last 30 days; no manoeuvre found for C"


def test_one_step_found_in_both_kinds_is_counted_once_where_the_kinds_are_not_told_apart():   # 16, 17
    raised = _burns(("C", "east-west", "2026-10-30 13:17", "2026-11-02 09:21", 12119.8, 8.4),
                    ("C", "north-south", "2026-10-30 13:17", "2026-11-02 09:21", 12119.8, 8.4),
                    ("C", "east-west", "2026-11-09", "2026-11-13 05:59", -98.9, 0.0)).assign(parked=pd.Timestamp("2026-11-13 05:59"))
    assert "and 2 while C was raised and parked" in story.found_claim(["NavIC"], QZS2, "90 days", raised)
    assert "2 manoeuvres on its way to its slot, 2 to 13 Nov" in re.sub(r"<[^>]+>", "", story.raised_lines(raised, QZS2, NOW))
    figure = figures.burn_timeline(QZS2, ["QZS-2", "C"], NOW - 90 * DAY, NOW, commissioning=raised)
    marks = next(t for t in figure.data if t.name == W.COMMISSIONING)
    assert sorted({pd.Timestamp(x) for x in marks.x}) == [pd.Timestamp("2026-11-02 09:21"), pd.Timestamp("2026-11-13 05:59")]


def test_the_page_calls_it_a_manoeuvre():   # 18
    words = [name for _, name in (W.HISTORY, W.PATTERNS)] + [W.RECORD_NOT, W.CLASSES_NOTE, *(line for _, line in measures.BURN_COLUMNS),
             *burn_groups.WHY.values(), *burn_groups.WHY_SHORT.values()]
    record = {"routine": 9, "planned": 0, "response": 2, "off": 1, "open": 0, "decided": 12, "irregular": 3, "low": 0.1, "high": 0.5}
    for said in (*words, burn_record.words(record), *(str(t) for t in (*W.TERMS.values(), *W.RULES.values()))):
        assert not re.search(r"\bburns?\b", said, re.I), said


def test_what_was_tested_is_said_in_plain_words():   # 19
    told = lambda tests: dict(figures.tests_of({"burn_class": "response", "group": "response", "counted": True, "note": "x",
                                                "confidence": "high", "tests": tests, "kind": "east-west"})[3:])
    ew = told("T1 interval: fail, 1 d outside own range 19-44 d; 1 d against the model 40 d; T2 size: pass, 5.00 is 1.2x the own "
              "median 4.23; T3 direction: pass, drift before −0.036 degrees/day, reverses it, inside its deadband")
    assert ew == {"Interval": "1 d, outside its own usual 19 to 44 d; its drift predicts 40 d",
                  "Size": "lasting change 5.00 km, 1.2 times its own median of 4.23 km",
                  "Direction": "it drifted −0.036° a day before, and this reverses it, inside its deadband"}
    ns = told("N1 moves the inclination towards its target: False; N2 size: no norm; N3 gap: first; N4 radial move small")
    assert ns == {"Direction": "does not move the inclination towards its target", "Size": "too few to compare with",
                  "Interval": "the first of its kind in the record", "Semi-major axis": "changed little at the same time"}
    peers = told("T1 interval: no earlier burn; T2 size: fail, 2.10 is 3.4x the peers median 0.62; T3 direction: drift before too small to give a direction")
    assert peers == {"Interval": "no earlier manoeuvre to measure from",
                     "Size": "lasting change 2.10 km, 3.4 times other satellites' median of 0.62 km",
                     "Direction": "its drift before was too small to give a direction"}


def test_a_satellite_outside_but_drifting_back_needs_no_correction():   # 20
    last = {"delta_lambda_dot_deg_per_day": 0.0, "delta_a_km": 0.0, "delta_v_m_s": 0.0, "date": NOW}
    card = next_step.satellite_card(_forecast("QZS-7", pos=-0.67, rows={"ideal": last, "last_chance": last}), NOW)
    assert "0.00 m/s" not in card and "none needed: it is drifting back" in card


def test_one_interval_is_not_a_range_and_has_no_spread():   # 22
    row = figures.rhythm(QZS2, ["QZS-2"], NOW)[0]
    html = story._interval(row) + story._cycle(row, 200)
    assert "Spread" not in html and "193 to 193" not in html and "from one interval" in html


def test_before_inside_and_past_follow_the_numbers_shown():   # 23
    row = {**figures.rhythm(QZS2, ["QZS-2"], NOW)[0], "since_days": 26.6, "q1_days": 26.8, "q3_days": 28.9, "median_days": 27.9, "count": 13}
    assert "inside its usual interval" in story._cycle(row, 60)


def test_a_card_with_no_data_has_no_green_edge():   # 39
    scored = {"score": None, "status": "no data", "says": "No data", "health": None, "dependability": None, "missing": ""}
    html = surfaces.tile("IGSO-2S", slot="in slot", slot_status="ok", scored=scored)
    assert 'class="tile idle"' in html and "in slot" in html


def test_a_chapter_can_say_whose_it_is():   # 40
    assert "GPS · " + W.HISTORY[1] in story.chapter(W.HISTORY, "x", of="GPS")
