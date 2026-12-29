"""Overview's Health card (ui/nutshell_health.py): its title names the costliest check, a what-if adds what one more
passing satellite is worth, and the funnel's counts are the summary's."""
import json
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd
import pytest

from analysis.meo_run import assess_meo
from config.config import MEO_SATS
from data import celestrak
from ui import data, palette, sat_grid, system_summary
from ui import nutshell_health as nh


def _measured(**over):
    sats = [{"name": "A", "group": "IGSO", "score": 96, "state": palette.SLOT_IN, "station": True, "orbit": True, "clock_steady": True, "care": True, "ok": True},
            {"name": "B", "group": "GEO", "score": 67, "state": palette.SLOT_IN, "station": True, "orbit": False, "clock_steady": None, "care": True},
            {"name": "C", "group": "GEO", "score": 58, "state": palette.SLOT_OFF, "station": False, "orbit": False, "clock_steady": True, "care": True},
            {"name": "D", "group": "set aside", "score": None, "state": palette.SLOT_LEFT, "station": None, "orbit": None}]
    base = {"name": "NavIC", "score": 75, "healthy": 1, "total": 4, "sats": sats,
            "clock": (2, 2), "station": (2, 3), "orbit": (1, 3), "care": (3, 3),
            "score_parts": [("clock", 100.0, 0.45), ("station", 200 / 3, 0.27), ("orbit", 100 / 3, 0.18), ("care", 100.0, 0.10)]}
    measured = {**base, **over}
    measured["sats"] = [{"operating_status": "in service", **sat} for sat in measured["sats"]]
    return measured


def test_losses_are_points_of_100_costliest_first():
    lost = nh.losses(_measured())
    assert [k for k, _ in lost][:2] == ["orbit", "station"]
    assert round(lost[0][1], 1) == 12.0 and round(lost[1][1], 1) == 9.0   # 0.18 x 66.7 and 0.27 x 33.3


def test_title_names_what_passes_and_the_costliest_check():
    assert nh.title(_measured()) == ("NavIC scores 75: its clocks are within limits, "
                                     "but 2 of 3 satellites score below 80 of 100 for inclination")


def test_one_more_passing_raises_that_part_only():
    after = nh.one_more(_measured(usable=(3, 3)), "station")
    rates = {k: r for k, r, _ in after["score_parts"]}
    assert rates["station"] == 100.0 and round(rates["orbit"], 1) == 33.3
    assert after["score"] == round(45 + 27 + 18 / 3 + 10)


def test_usable_share_can_be_the_costliest_part_and_is_named_in_the_title():
    measured = _measured(name="Galileo", score=90, score_parts=[("clock", 100.0, 0.40), ("orbit", 100.0, 0.35),
                                                                 ("station", 100.0, 0.25)],
                        usable=(27, 30))
    lost = nh.losses(measured)
    assert lost[0][0] == "usable" and round(lost[0][1], 1) == 10.0
    assert nh.title(measured) == ("Galileo scores 90: its clocks are within limits, "
                                  "but its operator marks 3 of 30 not usable")


def test_one_more_uses_the_same_score_rule_as_the_header():
    measured = _measured(name="Galileo", score=40, score_parts=[("clock", 100.0, 0.4), ("orbit", 50.0, 0.3),
                                                                 ("station", 50.0, 0.3)], usable=(1, 2))
    after = nh.one_more(measured, "orbit")
    assert after["score"] == system_summary.score_from(after["score_parts"], after.get("usable"))[0]
    assert nh.title(after).startswith(f"Galileo scores {after['score']}:")


def test_funnel_is_a_column_per_satellite_with_why_in_each_square():
    result = {"health": pd.DataFrame({"Satellite": ["A", "B", "C"]}), "set_aside": ["D"], "moving": {"E": "2026-11-01"}}
    html = nh.funnel(_measured(), result)
    # scored, in position, healthy: each of the header's 4; new E is drawn, outside the count (18 Dec)
    for count in ("<b>3</b> of 4", "<b>2</b> of 4", "<b>1</b> of 4"):
        assert count in html
    assert "Tracked" not in html   # every one is: a row that all pass says nothing (29 Dec)
    assert html.count('class="sg-row"') == 3 and html.count("sg-sq ") == 3 * 5 + 4   # 3 rows of 5, then the key
    assert "<b>D</b><br>set aside: not scored" in html and "<b>E</b><br>new since 2026-11-01" in html
    assert "<b>C</b><br>outside its longitude deadband" in html and "<b>B</b><br>health 67.0: below 80" in html


