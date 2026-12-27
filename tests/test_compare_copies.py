"""server/compare_copies.py: what speaks against a new copy of the dashboard."""
import re
import subprocess
import sys
from pathlib import Path

from server import compare_copies
from tests.test_open_pages import DONE, PAGES, _card, _message, _open

SCRIPT = Path(compare_copies.__file__)
HOME = "OK: home 2.4 s\nSCORE: 84, 27 of 31 healthy, GPS\nSCORE: 70.5, 20 of 24 healthy, BeiDou-3 MEO\n"


def test_a_score_that_moves_five_points_speaks_against_the_new_copy():
    assert compare_copies.scores(HOME.replace("84,", "80,"), HOME) == ""
    assert compare_copies.scores(HOME.replace("84,", "79,"), HOME) == "GPS from 84 to 79"
    assert compare_copies.scores(HOME.replace("70.5,", "80,"), HOME) == "BeiDou-3 MEO from 70.5 to 80"   # up counts too


def test_more_than_fifteen_satellites_that_change_speak_against_it():
    assert compare_copies.scores(HOME.replace("27 of", "17 of").replace("20 of", "15 of"), HOME) == ""   # 15 together
    assert compare_copies.scores(HOME.replace("27 of", "16 of").replace("20 of", "15 of"), HOME) == (
        "16 more or fewer satellites are healthy")


def test_what_only_one_copy_scores_is_not_compared():
    assert compare_copies.scores(HOME, "OK: home 2.4 s\n") == ""   # the version before this check prints no scores
    assert compare_copies.scores("OK: home 2.4 s\n", HOME) == ""   # open_pages.py --beside says which score is lost


def test_a_slow_page_counts_only_if_the_version_before_draws_it_much_faster():
    new = "OK: home 1.0 s\nOK: news 24.0 s\nOK: overview?c=BeiDou-3+MEO 10.0 s\n"
    assert compare_copies.signs(new) == [("news", "news took 24.0 s")]
    assert compare_copies.signs(new, "OK: news 11.9 s\n") == [("news", "news took 24.0 s, 11.9 s in the version before")]
    assert compare_copies.signs(new, "OK: news 12.0 s\n") == []   # a slow source, not the version
    assert compare_copies.signs(new, "OK: home 1.0 s\n") == []   # a page the version before did not have


def test_a_page_counts_as_slow_by_the_faster_of_its_two_looks():
    """11 s and a minute later 13 s, with 6 s in the version before: only the second is more than twice as long."""
    assert compare_copies.signs("OK: news 13.0 s\n", "OK: news 6.0 s\n", "OK: news 11.0 s\n") == []
    assert compare_copies.signs("OK: news 13.0 s\n", "OK: news 6.0 s\n", "OK: news 12.5 s\n") == [
        ("news", "news took 12.5 s, 6 s in the version before")]
    assert compare_copies.signs("OK: news 13.0 s\n", "OK: news 6.0 s\n", "ERROR: news 0.1 s\n")[0][0] == "news"


def test_a_page_that_fails_counts_unless_that_very_page_fails_in_the_version_before():
    new = "OK: home 1.0 s\nERROR: library 0.2 s\n  - RuntimeError: broken\n"
    assert compare_copies.signs(new, "OK: home 1.0 s\nERROR: news 0.2 s\n  - other\nOK: library 1.0 s\n") == [
        ("library", "library: RuntimeError: broken")]
    assert compare_copies.signs(new, "OK: home 1.0 s\nERROR: library 0.2 s\n  - other\n") == []
    assert compare_copies.signs(new, "OK: home 1.0 s\nTOO SLOW: library was not drawn within 120 s\n") == []
    assert compare_copies.signs(new, "OK: home 1.0 s\n") == [("library", "library: RuntimeError: broken")]   # it has no such page
    # the page checker stops at a page that is not drawn: whether the ones after it fail there too is not known
    assert compare_copies.signs(new, "OK: home 1.0 s\nTOO SLOW: news was not drawn within 120 s\n") == []
    assert compare_copies.signs(new, "OK: home 1.0 s\nOK: library 1.0 s\nTOO SLOW: news was not drawn within 120 s\n") == [
        ("library", "library: RuntimeError: broken")]


def test_each_page_that_fails_is_named_with_its_error(capsys):
    """Read from what scripts/open_pages.py really prints: the updater counts a page only if it fails twice."""
    _open(lambda page: (PAGES, _message(error="broken"), DONE) if page == "news" else (PAGES, DONE))
    assert compare_copies.signs(capsys.readouterr().out) == [("news", "news: RuntimeError: broken")]
    _open(lambda page: (PAGES, DONE) if page != "news" else (), page_timeout=0.3)
    assert compare_copies.signs(capsys.readouterr().out) == [("news", "news: was not drawn within 0.3 s")]


def test_the_updater_reads_the_exit_code_and_the_reason(tmp_path):
    new, now = tmp_path / "new", tmp_path / "now"
    new.write_text(HOME.replace("84,", "10,"))
    now.write_text(HOME)
    said = subprocess.run([sys.executable, SCRIPT, "scores", new, now], capture_output=True, text=True)
    assert (said.returncode, said.stdout) == (1, "GPS from 84 to 10\n")
    new.write_text("OK: home 1.0 s\nERROR: news 0.2 s\n  - RuntimeError: broken\n  - another\nOK: library 11.0 s\n")
    said = subprocess.run([sys.executable, SCRIPT, "signs", new], capture_output=True, text=True)
    assert (said.returncode, said.stdout) == (0, "news\tnews: RuntimeError: broken\nlibrary\tlibrary took 11.0 s\n")


def test_it_reads_what_open_pages_prints_of_the_real_home(capsys):
    """The two sides of the format: scripts/open_pages.py of one version, server/compare_copies.py of another."""
    def printed(score):
        assert _open(lambda page: (PAGES, _card("GPS", score), _card("BeiDou-3 MEO", None), DONE), home_only=True)[0] == 0
        return capsys.readouterr().out

    before = printed(94)
    assert "\nSCORE: 94, 1 of 2 healthy, GPS\n" in before and "BeiDou" not in before
    assert compare_copies.scores(printed(80), before) == "GPS from 94 to 80"
    assert [name for name, _ in compare_copies._PAGE.findall(before)] == ["home"]


def test_only_a_new_name_of_the_score_rule_lets_other_scores_through(tmp_path):
    """server/update.sh does not compare the scores of two versions whose rule has another name. A new comment is not one."""
    root = SCRIPT.parent.parent
    function = re.search(r"^score_rule\(\) .*$", (root / "server/update.sh").read_text(), re.M)[0]
    rule = (root / "ui/satellite_score.py").read_text()
    name = re.search(r'^RULE = "([^"]+)"', rule, re.M)[1]

    def said(text):
        (tmp_path / "ui").mkdir(exist_ok=True)
        (tmp_path / "ui/satellite_score.py").write_text(text)
        return subprocess.run(["bash", "-c", f'{function}\nscore_rule "$1"', "-", tmp_path], capture_output=True, text=True, check=True).stdout

    assert said(rule) == name + "\n"
    assert said(rule.replace(f'"{name}"   #', f'"{name}"  # reworded:')) == name + "\n"
    assert said("no rule here\n") == ""
    updater = (root / "server/update.sh").read_text()
    assert '[ -n "$rule" ] && [ "$rule" != "$(score_rule "$live_release")" ]' in updater   # no name is no new name
