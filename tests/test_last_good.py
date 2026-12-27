"""A published file that cannot be read now never replaces the copy that could (data/last_good.py), and nothing is
scored without the daily check. On 25 Dec 2026 one refused download of orbit_gap.json moved five of the six scores."""
import json
import threading
from html import unescape

import pytest
import requests
import streamlit as st
from streamlit.testing.v1 import AppTest

from data import last_good
from scripts import home_snapshot
from ui import data, nutshell_geometry, nutshell_settings, scores, system_summary
from ui.components import world_view

CHECK_MISSING = scores.MISSING_SAYS.format(inputs="the daily check of the satellites' broadcast messages")
COVERAGE = "GPS-2026-12-25.json"
# the real readers: tests/conftest.py puts stand-ins in their place for every test
READS = {"orbit_gap": (data._published_gap, data.ORBIT_GAP_URL, 1200),
         "fitted_orbits": (data.fitted_orbits, data.FITTED_URL, 3600),
         "fit_accuracy": (data.fit_accuracy, data.FIT_ACCURACY_URL, 3600),
         "signals_heard": (data.signals_heard, data.SIGNALS_URL, 3600),
         "coverage": (lambda: nutshell_geometry.read(COVERAGE), nutshell_settings.COVERAGE_URL.format(file=COVERAGE), 600)}


class GitHub:
    """Answers requests.get for one address: a payload, a status code, or "down" (no answer)."""
    def __init__(self, monkeypatch):
        self.says, self.asked, self.clock, self.gate = {"day": "2026-12-22"}, 0, 1e6, None
        monkeypatch.setattr(requests, "get", self.get)
        monkeypatch.setattr(last_good, "monotonic", lambda: self.clock)

    def get(self, url, timeout, **_):
        self.asked, self.url = self.asked + 1, url
        if self.gate:
            self.gate.wait(5)
        if self.says == "down":
            raise requests.Timeout("down")
        reply = requests.Response()
        reply.status_code = self.says if isinstance(self.says, int) else 200
        reply._content = b"404: Not Found" if isinstance(self.says, int) else \
            self.says if isinstance(self.says, bytes) else json.dumps(self.says).encode()
        return reply

    def later(self, seconds):
        self.clock += seconds
        st.cache_data.clear()


@pytest.fixture
def github(monkeypatch):
    last_good.clear()
    yield GitHub(monkeypatch)
    last_good.clear()


@pytest.fixture(params=READS)
def published(request, github):
    read, url, every = READS[request.param]
    return github, read, url, every


def behind():
    """Wait for the downloads running behind the page."""
    for thread in threading.enumerate():
        if thread.name == "last-good":
            thread.join(5)


@pytest.mark.parametrize("bad", ["down", 500, 429, b"<html>busy</html>", b'{"day": ', {}, []])
def test_a_failed_read_keeps_the_last_good_copy(published, bad):
    github, read, url, every = published
    assert read() == {"day": "2026-12-22"} and github.url == url
    github.says = bad
    github.later(every + 1)
    assert read() == {"day": "2026-12-22"}


def test_a_failure_is_tried_again_after_a_minute_behind_the_page(published):
    github, read, _, every = published
    read()
    github.says = "down"
    github.later(every + 1)
    read()
    assert github.asked == 2
    read()
    assert github.asked == 2   # not again at every view
    github.says, github.gate = {"day": "2026-12-23"}, threading.Event()
    github.later(last_good.RETRY + 1)
    assert read() == {"day": "2026-12-22"}   # served at once, while the download still waits
    github.gate.set()
    behind()
    assert read() == {"day": "2026-12-23"} and github.asked == 3


def test_a_copy_is_read_again_when_due_and_not_before(published):
    github, read, _, every = published
    read()
    github.says = {"day": "2026-12-23"}
    github.later(0)
    assert last_good.read(github.url, every) == {"day": "2026-12-22"} and github.asked == 1
    github.later(every)
    assert read() == {"day": "2026-12-23"} and github.asked == 2


def test_what_a_page_changes_in_its_copy_reaches_no_other(published):
    github, read, *_ = published
    read()["day"] = "changed"
    assert read() == {"day": "2026-12-22"}


def test_with_no_copy_to_keep_there_is_no_data_and_it_is_asked_again_a_minute_on(published):
    github, read, *_ = published
    github.says = "down"
    assert not read() and not read() and github.asked == 1
    github.says = {"day": "2026-12-22"}
    github.later(last_good.RETRY + 1)
    read()   # asks behind the page
    behind()
    assert read() == {"day": "2026-12-22"} and github.asked == 2


def test_a_day_file_not_made_yet_is_an_answer_not_a_failure(github):
    github.says = 404
    read = READS["coverage"][0]
    assert read() is None
    github.later(last_good.RETRY + 1)
    assert last_good.read(github.url, 600, may_be_missing=True) is None and github.asked == 1   # not asked every minute
    github.says = {"day": "2026-12-25"}
    github.later(600)
    assert read() == {"day": "2026-12-25"}
    github.says = 404   # taken down since: the copy goes too
    github.later(601)
    assert read() is None


