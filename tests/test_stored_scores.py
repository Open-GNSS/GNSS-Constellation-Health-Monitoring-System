"""A page shows a stored score only while nothing contradicts it, and then it is the one it would have counted."""
import json
import logging
import subprocess
import sys
import threading
from copy import deepcopy
from datetime import datetime, timedelta, timezone

import pytest

from almanac import settings, snapshot as almanac_snapshot
from scripts import almanac_scores as script
from ui import data, home_data, satellite_score, scores, stored_scores
from ui.systems import SYSTEMS

PARTS = [name for names in SYSTEMS.values() for name in names]


@pytest.fixture
def held(real_day, monkeypatch):
    """The saved day with every score stored: {"snapshot": what a page reads, "rows": {entity: its evidence, to change}}."""
    with real_day.at():
        data.refresh()
        behind = stored_scores.count_behind
        monkeypatch.setattr(stored_scores, "count_behind", lambda *_: None)
        monkeypatch.setattr(stored_scores, "_WRONG", set())
        reading = almanac_snapshot.read_for_page()
        snapshot, now, counted = reading["snapshot"], datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), {}
        for system in SYSTEMS:
            counted.update(script.count(system, snapshot, now, "sha"))
        live = {name: (scores.counted(name), home_data.counted_step(name)) for name in PARTS}
        state = {"rows": {entity: deepcopy(row) for entity, (_, row) in counted.items()}, "live": live, "rule": satellite_score.RULE,
                 "more": [], "snapshot": snapshot, "behind": behind}

        def read(*_):
            first = max(row["id"] for row in snapshot["decisions"]) + 1
            stored = [{"id": first + n, "entity": entity, "kind": settings.SCORE_KIND, "value": "", "rule_version": state["rule"],
                       "evidence": row if isinstance(row, str) else json.dumps(row)} for n, (entity, row) in enumerate(state["rows"].items())]
            return {**reading, "snapshot": {**snapshot, "decisions": [*snapshot["decisions"], *state["more"], *stored]}}
        monkeypatch.setattr(almanac_snapshot, "read_for_page", read)
        yield state


def test_a_stored_score_is_the_counted_one_in_every_field(held):
    for name in PARTS:
        shown = stored_scores.held(name)
        assert shown is not None, name
        assert script._plain(shown[:2]) == script._plain(held["live"][name])


def test_home_and_overview_read_it_and_a_reader_with_own_limits_or_orbits_does_not(held, monkeypatch):
    held["rows"]["I"]["parts"]["NavIC"]["score"] = 1
    held["rows"]["I"]["parts"]["NavIC"]["next_step"] = ["", ["stored words", "ok", "25 Dec"]]
    assert scores.summary("NavIC")["score"] == 1 and home_data.next_step("NavIC")[1][0] == "stored words"
    limits = {"inclination_tolerance": 3.0}
    assert scores.summary("NavIC", limits)["score"] != 1 and home_data.next_step("NavIC", limits)[1][0] != "stored words"
    monkeypatch.setattr(data, "_own_rows", lambda: {39635: [{"EPOCH": "2026-12-25T01:00:00"}]})
    assert stored_scores.held("NavIC") is None


def _inputs(state):
    return state["rows"]["I"]["made_from"]["NavIC"]


NEWER_HERE = {
    "an orbit record": lambda state: _inputs(state)["orbits"].update({"NVS-01": "2026-12-20T00:00:00"}),
    "a decision on a satellite: its status, its risk, or what its operator says is in use": lambda state: state["more"].append(
        {**next(row for row in state["snapshot"]["decisions"] if row["entity"] == "I005" and row["kind"] == "operating_status"), "id": 10**6}),
    "a satellite's broadcast word": lambda state: _inputs(state)["broadcast"].update({"NVS-01": [1, False]}),
    "the orbit history": lambda state: _inputs(state).update(orbit_history="2026-01-01T00:00:00Z"),
    "the coverage file": lambda state: _inputs(state).update(coverage=["NavIC-2026-12-20", "2026-12-20T00:00:00Z"]),
    "the daily check": lambda state: _inputs(state).update(daily_check="2026-12-20T00:00:00Z"),
    "the fitted orbits": lambda state: _inputs(state).update(fitted_orbits="2026-12-20T00:00:00Z"),
    "a satellite followed since": lambda state: _inputs(state)["orbits"].pop("NVS-01"),
    "a limit or a weight, under the same rule": lambda state: _inputs(state).update(code="another"),
    "the rule": lambda state: state.update(rule="another"),
    "nothing, but seven hours have passed": lambda state: state["rows"]["I"]["made"].update(
        at=(datetime.now(timezone.utc) - timedelta(hours=7, minutes=1)).strftime("%Y-%m-%dT%H:%M:%SZ")),
    "the shape of a row": lambda state: state["rows"].update(I='{"made": 3}'),
    "a row that cannot be read": lambda state: state["rows"].update(I="{"),
    "a field of the summary, missing": lambda state: state["rows"]["I"]["parts"]["NavIC"].pop("checked"),
    "its next step, missing": lambda state: state["rows"]["I"]["parts"]["NavIC"].update(next_step=[]),
    "a satellite's own row, missing": lambda state: state["rows"].pop("I005"),
}


def test_a_satellite_whose_number_was_replaced_is_read_under_the_one_it_has_now(held):
    old = deepcopy(held["rows"]["I005"])
    old["reading"]["score"] = old["sat"]["score"] = 1
    held["rows"]["I999"] = old
    assert script._plain(stored_scores.held("NavIC")[:2]) == script._plain(held["live"]["NavIC"])


