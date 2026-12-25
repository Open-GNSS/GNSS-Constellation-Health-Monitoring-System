"""The risk sibling uses the status writer's receipt and outbox protocol, offline."""
from copy import deepcopy
import json
from pathlib import Path
from types import SimpleNamespace

import pytest
import requests

from almanac import client, settings, snapshot
from scripts import almanac_status as status_script
from tests.test_almanac_risk import inputs, AT
from tests.test_almanac_scripts import api   # the same offline API and durable-client fixture


def script():
    from scripts import almanac_risk
    return almanac_risk


def test_risk_build_send_decide_and_rerun(api, monkeypatch, tmp_path):
    job = script()
    monkeypatch.setenv("ALMANAC_TOKEN_RISK", "test-risk")
    monkeypatch.setattr(job, "read_inputs", lambda *args: deepcopy(inputs()))
    outbox = tmp_path / "risk"
    first = job.build(outbox, tmp_path / "orbit.json")
    original = first.read_bytes()
    assert job.build(outbox, tmp_path / "orbit.json").read_bytes() == original
    job.send_risk(outbox)
    job.decide(outbox)
    assert api.calls[0][0] == "test-risk"
    job.send_decider(outbox)
    assert api.calls[-1][0] == "test-decider"
    assert {r["entity"] for r in api.calls[-1][1]["decisions"]} == {"E210", "E/2", "E"}
    assert job.build(outbox, tmp_path / "orbit.json").read_bytes() == original
    assert job.decide(outbox) is None


def test_other_engine_decision_receipt_never_marks_status_decided(api, monkeypatch, tmp_path):
    from tests.test_almanac_scripts import fake_inputs
    job = script()
    fake_inputs(monkeypatch)
    status_out = tmp_path / "status"
    status_script.build(status_out)
    status_script.send_status(status_out)
    monkeypatch.setattr(job, "read_inputs", lambda *args: deepcopy(inputs()))
    monkeypatch.setenv("ALMANAC_TOKEN_RISK", "test-risk")
    job.build(tmp_path / "risk", tmp_path / "orbits.json")
    job.send_risk(tmp_path / "risk")
    job.decide(tmp_path / "risk")
    job.send_decider(tmp_path / "risk")
    path = status_script.decide(status_out)
    assert path is not None and json.loads(path.read_bytes())["idempotency_key"] == "decider:status-run-2"


def reply(text):
    return SimpleNamespace(status_code=200, content=text.encode(), text=text, raise_for_status=lambda: None)


def test_satcat_group_and_outside_rows_are_checked_without_inventing_missing_dates(monkeypatch):
    job = script()
    calls = []
    def get(url, **kwargs):
        calls.append(url)
        return reply("NORAD_CAT_ID,LAUNCH_DATE\n41550,2016-05-24\n" if "GROUP" in url else "No SATCAT records found")
    monkeypatch.setattr(requests, "get", get)
    rows, sources = job._satcat({"41550", "99999"})
    assert rows == [{"NORAD_CAT_ID": "41550", "LAUNCH_DATE": "2016-05-24"}]
    assert len(calls) == 2 and "CATNR=99999" in calls[1] and len(sources) == 2


def test_satcat_timeout_is_tried_again_before_the_build_stops(monkeypatch):
    # Run 50634762703 (20 Dec 14:03 UTC): one CelesTrak read timed out and the whole risk build failed.
    job = script()
    calls, waits = [], []
    def get(url, **kwargs):
        calls.append(url)
        if len(calls) == 1:
            raise requests.exceptions.ReadTimeout("Read timed out. (read timeout=12)")
        return reply("NORAD_CAT_ID,LAUNCH_DATE\n41550,2016-05-24\n")
    monkeypatch.setattr(requests, "get", get)
    monkeypatch.setattr(job.time, "sleep", waits.append)
    rows, _ = job._satcat({"41550"})
    assert rows == [{"NORAD_CAT_ID": "41550", "LAUNCH_DATE": "2016-05-24"}] and len(calls) == 2 and waits