def test_files_named_by_day_do_not_pile_up(github):
    for day in (22, 23, 24, 25):
        nutshell_geometry.read(f"GPS-2026-12-{day}.json")
        READS["orbit_gap"][0]()
        github.later(86_401)
    assert len(last_good._kept) <= 3


# ---- the scores

def test_without_the_daily_check_nothing_is_scored(monkeypatch):
    monkeypatch.setattr(data, "orbit_gap", lambda: {})
    monkeypatch.setattr(system_summary, "summary", lambda *_: pytest.fail("scored without it"))
    with pytest.raises(ValueError, match="daily check of the satellites"):
        scores.summary("NavIC")


def test_the_home_job_writes_nothing_without_the_daily_check(monkeypatch, tmp_path):
    asked, waits, out = [], [], tmp_path / "home_snapshot.json"
    monkeypatch.setattr(home_snapshot.data, "refresh", lambda clicked: None)
    monkeypatch.setattr(home_snapshot.data, "orbit_gap", lambda: asked.append(1) or {})
    monkeypatch.setattr(home_snapshot.time, "sleep", waits.append)
    monkeypatch.setattr("sys.argv", ["home_snapshot.py", "--out", str(out)])
    with pytest.raises(SystemExit) as stopped:
        home_snapshot.main()
    assert "Nothing written" in str(stopped.value) and not out.exists()
    assert len(waits) == 2


def test_the_home_job_asks_again_before_it_gives_up(monkeypatch, github):
    answers = ["down", {"day": "2026-12-22", "satellites": []}]
    real = github.get
    monkeypatch.setattr(requests, "get", lambda *a, **k: (setattr(github, "says", answers.pop(0)), real(*a, **k))[1])
    monkeypatch.setattr(home_snapshot.data, "orbit_gap", data._published_gap)
    monkeypatch.setattr(home_snapshot.time, "sleep", lambda _: None)
    monkeypatch.setattr(home_snapshot.data, "refresh", lambda clicked: None)
    home_snapshot.read_inputs()   # it does not stop the job
    assert not answers


def test_the_home_job_keeps_what_it_has_read_while_it_asks_for_the_rest(monkeypatch, github):
    """The daily check answers at the first try and never again, the fitted orbits only at the second: both are held."""
    tries, real = [], github.get

    def get(url, **k):
        tries.append(url)
        github.says = {"day": "2026-12-24"} if (url, tries.count(url)) in ((data.ORBIT_GAP_URL, 1), (data.FITTED_URL, 2)) else "down"
        return real(url, **k)

    monkeypatch.setattr(requests, "get", get)
    monkeypatch.setattr(scores, "INPUTS", {name: lambda _, read=READS[name][0]: read() for name in ("orbit_gap", "fitted_orbits")})
    monkeypatch.setattr(home_snapshot.time, "sleep", lambda _: None)
    monkeypatch.setattr(home_snapshot.data, "refresh", lambda clicked: None)
    home_snapshot.read_inputs()   # it does not stop the job


def test_home_says_no_data_and_why_and_never_0_of_0(monkeypatch):
    monkeypatch.setattr(data, "orbit_gap", lambda: {})
    page = AppTest.from_file("views/home.py", default_timeout=60).run()
    shown = unescape(" ".join(block.proto.body for block in page.get("html")))
    assert not page.exception and "0 of 0" not in shown
    assert shown.count(CHECK_MISSING) == 1 and "are not affected" not in shown


def test_the_world_map_does_not_keep_a_failed_check_for_the_hour(monkeypatch):
    seen = []
    monkeypatch.setattr(world_view, "world_view", lambda entries, gap, now: seen.append(gap))
    monkeypatch.setattr(data, "load", lambda *_: (_ for _ in ()).throw(ValueError("not needed here")))
    for gap in ({}, {"satellites": []}):
        monkeypatch.setattr(data, "orbit_gap", lambda gap=gap: gap)
        page = AppTest.from_file("views/world_map.py", default_timeout=60).run()
        assert not page.exception
    assert seen == [{}, {"satellites": []}]


def test_a_system_of_several_parts_says_no_data_and_never_0_of_0(monkeypatch):
    monkeypatch.setattr(data, "orbit_gap", lambda: {})
    page = AppTest.from_file("dashboard.py", default_timeout=60)
    page.session_state["scope"], page.session_state["page"] = "BeiDou-3", "Overview"
    page.run()
    shown = unescape(" ".join(block.proto.body for block in page.get("html")))
    assert not page.exception and "0 of 0" not in shown and CHECK_MISSING in shown


def test_a_check_that_arrives_while_home_counts_waits_for_the_next_view(monkeypatch):
    """Half the constellations scored and half not would make the headline's count a partial one."""
    asked = []
    monkeypatch.setattr(data, "orbit_gap", lambda: asked.append(1) or ({} if len(asked) == 1 else {"satellites": []}))
    page = AppTest.from_file("views/home.py", default_timeout=60).run()
    shown = unescape(" ".join(block.proto.body for block in page.get("html")))
    assert not page.exception and shown.count(CHECK_MISSING) == 1 and "/ 100" not in shown
