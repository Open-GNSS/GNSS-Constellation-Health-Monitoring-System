"""Every page shows the scores stored in the Almanac, as the job worked them out (ui/scores.py, ui/stored_scores.py)."""
import json
import re

import pytest

from almanac import settings, snapshot as almanac_snapshot
from ui import almanac_status, count_up, data, home_data, satellite_score, scores, shell, stored_scores, system_summary
from ui.systems import SYSTEMS

from test_almanac_scores import AT, as_stored, day  # noqa: F401 (day is a fixture)
from test_dashboard_shell import segmented_controls_rerun  # noqa: F401 (fixture)
from test_real_day import opened, words

STORED = scores.stored   # tests/conftest.py puts another in its place
TIME = " · Scores as of 09:20 UTC"
PARTS = [part for parts in SYSTEMS.values() for part in parts]


@pytest.fixture
def almanac(day, monkeypatch):
    """publish(rows): what the Almanac holds from now on, besides the saved day's own decisions. First, that day's scores."""
    snapshot, counted = day
    monkeypatch.setattr(scores, "stored", STORED)

    def publish(rows, more=(), **changed):
        held = {**snapshot, "version": snapshot["version"] + 2, **changed,
                "decisions": [*snapshot["decisions"], *more, *rows.values()]}
        reading = {"snapshot": held, "live": True, "error": None, "empty": False, "age_seconds": 60}
        monkeypatch.setattr(almanac_snapshot, "read_for_page", lambda now=None: reading)
        return held

    publish.counted, publish.snapshot = counted, snapshot
    publish(as_stored(counted))
    return publish


def moved(rows, svn, value):
    """The rows with another score for one satellite's constellation, as a later run would store them."""
    row = json.loads(rows[svn]["evidence"])
    row["parts"]["NavIC"]["score"] = value
    row["made"]["at"] = "2026-12-25T11:20:00Z"
    return {**rows, svn: {**rows[svn], "evidence": json.dumps(row)}}


@pytest.mark.parametrize("page, scope", [(shell.HOME, "NavIC"), *(("Overview", part) for part in PARTS)])
def test_a_page_is_the_same_from_the_stored_scores_as_worked_out(almanac, monkeypatch, page, scope):
    """The whole page, not only its scores: every word and figure, but for the time the scores are of."""
    stored = opened(page, scope=scope).get("html")
    monkeypatch.setattr(scores, "stored", scores.work_out)
    monkeypatch.setattr(count_up, "SEEN_WAIT", 0)   # as on a busy machine
    worked_out = opened(page, scope=scope).get("html")
    # but for the numbers that tie an element to its label: a page drawn twice has others each time; and for the mark of a
    # figure that arrived late (ui/count_up.py), which is about how busy the machine was
    stored, worked_out = ([re.sub(r"nut_flip_\d+|tt-[0-9a-f]{10}| data-waited", "", part.proto.body) for part in parts] for parts in (stored, worked_out))
    assert sum(TIME in part for part in stored) == (2 if scope.startswith("BeiDou") and page != shell.HOME else 1)
    assert [part.replace(TIME, "") for part in stored] == worked_out


def test_compare_is_the_same_too(almanac, monkeypatch):
    from test_score_inputs import compare
    picks = {"NavIC": ["IRNSS-1B", "IRNSS-1C"], "Galileo": ["GSAT0210", "GSAT0101"]}
    stored = compare(picks)
    monkeypatch.setattr(scores, "stored", scores.work_out)
    assert stored == compare(picks) and any("tiles cmp" in part for part in stored)


def test_no_page_works_a_score_out_at_the_usual_limits(almanac, monkeypatch):
    monkeypatch.setattr(system_summary, "summary", lambda *_: pytest.fail("worked out"))
    for page in (shell.HOME, "Overview"):
        opened(page, scope="NavIC")


def test_what_a_row_must_hold_is_what_a_page_reads(almanac):
    """Something new in a summary is added to PART, SAT or READING: the rows stored before it are then not shown."""
    for name in PARTS:
        part = scores.work_out(name)
        assert part.keys() - stored_scores.IN_SATELLITES == stored_scores.PART
        assert {frozenset(sat.keys() - {"operating", "unjudged"}) for sat in part["sats"]} == {frozenset(stored_scores.SAT)}
        assert {frozenset(read.keys() - {"likely"}) for read in part["readings"].values()} == {frozenset(stored_scores.READING)}


