"""A published file that cannot be read now never replaces the copy that could (data/last_good.py), and nothing is
scored without the daily check. On 25 Dec 2026 one refused download of orbit_gap.json moved five of the six scores."""
import gzip
import hashlib
import json
import os
import threading
from html import unescape

import pytest
import requests
import streamlit as st
from streamlit.testing.v1 import AppTest

from data import last_good
from scripts import almanac_scores
from ui import data, nutshell_geometry, scores, system_summary
from ui.components import world_view

CHECK_MISSING = scores.MISSING_SAYS.format(inputs="the daily check of the satellites' broadcast messages")
COVERAGE = "GPS-2026-12-25"
# the real readers: tests/conftest.py puts stand-ins in their place for every test
READS = {"orbit_gap": (data._published_gap, ("orbit_gap", None), 1200),
         "fitted_orbits": (data.fitted_orbits, ("fitted_orbits", None), 3600),
         "fit_accuracy": (data.fit_accuracy, ("fit_accuracy", None), 3600),
         "signals_heard": (data.signals_heard, ("signals_heard", None), 3600),
         "coverage": (lambda: nutshell_geometry.read(COVERAGE), ("coverage-GPS", "2026-12-25"), 600)}


class Almanac:
    """Answers requests.get as the Almanac does, for one file whatever its name: `says` is what the file holds, a status
    code, or "down" (no answer). `asked` counts the looks at the list, `sent` the files handed out."""
    def __init__(self, monkeypatch):
        self.says, self.asked, self.sent, self.clock, self.gate = {"day": "2026-12-22"}, 0, [], 1e6, None
        self.slot, self.swapped, self.lost = ("orbit_gap", None), False, False
        monkeypatch.setattr(requests, "get", self.get)
        monkeypatch.setattr(last_good, "monotonic", lambda: self.clock)

    def file(self):
        return gzip.compress(self.says if isinstance(self.says, bytes) else json.dumps(self.says).encode(), mtime=0)

    def get(self, url, timeout, **_):
        listing = url == "https://almanac.opengnss.org/v1/files"
        self.asked += listing
        if self.gate:
            self.gate.wait(5)
        if self.says == "down":
            raise requests.Timeout("down")
        reply, (name, day) = requests.Response(), self.slot
        reply.status_code = self.says if isinstance(self.says, int) else 200
        sha256 = hashlib.sha256(self.file()).hexdigest()
        key = f"files/{name}/{day or 'current'}/{sha256}.json.gz"
        if listing:
            entries = [] if self.says == "gone" else [{"name": name, "day": day, "key": key, "sha256": sha256}]
            reply._content = json.dumps({"schema": "almanac-files/1", "files": entries}).encode()
        else:
            assert url == "https://almanac.opengnss.org/v1/" + key
            if self.lost:
                reply.status_code = 404
            self.sent.append(self.slot)
            reply._content = gzip.compress(b'{"day": "another file"}') if self.swapped else self.file()
        return reply

    def later(self, seconds):
        self.clock += seconds
        st.cache_data.clear()


@pytest.fixture
def almanac(monkeypatch):
    last_good.clear()
    yield Almanac(monkeypatch)
    last_good.clear()


@pytest.fixture(params=READS)
def published(request, almanac):
    read, almanac.slot, every = READS[request.param]
    return almanac, read, every


def behind():
    """Wait for the downloads running behind the page."""
    for thread in threading.enumerate():
        if thread.name == "last-good":
            thread.join(5)


@pytest.mark.parametrize("bad", ["down", 500, 429, b"<html>busy</html>", b'{"day": ', {}, []])
def test_a_failed_read_keeps_the_last_good_copy(published, bad):
    almanac, read, every = published
    assert read() == {"day": "2026-12-22"} and almanac.sent == [almanac.slot]
    almanac.says = bad
    almanac.later(every + 1)
    assert read() == {"day": "2026-12-22"}