def test_the_funnel_does_not_count_a_satellite_its_operator_marks_not_usable_as_in_step():
    sats = [{"name": "E01", "group": "A", "score": 95, "state": palette.SLOT_IN, "operating_status": "not usable"},
            {"name": "E02", "group": "A", "score": 95, "state": palette.SLOT_IN, "operating_status": "in service", "ok": True},
            {"name": "E03", "group": "A", "score": 95, "state": palette.SLOT_IN, "operating_status": "unknown"}]
    measured = _measured(name="Galileo", sats=sats, total=3, healthy=1)
    result = {"health": pd.DataFrame({"Satellite": ["E01", "E02", "E03"]}), "set_aside": [], "moving": {}}
    html = nh.funnel(measured, result)
    row = html.split("In step in its plane", 1)[1]
    assert row.split("</b>", 1)[0].endswith("<b>1")   # E02 only, of the header's 3
    assert "<b>E01</b><br>in step in its plane, but its operating status is not usable" in html
    assert "<b>E03</b><br>in step in its plane, but its operating status is no data" in html


# --- the funnel narrows: a step never counts a satellite that the step before it did not pass (23 Dec: GPS 19 in step,
# then 25 with score >= 80 and in position) ---

def _passed(measured, result, monkeypatch):
    """The satellites each step counts, in the steps' order: the header's own, passing."""
    drawn = {}
    monkeypatch.setattr(sat_grid, "grid", lambda columns, rows, *rest: drawn.update(columns=columns, rows=rows) or "")
    nh.funnel(measured, result)
    inside = {sat["name"] for sat in measured["sats"] if nh.almanac_status.inside(sat.get("operating_status"))}
    steps = [{name for name, (state, _) in zip(drawn["columns"], cells) if state == "ok" and name in inside}
             for _, cells in drawn["rows"]]
    assert [f"<b>{len(step)}</b> of {len(inside)}" for step in steps] == [count for (_, count), _ in drawn["rows"]]
    return steps


def _narrows(measured, result, monkeypatch):
    steps = _passed(measured, result, monkeypatch)
    for before, after in zip(steps, steps[1:]):
        assert after <= before, f"{measured['name']}: counted later, not passed before: {sorted(after - before)}"
    assert len(steps[-1]) == measured["healthy"]   # the last step's count is the header's
    return steps


def _real_planes(name):
    """The constellation as its orbits of 16 Dec 2026 have it (tests/fixtures/risk_orbits.json)."""
    rows = json.loads((Path(__file__).parent / "fixtures/risk_orbits.json").read_text())["rows"]
    omm = {"OBJECT_NAME": name, "OBJECT_ID": "2000-001A", "EPHEMERIS_TYPE": 0, "CLASSIFICATION_TYPE": "U",
           "ELEMENT_SET_NO": 999, "REV_AT_EPOCH": 1, "BSTAR": 0, "MEAN_MOTION_DOT": 0, "MEAN_MOTION_DDOT": 0}
    fresh = {row["NORAD_CAT_ID"]: [celestrak.as_history_row({**omm, **row})] for row in rows
             if row["NORAD_CAT_ID"] in MEO_SATS[name].values()}
    return assess_meo(name, datetime(2026, 12, 17, 6, tzinfo=timezone.utc), fresh=fresh)


@pytest.mark.parametrize("name", ["NavIC", "QZSS", "BeiDou-3"])
@pytest.mark.usefixtures("history_day")
def test_no_step_counts_a_satellite_an_earlier_step_did_not_pass_by_slot(name, monkeypatch):
    result = data.load(name)
    _narrows(system_summary.summary(name, result), result, monkeypatch)