def test_a_readers_own_limits_and_own_orbits_are_worked_out_for_that_reader_alone(almanac, monkeypatch):
    asked, summary = [], system_summary.summary
    monkeypatch.setattr(system_summary, "summary", lambda name, *rest: asked.append(name) or summary(name, *rest))
    usual = scores.summary("NavIC")
    assert asked == [] and usual["scored_at"] == AT
    assert "scored_at" not in scores.summary("NavIC", {"drift_tolerance_gso": 0.2}) and asked == ["NavIC"]
    norad = data.SATELLITES["NavIC"]["IRNSS-1B"]
    monkeypatch.setattr(data, "_own_rows", lambda: {norad: [dict(data.celestrak.state["rows"][norad][0])]})
    assert "scored_at" not in scores.summary("NavIC")
    assert "scored_at" not in scores.summary("NavIC", {"drift_tolerance_gso": 0.2})
    assert asked == ["NavIC"] * 3   # the last one again: what was kept for the same limits held no orbits of this reader
    monkeypatch.setattr(data, "_own_rows", dict)
    assert scores.summary("NavIC") == usual and asked == ["NavIC"] * 3


def test_a_new_rule_can_be_looked_at_before_a_score_by_it_is_stored(almanac, monkeypatch):
    monkeypatch.setattr(satellite_score, "RULE", "the next one")
    with pytest.raises(scores.NotStored):
        scores.summary("NavIC")
    monkeypatch.setenv("WORK_OUT_SCORES", "1")
    assert scores.summary("NavIC")["score"] is not None


def without(rows, svn, change):
    row = json.loads(rows[svn]["evidence"])
    change(row)
    return {**rows, svn: {**rows[svn], "evidence": json.dumps(row)}}


UNREADABLE = {
    "none stored": lambda rows: {},
    "another rule": lambda rows: {entity: {**row, "rule_version": "health-x-dependability-2"} for entity, row in rows.items()},
    "one satellite by another rule": lambda rows: {**rows, "I003": {**rows["I003"], "rule_version": "0"}},
    "one satellite without a row": lambda rows: {entity: row for entity, row in rows.items() if entity != "I003"},
    "without a figure a page reads": lambda rows: without(rows, "I", lambda row: row["parts"]["NavIC"].pop("kept_score")),
    "a satellite without one": lambda rows: without(rows, "I003", lambda row: row["reading"].pop("why")),
    "a satellite now followed is not in it": lambda rows: without(
        rows, "I", lambda row: row["made_from"]["NavIC"]["orbits"].pop("IRNSS-1C")),
    "without the time it was made": lambda rows: without(rows, "I", lambda row: row["made"].pop("at")),
    "without the decision it was made from": lambda rows: without(rows, "I", lambda row: row["made_from"]["NavIC"].pop("decision")),
    "without the time of the status it used": lambda rows: without(rows, "I", lambda row: row["made"].pop("as_of", None)),
    "a satellite without its operating status": lambda rows: without(rows, "I003", lambda row: row.pop("operating")),
    "not JSON": lambda rows: {**rows, "I": {**rows["I"], "evidence": "{"}},
}


@pytest.mark.parametrize("why", UNREADABLE)
def test_a_row_this_version_cannot_show_leaves_the_last_one_shown_or_no_data(almanac, monkeypatch, why):
    """Never a count of its own in the place of a stored one, and the other constellations are not touched."""
    monkeypatch.setattr(system_summary, "summary", lambda *_: pytest.fail("worked out"))
    rows = as_stored(almanac.counted)
    almanac(UNREADABLE[why](rows))
    with pytest.raises(scores.NotStored, match="The score of NavIC is not worked out yet") as error:   # a process that has shown none
        scores.summary("NavIC")
    assert not error.value.every
    almanac(rows)
    shown = scores.summary("NavIC")
    almanac(UNREADABLE[why](moved(rows, "I", 11)))
    assert scores.summary("NavIC") == shown and shown["scored_at"] == AT
    almanac(moved(rows, "I", 11))
    assert scores.summary("NavIC")["score"] == 11 and scores.summary("NavIC")["scored_at"] == "2026-12-25T11:20:00Z"