def test_a_failure_is_tried_again_after_a_minute_behind_the_page(published):
    almanac, read, every = published
    read()
    almanac.says = "down"
    almanac.later(every + 1)
    read()
    assert almanac.asked == 2
    read()
    assert almanac.asked == 2   # not again at every view
    almanac.says, almanac.gate = {"day": "2026-12-23"}, threading.Event()
    almanac.later(last_good.RETRY + 1)
    assert read() == {"day": "2026-12-22"}   # served at once, while the download still waits
    almanac.gate.set()
    behind()
    assert read() == {"day": "2026-12-23"} and almanac.asked == 3


def test_a_copy_is_read_again_when_due_and_not_before(published):
    almanac, read, every = published
    read()
    almanac.says = {"day": "2026-12-23"}
    almanac.later(0)
    assert last_good.read(almanac.slot[0], every, almanac.slot[1]) == {"day": "2026-12-22"} and almanac.asked == 1
    almanac.later(every)
    assert read() == {"day": "2026-12-23"} and almanac.asked == 2


def test_what_a_page_changes_in_its_copy_reaches_no_other(published):
    almanac, read, _ = published
    read()["day"] = "changed"
    assert read() == {"day": "2026-12-22"}


def test_with_no_copy_to_keep_there_is_no_data_and_it_is_asked_again_a_minute_on(published):
    almanac, read, _ = published
    almanac.says = "down"
    assert not read() and not read() and almanac.asked == 1
    almanac.says = {"day": "2026-12-22"}
    almanac.later(last_good.RETRY + 1)
    read()   # asks behind the page
    behind()
    assert read() == {"day": "2026-12-22"} and almanac.asked == 2


def test_a_day_file_not_made_yet_is_an_answer_not_a_failure(almanac):
    read, almanac.slot, _ = READS["coverage"]
    almanac.says = "gone"
    assert read() is None
    almanac.later(last_good.RETRY + 1)
    assert read() is None and almanac.asked == 1   # not asked every minute
    almanac.says = {"day": "2026-12-25"}
    almanac.later(600)
    assert read() == {"day": "2026-12-25"}
    almanac.says = "gone"   # taken down since: the copy goes too
    almanac.later(601)
    assert read() is None


def test_a_file_without_a_day_that_the_list_has_lost_keeps_its_copy(almanac):
    read = READS["orbit_gap"][0]
    read()
    almanac.says = "gone"
    almanac.later(1201)
    assert read() == {"day": "2026-12-22"}


def test_files_named_by_day_do_not_pile_up(almanac):
    for day in (22, 23, 24, 25):
        nutshell_geometry.read(f"GPS-2026-12-{day}")
        READS["orbit_gap"][0]()
        almanac.later(86_401)
    assert len(last_good._kept) <= 3


# ---- the fingerprint, and the copy on disk

def on_disk():
    return sorted(path.name.rsplit(".", 3)[0] for path in last_good.FOLDER.glob("*"))


def test_bytes_that_are_not_the_lists_are_never_used_nor_kept(published):
    almanac, read, every = published
    almanac.swapped = True
    assert not read() and on_disk() == []
    almanac.swapped = False
    last_good.clear()
    assert read() == {"day": "2026-12-22"}
    almanac.says, almanac.swapped = {"day": "2026-12-23"}, True
    almanac.later(every + 1)
    assert read() == {"day": "2026-12-22"}


def test_a_file_the_list_names_and_the_almanac_lacks_leaves_the_last_copy_in_use(published):
    almanac, read, every = published
    read()
    almanac.says, almanac.lost = {"day": "2026-12-23"}, True
    almanac.later(every + 1)
    assert read() == {"day": "2026-12-22"}
    last_good.clear()   # a restart: from disk
    assert read() == {"day": "2026-12-22"}


def test_an_unchanged_file_is_not_sent_again_even_after_a_restart(published):
    almanac, read, every = published
    read()
    almanac.later(every + 1)
    read()
    last_good.clear()   # a process that has read nothing yet
    assert read() == {"day": "2026-12-22"} and almanac.sent == [almanac.slot] and almanac.asked == 3


