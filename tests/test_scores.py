"""One source of every score: Home and each constellation's own Overview can never show different numbers.

5 Dec 2026: Home said NavIC 75 while NavIC's Overview said 82. Home read a copy the scheduled job had counted hours
earlier, on older code, and Overview counted live with the reader's own limits. Now both take the score from
ui/scores.py summary(), and nothing else may make one."""
import re
import subprocess
from html import unescape

from ui import data, scores, system_summary, three_measures


def test_nothing_but_ui_scores_makes_a_score():
    """No page or helper calls ui.system_summary.summary itself: every score comes through ui/scores.py."""
    calls = subprocess.run(["git", "grep", "-n", "-E", r"(system_summary\.summary|from ui\.system_summary import[^\n]*\bsummary\b)",
                            "--", "views", "ui", "console", "dashboard.py", "admin.py"],
                           capture_output=True, text=True).stdout.splitlines()
    assert [line for line in calls if not line.startswith("ui/scores.py:")] == []


def test_the_readers_own_limits_reach_home_too():
    """The limits a reader moves in the settings panel count on Home as on the constellation's page: one key."""
    assert scores.frozen({"z_threshold": 4.0}) == (("z_threshold", 4.0),) and scores.frozen(None) == ()


def _sat(operating_status, broadcast="ok", **more):
    return {"orbit": True, "station": True, "clock_steady": True, "care": True, "broadcast": broadcast,
            "operating_status": operating_status, **more}


def _part(name, sats):
    measured = system_summary._measures(sats, name)
    return {"name": name, "sats": sats, "checked": sum(s["broadcast"] is not None for s in sats), "flag_agrees": (0, 0),
            "burn_record": None, "healthy": len(sats), "total": len(sats), "settling": {}, "flagged_healthy": None,
            "broadcast_newest": None, "broadcast_source": None, **measured}


def test_all_measures_passing_with_27_of_30_in_service_scores_90():
    measured = system_summary._measures([_sat("in service")] * 27 + [_sat("not usable", broadcast="bad")] * 3, "Galileo")
    assert measured["score"] == 90 and measured["usable"] == (27, 30)


def test_no_operating_status_is_no_score():
    """Until 25 Dec it was a score of 100: a status not read counted as every satellite in service."""
    measured = system_summary._measures([_sat(None, broadcast="bad")] * 30, "Galileo")
    assert measured["score"] is None and measured["kept_score"] == 100 and measured["usable_part"] is None


def test_a_silent_satellite_counts_as_not_in_service_and_one_with_no_data_stays_out_of_the_share():
    """The founder, 25 Dec: silence lowers the score. It used to stay out: 24 of 27, a score of 89."""
    measured = system_summary._measures([_sat("in service")] * 24 + [_sat("not usable", broadcast="bad")] * 3
                                        + [_sat("unknown", broadcast="silent")] * 3
                                        + [_sat("unknown", broadcast=None)], "Galileo")
    assert measured["score"] == 80 and measured["usable"] == (24, 30)


def test_whole_system_uses_each_parts_operating_status_once():
    high = _part("BeiDou-3", [_sat("in service")] * 9 + [_sat("not usable")])
    low = _part("BeiDou-3 MEO", [_sat("in service"), _sat("not usable")])
    whole = system_summary.whole("BeiDou-3", [high, low])
    assert whole["usable"] == (10, 12) and whole["score"] == 83


def test_a_kept_count_is_not_used_for_a_newer_status_fitted_orbits_coverage_file_or_day(monkeypatch):
    """The kept count belongs to the files it was made from: a newer one of any of the three counts again. So does a
    snapshot of another day, whatever else is in it: the probability of leaving service is as of that day."""
    counted, held = [], {"version": 1, "checked": "08:42", "made": "25 Dec", "day": "2026-12-26"}
    monkeypatch.setattr(scores.home_data, "keys", lambda gap: ("this hour", "these orbits", "this check"))
    monkeypatch.setattr(data, "load", lambda *_: {})
    monkeypatch.setattr(scores.almanac_snapshot, "read_for_page", lambda: {"snapshot": {
        "as_of": {"status": held["version"]}, "published_at": held["day"] + "T05:00:00Z"}})
    monkeypatch.setattr(data, "fitted_orbits", lambda: {"checked": held["checked"], "satellites": []})
    monkeypatch.setattr(scores.satellite_score, "published_loss", lambda name: {"made": held["made"]})
    monkeypatch.setattr(system_summary, "summary", lambda *_: counted.append(tuple(held.values())) or {})
    for newer in ({}, {}, {"version": 2}, {"checked": "08:52"}, {"made": "26 Dec"}, {"day": "2026-12-27"}):
        held.update(newer)
        scores.summary("NavIC")
    assert counted == [(1, "08:42", "25 Dec", "2026-12-26"), (2, "08:42", "25 Dec", "2026-12-26"), (2, "08:52", "25 Dec", "2026-12-26"),
                       (2, "08:52", "26 Dec", "2026-12-26"), (2, "08:52", "26 Dec", "2026-12-27")]