@pytest.mark.parametrize("status", [429, 503])
def test_a_busy_satcat_is_asked_again(monkeypatch, status):
    job, waits = script(), []
    answers = iter([SimpleNamespace(status_code=status), reply("NORAD_CAT_ID,LAUNCH_DATE\n41550,2016-05-24\n")])
    monkeypatch.setattr(requests, "get", lambda url, **kwargs: next(answers))
    monkeypatch.setattr(job.time, "sleep", waits.append)
    assert job._satcat({"41550"})[0] == [{"NORAD_CAT_ID": "41550", "LAUNCH_DATE": "2016-05-24"}] and len(waits) == 1


def test_satcat_still_unreachable_after_every_try_stops_the_build(monkeypatch):
    job = script()
    calls = []
    def get(url, **kwargs):
        calls.append(url)
        raise requests.exceptions.ConnectTimeout("Connection to celestrak.org timed out. (connect timeout=12)")
    monkeypatch.setattr(requests, "get", get)
    monkeypatch.setattr(job.time, "sleep", lambda seconds: None)
    with pytest.raises(status_script.SourceReadError):
        job._satcat({"41550"})
    assert len(calls) == job.SATCAT_TRIES


def test_unreadable_satcat_body_is_not_tried_again(monkeypatch):
    job = script()
    calls = []
    def get(url, **kwargs):
        calls.append(url)
        return reply("<html>failure</html>")
    monkeypatch.setattr(requests, "get", get)
    with pytest.raises(status_script.SourceReadError):
        job._satcat({"41550"})
    assert len(calls) == 1


@pytest.mark.parametrize("body", ["<html>failure</html>", "NORAD_CAT_ID,OTHER\n", "NORAD_CAT_ID,LAUNCH_DATE\n41550,not-date\n"])
def test_unreadable_satcat_is_not_silence(monkeypatch, body):
    job = script()
    monkeypatch.setattr(requests, "get", lambda *a, **kw: reply(body))
    with pytest.raises(status_script.SourceReadError):
        job._satcat({"41550"})


HELD_ROW = {"NORAD_CAT_ID": "41550", "LAUNCH_DATE": "2016-05-24"}
HELD_SOURCE = {"url": "https://celestrak.org/satcat/records.php?GROUP=gnss&FORMAT=csv", "sha256": "c" * 64}


def snapshot_holding(*rows):
    """A snapshot whose risk decisions hold these SATCAT rows, and one plane's decision, which has no launch."""
    def decision(entity, used):
        return {"entity": entity, "kind": settings.RISK_KIND, "value": "low", "evidence": json.dumps({"inputs": used})}
    return {"decisions": [{"entity": "E210", "kind": settings.STATUS_KIND, "value": "usable", "evidence": "{}"},
                          decision("E/2", {"members": []}),
                          *(decision(f"E{at}", {"launch": {"satcat": row, "satcat_sources": [HELD_SOURCE]}})
                            for at, row in enumerate(rows))]}


def test_satcat_rows_the_almanac_holds_are_not_asked_for_again(monkeypatch):
    job = script()
    monkeypatch.setattr(requests, "get", lambda url, **kw: pytest.fail(f"asked {url}"))
    assert job._launch_checks(snapshot_holding(HELD_ROW, {}), {"41550"}) == ([HELD_ROW], [HELD_SOURCE])


def test_celestrak_is_asked_only_for_a_satellite_the_almanac_holds_no_row_for(monkeypatch):
    job = script()
    wanted = []
    new, source = {"NORAD_CAT_ID": "70001", "LAUNCH_DATE": "2026-12-01"}, {"url": "u", "sha256": "d" * 64}
    monkeypatch.setattr(job, "_satcat", lambda missing: (wanted.append(missing), ([new], [source]))[1])
    rows, sources = job._launch_checks(snapshot_holding(HELD_ROW), {"41550", "70001"})
    assert wanted == [{"70001"}] and rows == [HELD_ROW, new] and sources == [HELD_SOURCE, source]