def test_a_restart_while_the_almanac_is_down_shows_the_copy_on_disk_then_the_newer_file(published):
    almanac, read, _ = published
    read()
    last_good.clear()
    almanac.says = "down"
    assert read() == {"day": "2026-12-22"}
    almanac.says = {"day": "2026-12-23"}
    almanac.later(last_good.RETRY + 1)
    read()   # asks behind the page
    behind()
    assert read() == {"day": "2026-12-23"}


def test_a_replaced_file_leaves_the_disk_after_an_hour_and_not_before(published):
    """During a release two dashboards share the disk, and one may still hold the list from before the file changed: each
    deleting what its own list lacks could leave no copy at all."""
    almanac, read, every = published
    read()
    (last_good.FOLDER / f"{almanac.slot[0]}.current.left.json.1-1").write_text("a write that was cut short")
    almanac.says = {"day": "2026-12-23"}
    almanac.later(every + 1)
    assert read() == almanac.says and len(on_disk()) == 3
    for path in last_good.FOLDER.glob("*"):
        os.utime(path, (0, 0))
    almanac.says = {"day": "2026-12-24"}
    almanac.later(every + 1)
    assert read() == almanac.says and len(on_disk()) == 1


def test_a_file_that_is_current_again_is_the_copy_a_restart_takes(published):
    """A bad file put right by sending the one before it again: both are on disk, and the bad one was written last."""
    almanac, read, every = published
    good = read()
    for says in ({"day": "bad"}, good):
        for path in last_good.FOLDER.glob("*"):   # a minute passes: Linux gives two files written at once the same time
            os.utime(path, (path.stat().st_mtime - 60,) * 2)
        almanac.says = says
        almanac.later(every + 1)
        assert read() == says
    last_good.clear()
    almanac.says = "down"
    assert read() == good


def test_nothing_leaves_the_disk_while_no_list_is_held(almanac):
    """The list could not be read while a file was on its way: what it names is not known, so no copy may go."""
    almanac.slot = ("uere-GPS", "2026-12-24")
    last_good.unheld(*almanac.slot)
    for path in last_good.FOLDER.glob("*"):
        os.utime(path, (0, 0))
    almanac.slot, almanac.says = ("uere-GPS", "2026-12-25"), {"day": "2026-12-25"}
    almanac.later(last_good.LISTED_FOR)
    entry = last_good._entry(*almanac.slot)
    last_good._list.update(files=None, error="down")
    assert last_good._payload(entry) == almanac.says and len(on_disk()) == 2


def test_a_damaged_copy_on_disk_is_not_used(almanac):
    read = READS["orbit_gap"][0]
    read()
    next(last_good.FOLDER.glob("*")).write_bytes(b"half")
    last_good.clear()
    assert read() == {"day": "2026-12-22"} and len(almanac.sent) == 2
    next(last_good.FOLDER.glob("*")).write_bytes(b"half")
    last_good.clear()
    almanac.says = "down"
    assert not read()


def test_an_unwritable_disk_costs_only_the_copy_on_it(almanac, tmp_path, monkeypatch):
    (tmp_path / "taken").write_text("")
    monkeypatch.setattr(last_good, "FOLDER", tmp_path / "taken")
    assert READS["orbit_gap"][0]() == {"day": "2026-12-22"}


def test_while_the_almanac_is_down_a_page_waits_for_one_answer_not_for_one_per_file(almanac):
    almanac.says = "down"
    for read, *_ in READS.values():
        assert not read()
    assert almanac.asked == 1


