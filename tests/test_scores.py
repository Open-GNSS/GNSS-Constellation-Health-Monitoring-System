"""One source of every score: Home and each constellation's own Overview can never show different numbers.

5 Dec 2026: Home said NavIC 75 while NavIC's Overview said 82. Home read a copy the scheduled job had counted hours
earlier, on older code, and Overview counted live with the reader's own limits. Now both take the score from
ui/scores.py summary(), and nothing else may make one."""
import subprocess

from ui import scores


def test_nothing_but_ui_scores_makes_a_score():
    """No page or helper calls ui.system_summary.summary itself: every score comes through ui/scores.py."""
    calls = subprocess.run(["git", "grep", "-n", "-E", r"(system_summary\.summary|from ui\.system_summary import[^\n]*\bsummary\b)",
                            "--", "views", "ui", "console", "dashboard.py", "admin.py"],
                           capture_output=True, text=True).stdout.splitlines()
    assert [line for line in calls if not line.startswith("ui/scores.py:")] == []


def test_the_readers_own_limits_reach_home_too():
    """The limits a reader moves in the settings panel count on Home as on the constellation's page: one key."""
    assert scores.frozen({"z_threshold": 4.0}) == (("z_threshold", 4.0),) and scores.frozen(None) == ()