def test_home_says_which_constellation_has_no_stored_score_and_shows_the_others(almanac):
    almanac(UNREADABLE["one satellite without a row"](as_stored(almanac.counted)))
    home = words(opened(shell.HOME))
    assert "NavIC No data. The score of NavIC is not worked out yet. Reload the page in a few minutes." in home
    assert sum(" / 100 " in text for text in home) == 5


def test_a_constellation_of_two_parts_is_shown_whole_or_not_at_all(almanac):
    """BeiDou-3: with one satellite's row missing in one part, Home drew a score of the other part alone."""
    rows, whole, part = as_stored(almanac.counted), *SYSTEMS["BeiDou-3"]
    svn = almanac_status.svns(part, almanac.snapshot)[next(iter(data.SATELLITES[part]))]
    almanac({entity: row for entity, row in rows.items() if entity != svn})
    for name in (whole, part):
        with pytest.raises(scores.NotStored):
            scores.summary(name)
    home = words(opened(shell.HOME))
    assert any(text.startswith("BeiDou-3 No data. The score of BeiDou-3 is not worked out yet.") for text in home)


def test_with_no_copy_of_the_almanac_there_is_no_score(almanac, monkeypatch):
    monkeypatch.setattr(almanac_snapshot, "read_for_page", lambda now=None: {"snapshot": None, "live": False, "error": "down"})
    with pytest.raises(scores.MissingInput, match="Not read yet: the satellites' operating status") as error:
        scores.summary("NavIC")
    assert error.value.every


def test_a_page_cannot_change_what_the_next_one_reads(almanac):
    first = scores.summary("NavIC")
    before = json.dumps(first, default=str)
    first["sats"][0]["confirm"] = True   # as Home does
    first["readings"]["IRNSS-1B"]["score"] = 1
    assert json.dumps(scores.summary("NavIC"), default=str) == before


def test_the_status_is_as_old_as_the_one_the_score_was_made_from(almanac):
    """The line moves with each status read that decided nothing new, as before. Once one did, these figures are older."""
    rows, as_of = as_stored(almanac.counted), {**almanac.snapshot["as_of"], "status": "2026-12-25T09:15:00Z", "decider": "2026-12-25T09:16:00Z"}
    almanac(rows, as_of=as_of)
    assert scores.summary("NavIC")["almanac_line"] == "Operating status as of 09:15 UTC"
    scored = scores.work_out("NavIC")["almanac_line"]
    newest = {"id": 10**9, "entity": "I003", "kind": "operating_status", "value": "in service"}
    then = almanac_status._age_line({"snapshot": almanac.snapshot, "live": True})
    almanac(rows, more=[newest], as_of=as_of)
    assert scores.summary("NavIC")["almanac_line"] == then != "Operating status as of 09:15 UTC" == scored
    assert scores.summary("Galileo")["almanac_line"] == "Operating status as of 09:15 UTC"   # no decision about its satellites


def test_the_time_shown_for_several_is_the_oldest_and_carries_its_date_the_day_after(almanac, real_day):
    rows = moved(as_stored(almanac.counted), "I", 29)
    almanac(rows)
    both = system_summary.whole("NavIC", [scores.summary("NavIC"), scores.summary("GPS")])
    assert both["scored_at"] == AT and almanac_status.times(both).endswith(TIME)
    with real_day.at(days=1):
        assert almanac_status.times(both).endswith(" · Scores as of 25 Dec 09:20 UTC")
    assert almanac_status.times({"almanac_line": "x"}) == "x"   # worked out for a reader: nothing stored to date


def test_only_the_job_and_the_one_place_that_decides_work_a_score_out():
    from pathlib import Path
    root = Path(__file__).resolve().parent.parent
    found = {str(path.relative_to(root)) for folder in ("ui", "views", "console", "scripts") for path in (root / folder).rglob("*.py")
             if re.search(r"scores\.(work_out|stored)\(|SCORE_KIND", path.read_text())}
    assert found == {"ui/stored_scores.py", "scripts/almanac_scores.py", "scripts/home_snapshot.py"}