def test_a_held_row_without_a_launch_date_is_asked_for_again(monkeypatch):
    """SATCAT lists a new object before its launch date: a blank one must not be kept for good (blind review, 25 Dec)."""
    job = script()
    dated = {"NORAD_CAT_ID": "70001", "LAUNCH_DATE": "2026-12-01"}
    monkeypatch.setattr(job, "_satcat", lambda missing: ([dated], []) if missing == {"70001"} else pytest.fail(str(missing)))
    rows, _ = job._launch_checks(snapshot_holding(HELD_ROW, {**dated, "LAUNCH_DATE": ""}), {"41550", "70001"})
    assert rows == [HELD_ROW, dated]


@pytest.mark.parametrize("empty", [{"evidence": None}, {}])
def test_a_risk_decision_without_evidence_does_not_stop_the_build(empty):
    """The snapshot stores no evidence for a decision with no winner (cloudflare/almanac/snapshot.js)."""
    snap = snapshot_holding(HELD_ROW)
    snap["decisions"].append({"entity": "E300", "kind": settings.RISK_KIND, "value": None, **empty})
    assert script()._launch_checks(snap, {"41550"}) == ([HELD_ROW], [HELD_SOURCE])


def test_the_risk_job_reads_its_inputs_with_the_rows_the_snapshot_holds(monkeypatch, tmp_path):
    job, _ = ready_inputs(monkeypatch)
    fetched = snapshot.fetch_exact
    monkeypatch.setattr(snapshot, "fetch_exact", lambda *at: (
        lambda snap: {**snap, "decisions": snap["decisions"] + snapshot_holding(HELD_ROW)["decisions"]})(fetched(*at)))
    asked = []
    monkeypatch.setattr(job, "_satcat", lambda missing: (asked.append(missing), ([], []))[1])
    read = job.read_inputs(tmp_path / "risk", Path(__file__).parent / "fixtures/risk_orbits.json")
    assert HELD_ROW in read["satcat_rows"] and HELD_SOURCE in read["satcat_sources"]
    assert len(asked) == 1 and "41550" not in asked[0]


def test_a_new_satellite_celestrak_does_not_answer_for_is_not_checked_and_the_rest_stand(monkeypatch, capsys):
    job = script()
    def unavailable(missing):
        raise status_script.SourceReadError("SATCAT", "offline")
    monkeypatch.setattr(job, "_satcat", unavailable)
    assert job._launch_checks(snapshot_holding(HELD_ROW), {"41550", "70001"}) == ([HELD_ROW], [HELD_SOURCE])
    assert "70001" in capsys.readouterr().out
    with pytest.raises(status_script.SourceReadError):   # nothing held at all: the build stops, as before
        job._launch_checks(snapshot_holding(), {"41550"})


def test_missing_status_receipt_builds_nothing(tmp_path):
    job = script()
    with pytest.raises(RuntimeError, match="status.*receipt"):
        job.build(tmp_path / "risk", tmp_path / "orbits.json")
    assert not (tmp_path / "risk").exists()


def test_bad_orbits_fail_but_valid_empty_copy_means_no_plane_check(tmp_path):
    job = script()
    path = tmp_path / "orbits.json"
    path.write_text('{"rows":[],"fetched_at":"2026-12-17T00:00:00Z"}')
    assert job._orbits(path)[0] == []
    path.write_text('{"rows":[{"NORAD_CAT_ID":41550}],"fetched_at":"2026-12-17T00:00:00Z"}')
    with pytest.raises(status_script.SourceReadError):
        job._orbits(path)
    saved = json.loads((Path(__file__).parent / "fixtures/risk_orbits.json").read_bytes())
    good, *others = saved["rows"]
    path.write_text(json.dumps({**saved, "rows": others, "outside_group": [good]}))   # a satellite CelesTrak left out
    assert good in job._orbits(path)[0]
    path.write_text(json.dumps({**saved, "rows": [{**good, "ECCENTRICITY": 1.2}]}))
    with pytest.raises(status_script.SourceReadError, match="eccentricity"):
        job._orbits(path)


