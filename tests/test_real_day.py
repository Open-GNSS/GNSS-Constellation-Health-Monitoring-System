"""The public scores on one saved real day (tests/real_day.py), when every file is read and when one is refused."""
import os
import re
import subprocess
import sys
import threading

import pytest
import streamlit as st
from streamlit.testing.v1 import AppTest

from real_day import OWN_REGISTRY
from test_dashboard_shell import ROOT, segmented_controls_rerun  # noqa: F401 (fixture)
from ui import data, scores, shell, system_summary
from ui.systems import SYSTEMS

# {constellation: (score, healthy, of, silent, no data)}. A change here changes what the public reads: say why in the
# pull request. The scores rest on made-up slot positions (tests/real_day.py), so they are not the ones the site showed.
SCORES = {"NavIC": (45, 1, 9, 3, 2), "QZSS": (63, 2, 6, 0, 0), "BeiDou-3": (88, 24, 40, 0, 3), "GPS": (94, 19, 32, 0, 0),
          "GLONASS": (82, 20, 29, 0, 2), "Galileo": (84, 27, 32, 0, 0)}


def counted():
    data.refresh()
    wholes = {system: system_summary.whole(system, [scores.summary(part) for part in parts])
              for system, parts in SYSTEMS.items()}
    return {system: tuple(whole[key] for key in ("score", "healthy", "total", "silent", "unknown"))
            for system, whole in wholes.items()}


def test_the_six_scores_of_the_day():
    """In a Python of its own, on that day's registry: a weekly registry proposal must not be stopped by a fixed answer
    (13 and 20 Dec), and the app reads some tables as it starts."""
    done = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", f"{__file__}::test_on_that_days_registry"],
                          cwd=ROOT, env={**os.environ, OWN_REGISTRY: "1"}, capture_output=True, text=True)
    assert done.returncode == 0 and "1 passed" in done.stdout, done.stdout[-3000:]


@pytest.mark.skipif(not os.environ.get(OWN_REGISTRY), reason="run by test_the_six_scores_of_the_day")
def test_on_that_days_registry(real_day):
    with real_day.at():
        assert counted() == SCORES
    assert not real_day.unknown


@pytest.mark.parametrize("source", ["orbits", "daily check", "fitted orbits", "coverage", "operating status"])
def test_a_file_refused_after_it_was_read_moves_no_score(real_day, source):
    """25 Dec: one refused download of the daily check moved five of the six scores (NavIC 45 to 61 on this day)."""
    with real_day.at():
        read = counted()
    before, running = real_day.asked[source], set(threading.enumerate())
    real_day.refused = {source}
    st.cache_data.clear()                 # with the clock, past the time every copy is kept without asking again
    with real_day.at(minutes=70):
        assert counted() == read
        for thread in set(threading.enumerate()) - running:   # a copy asked for again behind the page
            thread.join(10)
        assert counted() == read              # and now that the refusal has arrived
    assert real_day.asked[source] > before, "not asked for again, so nothing was refused"


def opened(page, **state):
    """`page` opened with `state` in the session."""
    at = AppTest.from_file(str(ROOT / "dashboard.py"), default_timeout=120)
    for key, value in state.items():
        at.session_state[key] = value
    if page != shell.HOME:
        at.switch_page(dict(shell.PAGES)[page])
    at.run()
    assert not at.exception, [error.value for error in at.exception]
    return at


def words(at):
    """What each piece of the page says, without the markup."""
    return [re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", part.proto.body)).strip() for part in at.get("html")]


def test_home_and_overview_show_the_scores_that_were_counted(real_day):
    with real_day.at():
        home, scored = words(opened(shell.HOME)), counted()
        for system, (score, healthy, total, *_) in scored.items():
            card = next(text for text in home if text.startswith(f"{system} ") and " in service, healthy" in text)
            assert f" {score} / 100 {healthy} of {total} " in card, card[:200]
            overview = " | ".join(words(opened("Overview", scope=SYSTEMS[system][0])))
            assert re.search(rf"\b{score} ?/100 score {healthy} of {total} |score {score} of 100 {healthy} of {total} ",
                             overview), system


def test_home_counts_with_the_limits_moved_on_a_constellations_page(real_day, monkeypatch):
    asked, summary = {}, scores.summary

    def note(part, params=None):
        asked.setdefault(page, {})[part] = params
        return summary(part, params)

    monkeypatch.setattr(scores, "summary", note)
    with real_day.at():
        page = "Overview"
        left = opened(page, scope="NavIC", th_drift_tolerance_gso_NavIC=0.2).session_state
        page = shell.HOME
        opened(page, scope="NavIC", params=left["params"])
    assert asked[shell.HOME]["NavIC"] == asked["Overview"]["NavIC"] == {"drift_tolerance_gso": 0.2}