@pytest.mark.parametrize("name", list(MEO_SATS))
def test_no_step_counts_a_satellite_an_earlier_step_did_not_pass_by_plane(name, monkeypatch, reviewed_registry):
    result = _real_planes(name)
    measured = system_summary.summary(name, result)
    assert any(sat["state"] == palette.SLOT_UNKNOWN for sat in measured["sats"])   # each has one not judged
    assert len(_narrows(measured, result, monkeypatch)[-1]) > 10   # and most are


def _plane_row(name, slot="A1", **over):
    """A satellite in plane A, every measured part 100; without a "spacing" check its place in the plane is not judged."""
    return {"name": name, "signal_id": name, "plane": "A", "registry_plane": "A", "plane_agrees": True, "slot": slot,
            "slot_at": None, "shares_slot": False, "u": 0.0, "node_rate": 0.0, "score": 100.0, "status": "Healthy",
            "parts": {"plane": 100, "inclination": 100, "height": 100, "eccentricity": 100},
            "checks": [("plane", 0.0, 0.0, 0.0, 100)], **over}


def test_a_satellite_whose_place_in_its_plane_is_not_judged_is_not_counted_in_step_nor_healthy(monkeypatch):
    held = _plane_row("HELD", parts={"plane": 100, "spacing": 100, "inclination": 100, "height": 100, "eccentricity": 100},
                      checks=[("plane", 0.0, 0.0, 0.0, 100), ("spacing", 60.0, 60.0, 0.0, 100)])
    unlisted, sharing = _plane_row("UNLISTED", "A2F"), _plane_row("SHARING", "A1", shares_slot=True)
    off_plane = _plane_row("OFF", parts={"plane": 40, "inclination": 100, "height": 100, "eccentricity": 100},
                           checks=[("plane", 0.0, 9.0, 9.0, 40)])   # off its plane, so never spaced
    rows = [held, unlisted, sharing, off_plane]
    result = {"rows": rows, "health": pd.DataFrame({"Satellite": [row["name"] for row in rows]}), "set_aside": [], "moving": {}}
    measured = system_summary.summary("GPS", result)

    assert _narrows(measured, result, monkeypatch) == [{"HELD"}, {"HELD"}] and measured["healthy"] == 1
    monkeypatch.undo()
    html = nh.funnel(measured, result)
    # we know where they are: what is missing is a slot of their own to check them against
    assert "<b>UNLISTED</b><br>no slot to check against: slot A2F not listed" in html
    assert "<b>SHARING</b><br>no slot to check against: shares slot A1; the satellite nearer it is measured" in html
    assert "<b>OFF</b><br>off its plane<" in html   # in Home's words


def test_in_position_reads_where_the_satellite_is_not_how_fast_it_drifts(monkeypatch):
    """BeiDou-3 G1, 23 Dec: inside its deadband and counted healthy, but its drift scored under 80, so the step above
    said it was outside its deadband."""
    drifting = {"name": "G1", "group": "GEO", "score": 84.5, "state": palette.SLOT_IN, "station": False, "ok": True}
    measured = _measured(name="BeiDou-3", sats=[drifting], total=1, healthy=1)
    result = {"set_aside": [], "moving": {}}
    assert _narrows(measured, result, monkeypatch) == [{"G1"}]   # all pass every step: the last one alone is drawn


@pytest.mark.parametrize("broadcast, score, words", [
    ("bad", 95.0, "not flagged healthy in its broadcast"), ("silent", 95.0, "in step in its plane, but silent: no navigation message"),
    ("ok", 79.9, "health 79.9: below 80")])   # the flag is not what drops it (Grok, 23 Dec)
def test_the_last_step_blames_the_broadcast_flag_only_when_it_is_the_reason(broadcast, score, words):
    sats = [{"name": "G01", "group": "A", "score": score, "state": palette.SLOT_IN, "ok": False, "broadcast": broadcast}]
    html = nh.funnel(_measured(name="GPS", sats=sats, total=1, healthy=0), {"set_aside": [], "moving": {}})
    assert f"<b>G01</b><br>{words}" in html


# --- 24 Dec: the count, its squares and the finding under them say one thing ---

