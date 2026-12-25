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


def test_a_score_kept_for_the_hour_is_counted_again_when_new_fitted_orbits_arrive(monkeypatch):
    counted = []
    monkeypatch.setattr(system_summary, "summary", lambda *_: counted.append(1) or {})
    for checked in ("2026-12-25T08:42:17Z", "2026-12-25T08:42:17Z", "2026-12-25T08:52:17Z"):
        monkeypatch.setattr(data, "fitted_orbits", lambda checked=checked: {"checked": checked, "satellites": []})
        scores.summary("NavIC", {})
    assert len(counted) == 2
