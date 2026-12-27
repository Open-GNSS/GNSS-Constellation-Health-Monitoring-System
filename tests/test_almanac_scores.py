"""The scores stored in the Almanac: the pages' own, stored when they change, and never read by a page."""
import json
import re
import subprocess
import sys
from copy import deepcopy
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace

import pandas as pd
import pytest

from almanac import settings, snapshot as almanac_snapshot
from data import orbit_history
from scripts import almanac_scores as script
from tests.test_almanac_scripts import api  # noqa: F401 (the offline API)
from ui import data, home_data, satellite_score, scores, stored_scores, system_summary
from ui.systems import SYSTEMS

ROOT = Path(__file__).resolve().parent.parent
AT = "2026-12-25T09:20:00Z"


@pytest.fixture
def day(real_day):
    """Everything counted on the saved day, and the snapshot it was counted from."""
    with real_day.at():
        data.refresh()
        snapshot = almanac_snapshot.read_for_page()["snapshot"]
        counted = {}
        for system in SYSTEMS:
            counted.update(script.count(system, snapshot, AT, "sha"))
        yield snapshot, counted


def as_stored(rows, version=satellite_score.RULE):
    """{entity: decision} as a snapshot publishes rows once they are stored."""
    return {entity: {"id": number, "entity": entity, "kind": settings.SCORE_KIND, "value": value, "rule": "score_1_engine",
                     "rule_version": version, "valid_from": AT, "evidence": json.dumps(evidence)}
            for number, (entity, (value, evidence)) in enumerate(rows.items(), 1)}


def test_what_is_stored_is_what_the_pages_show(day):
    """Every field of every satellite and part, not only the score: the rows give summary() back whole."""
    snapshot, counted = day
    evidence = {entity: row for entity, (_, row) in counted.items()}
    for system, names in SYSTEMS.items():
        parts = [scores.summary(name) for name in names]
        whole = system_summary.whole(system, parts)
        value, row = counted[system_summary.SIGNAL_PREFIX[names[0]]]
        assert value == str(whole["score"]) and row["healthy"] == whole["healthy"]
        assert set(row["made_from"]) == set(names)
        for name, part in zip(names, parts):
            own = {held["satellite"]: held for held in evidence.values() if held.get("part") == name}
            assert stored_scores.read_back(name, row, own) == script._plain({k: v for k, v in part.items() if k != "almanac_line"})
            assert row["parts"][name]["next_step"] == script._plain(home_data.next_step(name)) and row["parts"][name]["next_step"][1]
            assert row["made"]["as_of"] == snapshot["as_of"]
            shown = {held["satellite"]: now for now, held in counted.values() if held.get("part") == name}
            assert shown == {sat: "no data" if read["score"] is None else f"{read['score']:.1f}"
                             for sat, read in part["readings"].items()}


def test_only_what_changed_is_stored_again(day):
    _, counted = day
    stored = as_stored(counted)
    assert script.changed(counted, stored) == {}
    later = deepcopy(counted)
    for value, evidence in later.values():
        evidence["made"]["at"] = "2026-12-25T11:20:00Z"
    assert script.changed(later, stored) == {}   # counted later, and the same
    later["I003"][1]["made_from"]["orbit"] = "2026-12-25T10:00:00"
    assert script.changed(later, stored) == {}   # a new orbit record that moved nothing of the satellite
    later["I"][1]["made_from"]["NavIC"]["orbits"]["IRNSS-1C"] = "2026-12-25T10:00:00"
    assert set(script.changed(later, stored)) == {"I"}   # its constellation says how new its orbits are
    later["I003"] = ("12.0", later["I003"][1])
    later["I002"][1]["reading"]["dependability"] = 12.5   # the same score, for another reason
    assert set(script.changed(later, stored)) == {"I", "I002", "I003"}


def test_a_constellation_is_not_stored_when_the_almanac_was_read_again_meanwhile(day):
    snapshot, _ = day
    with pytest.raises(RuntimeError, match="read again"):
        script.count("NavIC", {**snapshot, "version": snapshot["version"] - 1}, AT, "sha")


def test_another_rule_version_stores_every_score_again(day):
    _, counted = day
    assert script.changed(counted, as_stored(counted, version="0")) == counted