@pytest.mark.parametrize("what", NEWER_HERE)
def test_the_page_counts_when_the_stored_one_is_older_than_what_it_holds(held, what):
    assert stored_scores.held("NavIC") is not None
    NEWER_HERE[what](held)
    assert stored_scores.held("NavIC") is None
    assert scores.summary("NavIC")["score"] == held["live"]["NavIC"][0]["score"]
    assert stored_scores.held("QZSS") is not None or what == "the rule"   # the others keep theirs


def test_a_stored_score_is_not_shown_where_the_orbit_history_is_missing(held, monkeypatch):
    monkeypatch.setattr(stored_scores, "history_timestamp", lambda _: None)
    _inputs(held)["orbit_history"] = "2026-12-25T01:00:00Z"
    assert stored_scores.held("NavIC") is None


def test_a_page_that_holds_older_orbits_than_the_job_still_shows_the_stored_one(held):
    _inputs(held)["orbits"]["NVS-01"] = "2026-12-25T23:00:00"
    assert stored_scores.held("NavIC") is not None


def test_a_difference_from_the_count_behind_the_page_is_logged_once_for_each_change(held, monkeypatch, caplog):
    monkeypatch.setattr(stored_scores, "COUNT_AFTER_S", 0)
    summary, step = held["live"]["NavIC"]
    wrong = ({**summary, "score": 99}, step, 7)
    asked = []
    stored_scores._COUNTED.clear()
    with caplog.at_level(logging.INFO, "ui.stored_scores"):
        for key, shown in (("a", wrong), ("a", wrong), ("a", (summary, step, 8)), ("b", (summary, step, 8))):
            held["behind"]("NavIC", key, shown, lambda: asked.append(key) or (summary, step))
            for thread in [t for t in threading.enumerate() if t.name == "count-NavIC"]:
                thread.join()
    assert asked == ["a", "a", "b"]   # another stored row is compared too, though nothing the count depends on changed
    assert f"score 99 -> {summary['score']}" in caplog.messages[0] and caplog.records[0].levelno == logging.WARNING
    assert "the same" in caplog.messages[1] and caplog.records[1].levelno == logging.INFO


def test_visitors_at_once_start_one_real_count_and_it_matches(held, monkeypatch, caplog):
    """The count itself, on its own thread, as the server runs it: it must work there, once, and prepare the orbits."""
    monkeypatch.setattr(stored_scores, "COUNT_AFTER_S", 0.2)
    stored_scores._COUNTED.clear()
    ran, shown = [], (*held["live"]["NavIC"], 7)

    def count():
        ran.append(1)
        return scores.counted("NavIC"), home_data.counted_step("NavIC")
    with caplog.at_level(logging.INFO, "ui.stored_scores"):
        visitors = [threading.Thread(target=held["behind"], args=("NavIC", "key", shown, count)) for _ in range(8)]
        [visitor.start() for visitor in visitors], [visitor.join() for visitor in visitors]
        [thread.join() for thread in threading.enumerate() if thread.name == "count-NavIC"]
    assert ran == [1] and "NavIC, stored and counted: the same" in caplog.text


def test_a_page_stands_when_no_thread_can_be_started(monkeypatch):
    stored_scores._COUNTED.clear()
    monkeypatch.setattr(stored_scores.threading.Timer, "start", lambda _: (_ for _ in ()).throw(RuntimeError("can't start new thread")))
    stored_scores.count_behind("NavIC", "key", (None, None, 7), None)


def test_a_stored_row_the_count_behind_the_page_differs_from_is_not_shown_again(held, monkeypatch):
    """A satellite that settles as the hour turns: no input moved, and the stored row still calls it settling."""
    monkeypatch.setattr(stored_scores, "COUNT_AFTER_S", 0)
    monkeypatch.setattr(stored_scores, "count_behind", held["behind"])
    stored_scores._COUNTED.clear()
    held["rows"]["I"]["parts"]["NavIC"]["settling"] = {"NVS-03": "settling"}

    def view():
        settling = scores.summary("NavIC")["settling"]
        [thread.join() for thread in threading.enumerate() if thread.name == "count-NavIC"]
        return settling
    assert view() == {"NVS-03": "settling"}
    assert view() == held["live"]["NavIC"][0]["settling"] and home_data.next_step("NavIC") == held["live"]["NavIC"][1]
    stored_scores._WRONG.clear()   # the next row the job stores, under its own id, gets its own chance
    assert stored_scores.held("NavIC") is not None


@pytest.mark.parametrize("field, differs", [("burn_record", True), ("almanac_line", False)])
def test_every_field_is_compared_but_those_that_move_by_themselves(held, monkeypatch, field, differs):
    monkeypatch.setattr(stored_scores, "COUNT_AFTER_S", 0)
    stored_scores._COUNTED.clear()
    summary, step = held["live"]["NavIC"]
    assert field in summary
    held["behind"]("NavIC", "key", ({**summary, field: "another"}, step, 7), lambda: (summary, step))
    [thread.join() for thread in threading.enumerate() if thread.name == "count-NavIC"]
    assert (("NavIC", 7) in stored_scores._WRONG) is differs


def test_the_code_a_count_runs_is_all_in_what_a_stored_score_is_compared_by():
    """A module from a folder not in CODE could move a score while a stored one still passed as current."""
    listed = """import pathlib, sys
from ui import home_data, scores
root = pathlib.Path.cwd()
files = [pathlib.Path(module.__file__) for module in list(sys.modules.values()) if getattr(module, "__file__", None)]
print(*{file.relative_to(root).parts[0] for file in files if file.is_relative_to(root) and "site-packages" not in file.parts})"""
    ran = subprocess.run([sys.executable, "-c", listed], cwd=stored_scores.ROOT, capture_output=True, text=True, check=True)
    assert set(ran.stdout.split()) <= set(stored_scores.CODE)