def ready_inputs(monkeypatch):
    job = script()
    data = inputs()
    monkeypatch.setattr(client, "sent", lambda root: [
        ({"idempotency_key": "decider:status-run-7"}, {"run_id": 8, "snapshot": {"version": 8, "sha256": "a" * 64}}),
        ({"idempotency_key": "decider:risk-run-9"}, {"run_id": 10, "snapshot": {"version": 10, "sha256": "b" * 64}})])
    seen = []
    def exact(version, sha256):
        seen.append((version, sha256))
        return deepcopy(data["snapshot"])
    monkeypatch.setattr(snapshot, "fetch_exact", exact)
    monkeypatch.setattr(job, "_satcat", lambda wanted: ([], []))
    return job, seen


def test_reads_status_receipt_snapshot_not_pointer_or_later_risk_receipt(monkeypatch, tmp_path):
    job, seen = ready_inputs(monkeypatch)
    read = job.read_inputs(tmp_path / "risk", Path(__file__).parent / "fixtures/risk_orbits.json")
    assert seen == [(8, "a" * 64)]
    assert read["design_life_rows"] and read["satellites_rows"] and read["orbit_rows"]


@pytest.mark.parametrize("order", [1, -1])
def test_risk_reads_the_newest_statuses_decided(monkeypatch, tmp_path, order):
    """An outage decided at 14:00 must reach the score made at 14:05, not the statuses of the week before."""
    job, seen = ready_inputs(monkeypatch)
    sent = [({"idempotency_key": f"decider:status-run-{run}"}, {"run_id": run, "snapshot": {"version": run, "sha256": "a" * 64}})
            for run in (3, 12)]
    monkeypatch.setattr(client, "sent", lambda root: sent[::order])
    job.read_inputs(tmp_path / "risk", Path(__file__).parent / "fixtures/risk_orbits.json")
    assert [version for version, _ in seen] == [12]


@pytest.mark.parametrize("change", ["nothing", "the rule version", "a rule's words", "the registry"])
def test_a_changed_rule_or_registry_is_sent_again(monkeypatch, tmp_path, change):
    """The Almanac keeps one batch per key: with the change left out of the key, the old decisions stay."""
    job = script()
    monkeypatch.setattr(job, "read_inputs", lambda *args: deepcopy(inputs()))
    key = lambda: json.loads(job.build(tmp_path / "risk", tmp_path / "orbits.json").read_bytes())["idempotency_key"]
    before = key()
    if change == "the rule version":
        monkeypatch.setattr(settings, "RULE_VERSION", "another")
    elif change == "a rule's words":
        monkeypatch.setattr(settings, "RISK_FINDING_RULES", {**settings.RISK_FINDING_RULES, "S0": "another"})
    elif change == "the registry":
        monkeypatch.setattr(status_script, "_git", lambda *args: "another commit")
    assert (key() == before) is (change == "nothing")


@pytest.mark.parametrize("table", ["dashboard_satellites.csv", "satellites.csv", "sightings.csv", "design_life.csv", "bus_budgets.csv"])
def test_any_unreadable_registry_source_prevents_a_partial_batch(monkeypatch, tmp_path, table):
    job, _ = ready_inputs(monkeypatch)
    real = status_script.read_table
    def read(name):
        if name == table:
            raise OSError("unreadable")
        return real(name)
    monkeypatch.setattr(status_script, "read_table", read)
    with pytest.raises(status_script.SourceReadError, match=table):
        job.build(tmp_path / "risk", Path(__file__).parent / "fixtures/risk_orbits.json")
    assert not (tmp_path / "risk").exists()


def test_source_outage_leaves_no_partial_risk_outbox(monkeypatch, tmp_path):
    job, _ = ready_inputs(monkeypatch)
    def unavailable(wanted):
        raise status_script.SourceReadError("SATCAT", "offline")
    monkeypatch.setattr(job, "_satcat", unavailable)
    with pytest.raises(status_script.SourceReadError, match="SATCAT"):
        job.build(tmp_path / "risk", Path(__file__).parent / "fixtures/risk_orbits.json")
    assert not (tmp_path / "risk").exists()