def test_the_report_says_what_moved_and_what_is_newer(day):
    _, counted = day
    stored = as_stored(counted)
    later = deepcopy(counted)
    later["I003"] = ("12.0", later["I003"][1])
    later["I"] = ("11", later["I"][1])
    later["I"][1]["made_from"]["NavIC"]["daily_check"] = "2026-12-26T06:00:00Z"
    line = next(line for line in script.report(later, stored) if line.startswith("NavIC"))
    assert "-> 11;" in line and "IRNSS-1C" in line and "-> 12.0" in line and f"since {AT}: daily_check" in line
    assert all("satellites moved: none" in line for line in script.report(counted, stored))


def test_a_run_stores_decides_and_the_next_one_supersedes(api, tmp_path):
    rows = {"I": ("42", {"name": "NavIC"}), "I003": ("no data", {"satellite": "IRNSS-1C"})}
    script.write(tmp_path / "1", rows, {}, AT, "sha")
    (first, scored, _), (second, decided, _) = api.calls
    assert (first, second) == ("test-registry", "test-decider")
    assert scored["identity"]["sources"][0]["id"] == settings.SCORE_SOURCE
    assert {(row["entity"], row["value"], row["inputs"][0]["role"]) for row in decided["decisions"]} == \
           {("I", "42", "won"), ("I003", "no data", "won")}
    held = almanac_snapshot.current(api.snap, settings.SCORE_KIND)
    script.write(tmp_path / "2", {"I": ("41", {"name": "NavIC"})}, held, "2026-12-25T11:20:00Z", "sha")
    now = almanac_snapshot.current(api.snap, settings.SCORE_KIND)
    assert now["I"]["value"] == "41" and now["I"]["supersedes"] == held["I"]["id"] and now["I003"] == held["I003"]


def test_nothing_is_stored_when_the_almanac_cannot_be_read(monkeypatch, tmp_path):
    for engine in ("registry", "decider"):
        monkeypatch.setenv(settings.TOKEN_ENV[engine], "test")
    monkeypatch.setattr(script.home_snapshot, "read_inputs", lambda: None)
    monkeypatch.setattr(almanac_snapshot, "read", lambda force: {"snapshot": {"decisions": []}, "live": False, "error": "down"})
    with pytest.raises(SystemExit, match="could not be read"):
        script.main(["--outbox", str(tmp_path)])


def test_nothing_is_stored_while_a_status_waits_to_be_decided(monkeypatch, tmp_path, capsys):
    """Its decisions would date the status now, on every page, when the one shown is the last decided."""
    for engine in ("registry", "decider"):
        monkeypatch.setenv(settings.TOKEN_ENV[engine], "test")
    monkeypatch.setattr(script.home_snapshot, "read_inputs", lambda: None)
    monkeypatch.setattr(script.status_job, "_git", lambda *args: "sha")
    monkeypatch.setattr(script, "count", lambda *_: pytest.fail("counted"))
    held = {"decisions": [], "as_of": {"status": "2026-12-25T14:40:00Z", "decider": "2026-12-25T10:07:00Z"}}
    monkeypatch.setattr(almanac_snapshot, "read", lambda force: {"snapshot": held, "live": True, "error": None})
    script.main(["--outbox", str(tmp_path)])
    assert "14:40:00Z is not decided yet" in capsys.readouterr().out


def test_nothing_is_stored_when_a_status_was_read_during_the_count(monkeypatch, tmp_path, capsys):
    for engine in ("registry", "decider"):
        monkeypatch.setenv(settings.TOKEN_ENV[engine], "test")
    monkeypatch.setattr(script.home_snapshot, "read_inputs", lambda: None)
    monkeypatch.setattr(script.status_job, "_git", lambda *args: "sha")
    monkeypatch.setattr(script, "write", lambda *_: pytest.fail("stored"))
    monkeypatch.setattr(script, "count", lambda system, *_: {
        system_summary.SIGNAL_PREFIX[SYSTEMS[system][0]]: ("80", {"name": system, "made": {"at": AT}, "made_from": {}})})
    before = {"decisions": [], "as_of": {"status": "2026-12-25T10:05:00Z", "decider": "2026-12-25T10:07:00Z"}}
    after = {**before, "as_of": {**before["as_of"], "status": "2026-12-25T14:40:00Z"}}
    reads = iter([before, after])
    monkeypatch.setattr(almanac_snapshot, "read", lambda force: {"snapshot": next(reads), "live": True, "error": None})
    script.main(["--outbox", str(tmp_path)])
    assert "changed during the count" in capsys.readouterr().out