def test_a_large_file_is_not_held_in_memory(almanac):
    """And its reader is told which copy it got, so an older one is not taken for the one now listed."""
    almanac.slot = ("uere-GPS", "2026-12-25")
    first = {"day": "2026-12-22"}, last_good.version(*almanac.slot)
    assert first[1] and last_good.unheld(*almanac.slot) == last_good.unheld(*almanac.slot) == first
    assert not last_good._kept and len(almanac.sent) == 1
    almanac.says = {"day": "2026-12-23"}
    almanac.later(last_good.LISTED_FOR)
    with pytest.MonkeyPatch.context() as broken:
        broken.setattr(last_good.files, "body", lambda entry: (_ for _ in ()).throw(last_good.files.FilesError("cut off")))
        assert last_good.version(*almanac.slot) != first[1] and last_good.unheld(*almanac.slot) == (first[0], None)
    assert last_good.unheld(*almanac.slot) == (almanac.says, last_good.version(*almanac.slot))
    almanac.says = "down"
    almanac.later(last_good.LISTED_FOR)
    assert last_good.unheld(*almanac.slot) == ({"day": "2026-12-23"}, None)
    almanac.says = "gone"
    almanac.later(last_good.LISTED_FOR)
    assert last_good.unheld(*almanac.slot) == (None, None)


# ---- the scores

def test_without_the_daily_check_nothing_is_scored(monkeypatch):
    monkeypatch.setattr(data, "orbit_gap", lambda: {})
    monkeypatch.setattr(system_summary, "summary", lambda *_: pytest.fail("scored without it"))
    with pytest.raises(ValueError, match="daily check of the satellites"):
        scores.summary("NavIC")


def test_the_scores_job_writes_nothing_without_the_daily_check(monkeypatch, tmp_path):
    asked, waits, out = [], [], tmp_path / "outbox"
    monkeypatch.setattr(almanac_scores.data, "refresh", lambda clicked: None)
    monkeypatch.setattr(almanac_scores.data, "orbit_gap", lambda: asked.append(1) or {})
    monkeypatch.setattr(almanac_scores.time, "sleep", waits.append)
    with pytest.raises(SystemExit) as stopped:
        almanac_scores.main(["--outbox", str(out), "--dry-run"])
    assert "Nothing written" in str(stopped.value) and not out.exists()
    assert len(waits) == 2


def test_the_scores_job_asks_again_before_it_gives_up(monkeypatch, almanac):
    almanac.says = "down"
    monkeypatch.setattr(almanac_scores.data, "orbit_gap", data._published_gap)
    monkeypatch.setattr(almanac_scores.time, "sleep", lambda _: setattr(almanac, "says", {"day": "2026-12-22", "satellites": []}))
    monkeypatch.setattr(almanac_scores.data, "refresh", lambda clicked: None)
    almanac_scores.read_inputs()   # it does not stop the job
    assert almanac.asked == 2


def test_the_scores_job_keeps_what_it_has_read_while_it_asks_for_the_rest(monkeypatch, almanac):
    """The daily check answers at the first try and never again, the fitted orbits only at the second: both are held."""
    def wait(_):
        almanac.slot = ("fitted_orbits", None)   # the list now has this one alone
    monkeypatch.setattr(scores, "INPUTS", {name: lambda _, read=READS[name][0]: read() for name in ("orbit_gap", "fitted_orbits")})
    monkeypatch.setattr(almanac_scores.time, "sleep", wait)
    monkeypatch.setattr(almanac_scores.data, "refresh", lambda clicked: None)
    almanac_scores.read_inputs()   # it does not stop the job


def test_the_scores_job_asks_for_the_broadcast_health_again_too(monkeypatch):
    asked = []
    monkeypatch.setattr(almanac_scores.time, "sleep", lambda _: None)
    monkeypatch.setattr(almanac_scores.data, "refresh", lambda clicked: None)
    monkeypatch.setattr(almanac_scores.broadcast_live, "ask_again", lambda: asked.append(1))
    monkeypatch.setattr(scores, "INPUTS", {"which satellites are silent": lambda _: bool(asked)})
    almanac_scores.read_inputs()   # it does not stop the job
    assert asked == [1]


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


@pytest.mark.usefixtures("history_day")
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
