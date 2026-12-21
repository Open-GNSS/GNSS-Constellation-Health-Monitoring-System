"""Overview's Health card (ui/nutshell_health.py): its title names the costliest check, a what-if adds what one more
passing satellite is worth, and the funnel's counts are the summary's."""
import pandas as pd

from ui import nutshell_health as nh
from ui import system_summary


def _measured(**over):
    sats = [{"name": "A", "group": "IGSO", "score": 96, "station": True, "orbit": True, "clock_steady": True, "care": True, "ok": True},
            {"name": "B", "group": "GEO", "score": 67, "station": True, "orbit": False, "clock_steady": None, "care": True},
            {"name": "C", "group": "GEO", "score": 58, "station": False, "orbit": False, "clock_steady": True, "care": True},
            {"name": "D", "group": "set aside", "score": None, "station": None, "orbit": None}]
    base = {"name": "NavIC", "score": 75, "healthy": 1, "total": 4, "sats": sats,
            "clock": (2, 2), "station": (2, 3), "orbit": (1, 3), "care": (3, 3),
            "score_parts": [("clock", 100.0, 0.45), ("station", 200 / 3, 0.27), ("orbit", 100 / 3, 0.18), ("care", 100.0, 0.10)]}
    return {**base, **over}


def test_losses_are_points_of_100_costliest_first():
    lost = nh.losses(_measured())
    assert [k for k, _ in lost][:2] == ["orbit", "station"]
    assert round(lost[0][1], 1) == 12.0 and round(lost[1][1], 1) == 9.0   # 0.18 x 66.7 and 0.27 x 33.3


def test_title_names_what_passes_and_the_costliest_check():
    assert nh.title(_measured()) == ("NavIC scores 75: its clocks are within limits, "
                                     "but 2 of 3 satellites are off their designed inclination")


def test_one_more_passing_raises_that_part_only():
    after = nh.one_more(_measured(), "station")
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
    # tracked, scored, in position, healthy: each of the header's 4; new E is drawn, outside the count (18 Dec)
    for count in ("<b>4</b> of 4", "<b>3</b> of 4", "<b>2</b> of 4", "<b>1</b> of 4"):
        assert count in html
    assert html.count('class="sg-row"') == 4 and html.count("sg-sq ") == 4 * 5 + 4   # 4 rows of 5, then the key
    assert "<b>D</b><br>set aside: not scored" in html and "<b>E</b><br>new since 2026-11-01" in html
    assert "<b>C</b><br>outside its longitude deadband" in html and "<b>B</b><br>score 67: below 80" in html


def test_the_funnel_does_not_count_a_satellite_its_operator_marks_not_usable_as_in_step():
    sats = [{"name": "E01", "group": "A", "score": 95, "station": True, "operating_status": "not usable"},
            {"name": "E02", "group": "A", "score": 95, "station": True, "operating_status": "in service", "ok": True},
            {"name": "E03", "group": "A", "score": 95, "station": True, "operating_status": "unknown"}]
    measured = _measured(name="Galileo", sats=sats, total=3, healthy=1)
    result = {"health": pd.DataFrame({"Satellite": ["E01", "E02", "E03"]}), "set_aside": [], "moving": {}}
    html = nh.funnel(measured, result)
    row = html.split("In step in its plane", 1)[1]
    assert row.split("</b>", 1)[0].endswith("<b>1")   # E02 only, of the header's 3
    assert "<b>E01</b><br>in step in its plane, but its operating status is not usable" in html
    assert "<b>E03</b><br>in step in its plane, but its operating status is no data" in html