# --- the constellation's score: its health × the dependability of its satellites in use (the founder, 25 Dec) ---

def _depends(*figures, **more):
    return [_sat("in service", dependability=figure, **more) for figure in figures]


def test_navics_score_is_its_health_times_every_dependability_of_those_in_use():
    """25 Dec: health 50 here; 72%, 90% and 100% make 64.8%, and one of the four has no data. Rounded once, at the end."""
    silent = [_sat("unknown", broadcast="silent", dependability=10.0)] * 3 + [_sat("not usable", dependability=10.0)]
    measured = system_summary._measures(_depends(72.0, 90.0, 100.0, None) + silent, "NavIC")
    assert measured["score"] == 32 and round(measured["health"], 1) == 50.0   # the silent only through the share
    product, known, of = measured["dependability"]
    assert (round(product, 1), known, of) == (64.8, 3, 4)
    words = three_measures.score_words({"name": "NavIC", **measured})
    assert words == "Health 50.0 × dependability 64.8% = 32. Dependability is not known for 1 of the 4 in use."


def test_one_switched_off_counts_through_the_share_alone_or_galileo_would_read_0():
    """Its dependability is 0 (the founder, 25 Dec). In the product, one of them would make the whole constellation 0."""
    measured = system_summary._measures(_depends(*[100.0] * 27) + [_sat("not usable", dependability=0.0)] * 5, "Galileo")
    assert (measured["score"], measured["dependability"]) == (84, (100.0, 27, 27))


def test_the_constellations_extremes():
    score = lambda *figures: system_summary._measures(_depends(*figures), "Galileo")["score"]
    assert (score(100.0, 100.0), score(0.0, 100.0), score(100.0, 50.0), score(None, None)) == (100, 0, 50, 100)
    # none in use: health is 0 and there is nothing to depend on, so nothing is multiplied and nothing filled in
    none = system_summary._measures([_sat("not usable", dependability=70.0)], "Galileo")
    assert (none["score"], none["dependability"]) == (0, (None, 0, 0))
    assert "dependability has no data" in three_measures.score_words({"name": "Galileo", **system_summary._measures(_depends(None), "Galileo")})


def test_figures_are_multiplied_before_any_is_rounded():
    """24 satellites at 99.96% print as 100.0% each; together they keep 99.04%."""
    assert round(system_summary._measures(_depends(*[99.96] * 24), "GLONASS")["dependability"][0], 2) == 99.04


def test_a_system_of_two_parts_multiplies_every_satellites_once():
    whole = system_summary.whole("BeiDou-3", [_part("BeiDou-3", _depends(80.0)), _part("BeiDou-3 MEO", _depends(50.0, 100.0))])
    assert whole["score"] == 40 and whole["dependability"][1:] == (3, 3)


def test_the_opened_scores_all_add_up_to_the_one_number():
    from ui import nutshell_health
    from views import home
    measured = {"name": "Galileo", "burn_record": None, **system_summary._measures(
        _depends(50.0, 100.0) + [_sat("not usable")] * 2, "Galileo")}
    assert measured["score"] == 25
    html = three_measures.score_sum(measured)
    assert sum(map(int, re.findall(r'\+<b class="num">(\d+)</b>', html))) == 25 and "× 0.50" in html
    assert round(100 - sum(lost for _, lost in nutshell_health.losses(measured))) == 25
    assert nutshell_health.one_more(measured, "orbit")["score"] == 25
    assert three_measures.score_words(measured) in unescape(html) and three_measures.score_words(measured) in unescape(home._how_scored(measured, 0))


def test_a_silent_satellite_with_a_high_number_counts_healthy_nowhere(monkeypatch):
    """Its number no longer says it is silent, so every count must read the status."""
    from ui import nutshell_health, palette
    from views import home
    good = {"group": "A", "score": 95.0, "state": palette.SLOT_IN, "parts": {}, "test": False}
    sats = [{**good, **_sat("in service"), "name": "W", "ok": True}] + [
        {**good, **_sat(status, broadcast=said), "name": name, "ok": False}
        for name, status, said in (("S", "unknown", "silent"), ("U", "not usable", "bad"))]
    whole = {**_part("Galileo", sats), "almanac_line": "", "unknown": 0, "healthy": 1, "total": 3}
    assert {k: [s["name"] for s in v] for k, v in home._bar_buckets({"Galileo": whole})[0].items() if v} == {
        "ok": ["W"], "silent": ["S"], "no": ["U"]}
    funnel = nutshell_health.funnel(whole, {"set_aside": [], "moving": {}})
    assert funnel.count("health 95.0: healthy") == 1