def test_only_a_satellite_with_a_score_is_counted_as_scored(monkeypatch):
    """GLONASS, 23 Dec: "Scored 30 of 30" while COSMOS 2434, 2436 and 2456 have no score."""
    sats = [{"name": "HELD", "group": "1", "score": 95.0, "state": palette.SLOT_IN, "ok": True},
            {"name": "NONE", "group": "1", "score": None, "state": palette.SLOT_UNKNOWN,
             "unjudged": ("no slot to check against", "no slot to check against: no plane in the IGS satellite file")}]
    measured, result = _measured(name="GLONASS", sats=sats, total=2, healthy=1), {"set_aside": [], "moving": {}}

    assert _narrows(measured, result, monkeypatch) == [{"HELD"}, {"HELD"}, {"HELD"}]
    monkeypatch.undo()
    html = nh.funnel(measured, result)
    assert "<b>NONE</b><br>no score, no slot to check against: no plane in the " in html
    assert html.count("<b>NONE</b><br>out at an earlier step") == 2


def test_the_finding_counts_every_satellite_the_squares_show_out_of_position_in_home_s_words(monkeypatch):
    """GPS, 23 Dec: 7 amber squares over "5 of 24 satellites are out of step in their planes". Two of the 7 are off
    their plane, so their spacing is not measured and the station check does not judge them."""
    from views import home
    every = {"plane": 100, "spacing": 100, "inclination": 100, "height": 100, "eccentricity": 100}

    def row(name, plane, spacing=None):
        parts = {**every, "plane": plane, "spacing": spacing}
        if spacing is None:
            del parts["spacing"]
        return _plane_row(name, parts=parts, checks=[(key, 0.0, 9.0, 9.0, parts[key]) for key in ("plane", "spacing") if key in parts])

    rows = [row("HELD", 100, 100), row("UNSPACED", 90), row("OFF", 90, 100), row("LATE", 100, 90)]
    result = {"rows": rows, "health": pd.DataFrame({"Satellite": [r["name"] for r in rows]}), "set_aside": [], "moving": {}}
    measured = system_summary.summary("GPS", result)
    assert measured["station"] == (1, 3)   # the score's own count: UNSPACED is not judged by it
    why = "2 off their plane, 1 out of step"

    assert nh.title(measured).endswith(f"3 of 4 satellites are out of position: {why}")
    assert "It judges only the 3 whose spacing is measured: 2 do not pass." in nh.verdict(measured, "")
    html = nh.funnel(measured, result)
    assert html.count("off its plane<") == 2 and html.count("out of step<") == 1   # the squares, one by one
    system = {**system_summary.whole("GPS", [measured]), "name": "GPS"}
    assert f"not counted healthy: {why}" in home._counted(system, home._split(system))


def test_a_slot_finding_says_what_fails_the_station_check():
    """25 Dec: the deadband alone; drift is a dated warning, not a way to fail."""
    measured = _measured(score_parts=[("clock", 100.0, 0.45), ("station", 0.0, 0.27), ("orbit", 100.0, 0.18),
                                      ("care", 100.0, 0.10)], station=(0, 3), orbit=(3, 3))
    assert nh.title(measured).endswith("but 3 of 3 satellites are outside their longitude deadband")


def test_a_slot_to_confirm_is_not_said_to_be_outside_its_deadband():
    """25 Dec, QZSS: this finding said 3 of 6 outside, the Station-keeping card named two; the third, QZS-1R, is kept
    steadily off the slot in our table."""
    over = {"score_parts": [("clock", 100.0, 0.45), ("station", 0.0, 0.27)], "station": (0, 3), "usable": (3, 3),
            "health": 45.0, "dependability": [None, 0, 3]}
    sats = [{**sat, "station": False, "state": palette.SLOT_OFF} for sat in _measured()["sats"][:3]]
    measured = _measured(sats=sats, **over)
    assert nh.title(measured, {"C"}).endswith("but 2 of 3 satellites are outside their longitude deadband, and 1 more has a slot to confirm")
    assert nh.title(measured, {"A", "B", "C"}).endswith("but 3 of 3 satellites have a slot to confirm")
    assert "It does not pass C: slot to confirm (kept steadily off the slot in our table)." in nh.verdict(measured, "", "", {"C"})
    html = nh.funnel(measured, {"set_aside": {}, "moving": {}}, {"C"})
    assert html.count("slot to confirm<") == 1 and html.count("outside its longitude deadband<") == 2
