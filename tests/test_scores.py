"""One source of every score: Home and each constellation's own Overview can never show different numbers.

5 Dec 2026: Home said NavIC 75 while NavIC's Overview said 82. Home read a copy the scheduled job had counted hours
earlier, on older code, and Overview counted live with the reader's own limits. Now both take the score from
ui/scores.py summary(), and nothing else may make one."""
import subprocess

from ui import data, scores, system_summary


def test_nothing_but_ui_scores_makes_a_score():
    """No page or helper calls ui.system_summary.summary itself: every score comes through ui/scores.py."""
    calls = subprocess.run(["git", "grep", "-n", "-E", r"(system_summary\.summary|from ui\.system_summary import[^\n]*\bsummary\b)",
                            "--", "views", "ui", "console", "dashboard.py", "admin.py"],
                           capture_output=True, text=True).stdout.splitlines()
    assert [line for line in calls if not line.startswith("ui/scores.py:")] == []


def test_the_readers_own_limits_reach_home_too():
    """The limits a reader moves in the settings panel count on Home as on the constellation's page: one key."""
    assert scores.frozen({"z_threshold": 4.0}) == (("z_threshold", 4.0),) and scores.frozen(None) == ()


def _sat(operating_status, broadcast="ok"):
    return {"orbit": True, "station": True, "clock_steady": True, "care": True, "broadcast": broadcast,
            "operating_status": operating_status}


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


def test_a_kept_count_is_not_used_for_a_newer_status_fitted_orbits_or_coverage_file(monkeypatch):
    """The kept count belongs to the files it was made from: a newer one of any of the three counts again."""
    counted, held = [], {"version": 1, "checked": "08:42", "made": "25 Dec"}
    monkeypatch.setattr(scores.home_data, "keys", lambda gap: ("this hour", "these orbits", "this check"))
    monkeypatch.setattr(data, "load", lambda *_: {})
    monkeypatch.setattr(scores.almanac_snapshot, "read_for_page", lambda: {"snapshot": {"version": held["version"]}})
    monkeypatch.setattr(data, "fitted_orbits", lambda: {"checked": held["checked"], "satellites": []})
    monkeypatch.setattr(scores.satellite_score, "published_loss", lambda name: {"made": held["made"]})
    monkeypatch.setattr(system_summary, "summary", lambda *_: counted.append(tuple(held.values())) or {})
    for newer in ({}, {}, {"version": 2}, {"checked": "08:52"}, {"made": "26 Dec"}):
        held.update(newer)
        scores.summary("NavIC")
    assert counted == [(1, "08:42", "25 Dec"), (2, "08:42", "25 Dec"), (2, "08:52", "25 Dec"), (2, "08:52", "26 Dec")]