def test_one_constellation_that_cannot_be_scored_leaves_the_others_stored_and_fails_the_job(monkeypatch, tmp_path):
    for engine in ("registry", "decider"):
        monkeypatch.setenv(settings.TOKEN_ENV[engine], "test")
    monkeypatch.setattr(script.home_snapshot, "read_inputs", lambda: None)
    monkeypatch.setattr(script.status_job, "_git", lambda *args: "sha")
    monkeypatch.setattr(almanac_snapshot, "read", lambda force: {"snapshot": {"decisions": []}, "live": True, "error": None})

    def count(system, *_):
        if system == "GPS":
            raise scores.MissingInput(["the coverage worked out each day"])
        return {system_summary.SIGNAL_PREFIX[SYSTEMS[system][0]]: ("80", {"name": system, "made": {"at": AT}, "made_from": {}})}
    monkeypatch.setattr(script, "count", count)
    sent = []
    monkeypatch.setattr(script, "write", lambda outbox, rows, *_: sent.append(set(rows)) or {"snapshot": {}})
    with pytest.raises(SystemExit, match="GPS: MissingInput"):
        script.main(["--outbox", str(tmp_path)])
    assert sent == [{"C", "E", "I", "J", "R"}]


def test_storing_a_score_makes_no_page_count_again():
    before = {"version": 9, "as_of": {"status": AT}, "decisions": [{"id": 5, "kind": "risk"}]}
    after = {"version": 11, "as_of": {"status": AT}, "decisions": [*before["decisions"], {"id": 6, "kind": settings.SCORE_KIND}]}
    key = almanac_snapshot.besides_scores
    assert key(before) == key(after)
    assert key(before) != key({**after, "decisions": [*after["decisions"], {"id": 7, "kind": "operating_status"}]})
    assert key(before) != key({**after, "as_of": {"status": "2026-12-25T14:40:00Z"}}) and key(None)
    assert key(before) != key({**after, "satellites": [{"svn": "I003", "prn": "I03"}]})


def test_a_page_keeps_its_count_when_a_score_is_stored(day, monkeypatch):
    snapshot, _ = day
    counted, real = [], system_summary.summary
    monkeypatch.setattr(system_summary, "summary", lambda *args: counted.append(args[0]) or real(*args))
    newest = max(row["id"] for row in snapshot["decisions"])
    after = {**snapshot, "version": snapshot["version"] + 2,
             "decisions": [*snapshot["decisions"], {"id": newest + 1, "entity": "I", "kind": settings.SCORE_KIND, "value": "42"}]}
    held = {**almanac_snapshot.read_for_page(), "snapshot": after}
    monkeypatch.setattr(almanac_snapshot, "read_for_page", lambda *_: held)
    scores.summary("NavIC")
    assert counted == []
    after["decisions"].append({"id": newest + 2, "entity": "I003", "kind": settings.RISK_KIND, "value": "low"})
    scores.summary("NavIC")
    assert counted == ["NavIC"]


def test_no_page_reads_a_stored_score():
    readers = [path.name for folder in ("ui", "views", "console") for path in (ROOT / folder).rglob("*.py")
               if re.search(r"SCORE_KIND|almanac_scores|stored_scores\.|current\([^)]*[\"']score[\"']", path.read_text())]
    assert readers == ["stored_scores.py"]   # its own first lines name the job


def test_the_time_of_a_history_file_is_read_without_the_file(tmp_path, monkeypatch):
    monkeypatch.setattr(orbit_history, "HISTORY_DIR", tmp_path)
    assert orbit_history.history_timestamp("NavIC") is None
    orbit_history.save_orbit_history("NavIC", {"NVS-01": [{"EPOCH": "2026-12-25T00:00:00"}]}, "2026-01-01", "2026-12-25")
    assert orbit_history.history_timestamp("NavIC") == orbit_history.load_orbit_history("NavIC")["timestamp"]


def test_the_job_starts_after_every_job_that_writes_an_input():
    text = (ROOT / ".github" / "workflows" / "almanac-scores.yml").read_text()
    for file in ("archive.yml", "almanac-status.yml", "coverage-map.yml"):
        name = re.search(r"^name: (.+)$", (ROOT / ".github" / "workflows" / file).read_text(), re.M).group(1)
        assert f'"{name}"' in text
    archive = (ROOT / ".github" / "workflows" / "archive.yml").read_text()
    assert 'run-name: "Archive sources: ' in archive and "!startsWith(github.event.workflow_run.display_title, 'Archive sources:')" in text
    wait, write = re.search(r"\n  wait:\n(.+)\n  write:\n(.+)", text, re.S).groups()
    # in the group, a push could take the place of a run that waits, and read the file from before the one that started it
    assert "sleep 300" in wait and "concurrency:" not in wait and "sleep" not in write and "group: almanac-scores" in write
    assert "needs: wait" in write and "!cancelled()" in write and "needs.wait.result == 'success'" in write
    assert "workflow_run.name" not in text   # where run-name is set, that is the run's title, never the workflow's name
    assert "\nconcurrency:" not in text   # on the workflow, a run that is skipped would cancel the one that waits


@pytest.mark.parametrize("event, title, conclusion, waits, writes", [
    ("workflow_run", "Archive sources: orbital", "success", True, True), ("workflow_run", "Coverage map", "failure", True, True),
    ("workflow_run", "Archive sources: news", "success", False, False), ("workflow_run", "Coverage map", "cancelled", False, False),
    ("push", None, None, False, True), ("workflow_dispatch", None, None, False, True)])
def test_a_run_another_job_started_waits_before_it_counts_and_the_others_do_not(event, title, conclusion, waits, writes):
    text = (ROOT / ".github" / "workflows" / "almanac-scores.yml").read_text()
    started = SimpleNamespace(display_title=title, conclusion=conclusion)
    names = {"github": SimpleNamespace(repository="Open-GNSS/GNSS-Constellation-Health-Monitoring-System", event_name=event,
                                       event=SimpleNamespace(workflow_run=started)),
             "fromJSON": json.loads, "contains": lambda held, one: one in held, "startsWith": str.startswith,
             "endsWith": str.endswith, "cancelled": lambda: False}

    def runs(job):
        condition = re.search(rf"\n  {job}:\n.*?    if: >-\n(.+?)\n    \w", text, re.S).group(1)
        said = re.sub(r"!(?!=)", " not ", " ".join(condition.split()).replace("&&", "and").replace("||", "or"))
        return eval(said, names)
    assert runs("wait") is waits
    names["needs"] = SimpleNamespace(wait=SimpleNamespace(result="success" if waits else "skipped"))
    assert runs("write") is writes


def test_a_release_that_changes_the_code_of_a_score_starts_the_job():
    """Every folder of ours that the count runs. registry/ starts it through the status job, which writes it to the Almanac first."""
    paths = re.search(r"paths: \[(.+)\]", (ROOT / ".github" / "workflows" / "almanac-scores.yml").read_text()).group(1)
    ran = set(subprocess.run([sys.executable, "-c", "import sys, pathlib, scripts.almanac_scores\n"
                              "for name in list(sys.modules): print(name.split('.')[0])"],
                             cwd=ROOT, capture_output=True, text=True, check=True).stdout.split())
    ran = {folder for folder in ran if (ROOT / folder).is_dir()}
    assert {"ui", "config", "almanac"} < ran
    assert not {folder for folder in ran - {"scripts"} if f'"{folder}/*' not in paths}


def test_a_fitted_orbit_is_an_input_from_the_hour_it_stands_in(day, monkeypatch):
    """The clock alone brings it in, once the other records are two days old: nothing else then says the inputs moved."""
    norad = data.SATELLITES["NavIC"]["IRNSS-1B"]
    newest = max(pd.to_datetime(held).tz_localize(None) for held in (data._history_newest()[norad],
                 *(row["EPOCH"] for row in data.celestrak.state["rows"].get(norad, []))))
    fitted = (newest + timedelta(hours=12)).isoformat()
    monkeypatch.setattr(data, "fitted_by_norad", lambda: {norad: ({"EPOCH": fitted}, 1.0)})
    snapshot, orbit = day[0], lambda: stored_scores.made_from("NavIC", snapshot, {})["orbits"]["IRNSS-1B"]
    for stands_in in (False, True):
        monkeypatch.setattr(data, "_fitted_rule", lambda *_: stands_in)
        assert (orbit() == stored_scores._time(fitted)) is stands_in


def test_a_score_of_one_day_is_not_taken_for_the_next_day_s(day):
    """The probability of leaving service is as of the day the snapshot was published (GPT's review, 27 Dec 2026)."""
    snapshot = day[0]
    today, later, tomorrow = (stored_scores.made_from("NavIC", {**snapshot, "published_at": at}, {})
                              for at in ("2026-12-26T01:00:00Z", "2026-12-26T23:00:00Z", "2026-12-27T01:00:00Z"))
    assert today == later != tomorrow
