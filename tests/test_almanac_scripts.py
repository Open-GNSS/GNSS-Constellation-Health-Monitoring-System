"""No-network writer integration: durable build, receipts, snapshot guards and recovery."""

from copy import deepcopy
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
from types import SimpleNamespace

import pytest
import requests

from almanac import client, identity, settings, snapshot
from analysis import commissioning
from scripts import almanac_identity as identity_script
from scripts import almanac_status as script
from tests.fixtures.make_orbit_history import _tle_lines

AT = "2026-12-16T06:00:00Z"
RAW = b'{"day":"2026-12-15","satellites":[{"satellite":"GSAT0201","signal_id":"E01","health":0}]}\n'


def input_data(raw=RAW):
    return {"dashboard_rows": [{"svn": "E201", "dashboard_name": "GSAT0201"},
                                {"svn": "G080", "dashboard_name": "NAVSTAR 83"}],
            "left_out_rows": [], "satellites_rows": [], "catalogue_rows": [], "commissioning": {},
            "registry_commit_time": AT, "orbit_gap_bytes": raw, "observed_at": AT}


def orbit_record(epoch, motion, ecc=0.001):
    """One history record of a satellite making `motion` turns a day, with the element set its drift is read from."""
    when = datetime.fromisoformat(epoch).replace(tzinfo=timezone.utc)
    one, two = _tle_lines(56759, when, 5.0, 100.0, 0.0, 50.0, motion, ecc)
    return {"EPOCH": epoch, "ECCENTRICITY": ecc, "MEAN_MOTION": motion, "TLE_LINE1": one, "TLE_LINE2": two}


class FakeAPI:
    def __init__(self):
        self.calls = []
        self.fail_token = None
        self.fail_status = 503
        self.snap = {"version": 1, "satellites": [], "decisions": []}

    def post(self, url, data, headers, timeout, allow_redirects=True):
        batch = json.loads(data)
        token = headers["Authorization"].split()[-1]
        self.calls.append((token, batch, data))
        if token == self.fail_token:
            return SimpleNamespace(status_code=self.fail_status, headers={}, text="refused/unavailable")
        run_id = self.snap["version"] + 1
        assertions = {row["ref"]: run_id * 1000 + index for index, row in enumerate(batch.get("assertions", []), 1)}
        decisions = {row["ref"]: run_id * 1000 + index for index, row in enumerate(batch.get("decisions", []), 1)}
        current = {(row["entity"], row["kind"]): row for row in self.snap["decisions"]}
        for row in batch.get("decisions", []):
            previous = current.get((row["entity"], row["kind"]))
            assert row["supersedes"] == (previous["id"] if previous else None)
            current[row["entity"], row["kind"]] = {**row, "id": decisions[row["ref"]]}
        self.snap.update(version=run_id, decisions=list(current.values()))
        receipt = {"run_id": run_id, "assertions": assertions, "decisions": decisions,
                   "rows_written": len(assertions) + len(decisions), "replayed": False,
                   "snapshot": {"version": run_id, "sha256": "a" * 64}}
        return SimpleNamespace(status_code=200, headers={}, json=lambda: receipt)


GSC_SAVED = Path(__file__).parent / "fixtures" / "gsc"   # the GSC page and notices, saved (tests/test_almanac_gsc.py)
NANU_SAVED = Path(__file__).parent / "fixtures" / "navcen"


@pytest.fixture(autouse=True)
def saved_gsc_pages(monkeypatch):
    """No test here reads gsc-europa.eu: read_gsc's own folder seam reads the saved copy (19 Dec: the live page timed
    out on 3.12). read_gsc binds requests.get when it is defined, so patching requests.get never reached it."""
    real = script.read_gsc
    monkeypatch.setattr(script, "read_gsc", lambda *, get=None, directory=None: real(directory=directory or GSC_SAVED))
    # the same for NAVCEN: the saved advisory and NANUs (tests/test_almanac_nanu.py), never navcen.uscg.gov
    real_nanu = script.read_nanu
    monkeypatch.setattr(script, "read_nanu", lambda *, get=None, directory=None, now=None:
                        real_nanu(directory=directory or NANU_SAVED))
    # nor BKG: its live files say nothing, so orbit_gap.json's own flags stand, unless a test gives them
    monkeypatch.setattr(script.broadcast_live, "read", lambda now, before: before)


@pytest.fixture
def api(monkeypatch):
    api = FakeAPI()
    original = client.post
    monkeypatch.setattr(client, "post", lambda body, token, **kwargs: original(
        body, token, session=api, sleep=lambda _: None, rng=lambda: 0))
    monkeypatch.setattr(snapshot, "read", lambda **kwargs: {"snapshot": deepcopy(api.snap), "live": True, "error": None,
                                                          "empty": False})
    api.exact = []
    def fetch_exact(version, sha256, session=None):   # the immutable file a receipt names
        api.exact.append((version, sha256))
        if version > api.snap["version"]:
            raise snapshot.SnapshotError(f"no snapshot {version} yet")
        return deepcopy(api.snap)
    monkeypatch.setattr(snapshot, "fetch_exact", fetch_exact)
    for role in ("status", "registry", "decider"):
        monkeypatch.setenv(settings.TOKEN_ENV[role], f"test-{role}")
    monkeypatch.setattr(script, "_git", lambda *args: AT if "log" in args else "code-sha")
    monkeypatch.setattr(identity_script, "_git", lambda *args: f"registry-sha {AT}" if "log" in args else "code-sha")
    monkeypatch.setattr(requests, "get", lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("network forbidden")))
    return api


def fake_inputs(monkeypatch, data=None):
    data = data or input_data()
    monkeypatch.setattr(script, "read_inputs", lambda url, **kw: deepcopy(data))
    return data


def send_all(outbox):
    """The workflow's steps in order (it pushes the branch between them)."""
    receipts = script.send_status(outbox) + script.send_decider(outbox)
    script.decide(outbox)
    return receipts + script.send_decider(outbox)


def sent_records(root):
    return [{"batch": batch, "receipt": receipt} for batch, receipt in client.sent(root)]


def test_build_then_send_uses_receipt_ids_and_keeps_both_receipts(api, monkeypatch, tmp_path):
    fake_inputs(monkeypatch)
    outbox = tmp_path / "status"
    script.main(["build", "--outbox", str(outbox)])
    queued = next((outbox / settings.OUTBOX).glob("*.json"))
    original_bytes = queued.read_bytes()
    assert not api.calls
    for step in ("send-status", "send-decider", "decide"):
        script.main([step, "--outbox", str(outbox)])
    assert [call[0] for call in api.calls] == ["test-status"]   # the decision batch is queued (pushed), not yet sent
    assert len(list((tmp_path / "decider" / settings.OUTBOX).glob("*.json"))) == 1
    script.main(["send-decider", "--outbox", str(outbox)])
    assert [call[0] for call in api.calls] == ["test-status", "test-decider"]
    assert api.calls[0][2] == original_bytes
    engine_record = sent_records(outbox)[0]
    decision_record = sent_records(tmp_path / "decider")[0]
    assert engine_record["receipt"]["run_id"] == 2
    assert decision_record["batch"]["idempotency_key"] == "decider:status-run-2"
    decided = decision_record["batch"]["decisions"]
    assert {item["assertion"] for row in decided for item in row["inputs"]} == set(engine_record["receipt"]["assertions"].values())
    assert all(row["value"] == "unknown" and not row["inputs"] for row in decided if row["entity"] == "G080")
    assert not list((outbox / settings.OUTBOX).glob("*.json"))


def test_same_inputs_twice_have_same_key_and_do_not_send_again(api, monkeypatch, tmp_path):
    data = fake_inputs(monkeypatch)
    outbox = tmp_path / "status"
    first = script.build(outbox)
    body = first.read_bytes()
    monkeypatch.setattr(script, "_now", lambda: "2026-12-17T00:00:00Z")
    assert script.build(outbox) == first and first.read_bytes() == body
    key = json.loads(body)["idempotency_key"]
    rows = script.status.assertions(data)
    keyed = {"assertions": rows, "tracked": sorted(row["svn"] for row in data["dashboard_rows"]),
             "observed_at": data["observed_at"],
             "rules": {**settings.RULE_TABLES, "sources": settings.SOURCES, "rule_version": settings.RULE_VERSION,
                       "max_age_hours": settings.MAX_AGE_HOURS},
             "registry": AT}   # the fixture's _git answers AT for any log
    assert key == "status:" + hashlib.sha256(script._json_bytes(keyed)).hexdigest()
    send_all(outbox)
    calls = len(api.calls)
    assert script.build(outbox).parent.name == settings.SENT
    send_all(outbox)
    assert len(api.calls) == calls


def test_an_unknown_decision_is_dated_by_the_newest_input_not_the_newest_assertion(api, monkeypatch, tmp_path):
    fake_inputs(monkeypatch)   # broadcast day 2026-12-15 (E201's assertion), registry commit AT on 16 Dec
    outbox = tmp_path / "status"
    script.build(outbox)
    send_all(outbox)
    decided = sent_records(tmp_path / "decider")[0]["batch"]["decisions"]
    assert {row["valid_from"] for row in decided if row["entity"] == "G080"} == {AT}


def test_pending_status_batches_are_replayed_oldest_first(api, monkeypatch, tmp_path):
    data = fake_inputs(monkeypatch)
    outbox = tmp_path / "status"
    script.build(outbox)
    first_key = json.loads(next((outbox / settings.OUTBOX).glob("*.json")).read_bytes())["idempotency_key"]
    data["orbit_gap_bytes"] = RAW.replace(b'"health":0', b'"health":130')
    script.build(outbox)
    send_all(outbox)
    engine = [call[1] for call in api.calls if call[0] == "test-status"]
    assert len(engine) == 2 and engine[0]["idempotency_key"] == first_key
    # Only the newest run is decided: the older one is covered by it, so its stale evidence is never written as current.
    decided = sent_records(tmp_path / "decider")
    assert len(decided) == 1 and decided[0]["batch"]["idempotency_key"] == "decider:status-run-3"
    assert next(row for row in api.snap["decisions"] if row["entity"] == "E201" and row["kind"] == settings.STATUS_KIND)["value"] == "not usable"


def test_the_decider_reads_the_snapshot_its_receipt_names_never_the_pointer_or_a_memo(api, monkeypatch, tmp_path):
    fake_inputs(monkeypatch)
    outbox = tmp_path / "status"
    script.build(outbox)
    script.send_status(outbox)
    monkeypatch.setattr(snapshot, "read", lambda **kwargs: pytest.fail("the decider read the pointer"))
    script.decide(outbox)
    receipt = sent_records(outbox)[0]["receipt"]
    assert api.exact == [(receipt["snapshot"]["version"], receipt["snapshot"]["sha256"])]


def test_an_unavailable_snapshot_fails_the_decide_step_and_the_next_run_decides(api, monkeypatch, tmp_path):
    fake_inputs(monkeypatch)
    outbox = tmp_path / "status"
    script.build(outbox)
    script.send_status(outbox)
    real = snapshot.fetch_exact
    monkeypatch.setattr(snapshot, "fetch_exact", lambda *args, **kwargs: (_ for _ in ()).throw(snapshot.SnapshotError("offline")))
    with pytest.raises(SystemExit) as ended:
        script.main(["decide", "--outbox", str(outbox)])
    assert ended.value.code == 1 and len(api.calls) == 1
    monkeypatch.setattr(snapshot, "fetch_exact", real)
    send_all(outbox)
    assert len(api.calls) == 2 and sent_records(tmp_path / "decider")


def test_snapshot_guard_uses_receipt_snapshot_version_not_just_run_id(api, monkeypatch, tmp_path):
    fake_inputs(monkeypatch)
    outbox = tmp_path / "status"
    script.build(outbox)
    client.replay(outbox, "test-status")
    path = next((outbox / settings.SENT).glob("*.receipt.json"))
    receipt = json.loads(path.read_bytes())
    receipt["snapshot"]["version"] = 20
    path.write_text(json.dumps(receipt))
    with pytest.raises(snapshot.SnapshotError, match="no snapshot 20"):
        script.decide(outbox)
    assert len(api.calls) == 1


def test_status_is_decided_on_the_snapshot_another_engines_decisions_made(api, monkeypatch, tmp_path):
    fake_inputs(monkeypatch)
    outbox = tmp_path / "status"
    script.build(outbox)
    script.send_status(outbox)   # its receipt names snapshot 2
    client.send(tmp_path / "decider", {"idempotency_key": "decider:risk-run-1", "decisions": [],
                                       "run": {"job": settings.DECIDER_JOB, "code_version": "x"}}, "test-decider")   # 3
    script.decide(outbox)
    assert [version for version, _ in api.exact] == [3]


def test_decider_retry_reuses_exact_queued_bytes_and_nothing_is_decided_meanwhile(api, monkeypatch, tmp_path):
    fake_inputs(monkeypatch)
    outbox = tmp_path / "status"
    script.build(outbox)
    script.send_status(outbox)
    script.decide(outbox)
    api.fail_token = "test-decider"
    with pytest.raises(client.AlmanacUnavailable):
        script.send_decider(outbox)
    queued = next((tmp_path / "decider" / settings.OUTBOX).glob("*.json"))
    body = queued.read_bytes()
    with pytest.raises(RuntimeError, match="still waiting"):   # its supersedes would race the one waiting
        script.decide(outbox)
    api.fail_token = None
    script.send_decider(outbox)
    assert api.calls[-1][2] == body and not queued.exists()
    assert sent_records(tmp_path / "decider")[0]["batch"] == json.loads(body)


@pytest.mark.parametrize("token,code", [("test-status", 422), ("test-status", 503), ("test-decider", 422)])
def test_refusal_or_unavailability_exits_nonzero_and_preserves_outbox_evidence(api, monkeypatch, tmp_path, token, code):
    fake_inputs(monkeypatch)
    outbox = tmp_path / "status"
    script.build(outbox)
    api.fail_token, api.fail_status = token, code
    steps = ["send-status"] if token == "test-status" else ["send-status", "decide", "send-decider"]
    for step in steps[:-1]:
        script.main([step, "--outbox", str(outbox)])
    with pytest.raises(SystemExit) as ended:
        script.main([steps[-1], "--outbox", str(outbox)])
    assert ended.value.code == 1
    root = outbox if token == "test-status" else tmp_path / "decider"
    assert list((root / (settings.REFUSED if code == 422 else settings.OUTBOX)).glob("*.json"))


def test_unreadable_orbit_gap_fails_loudly_before_building_anything(monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(requests, "get", lambda *args, **kwargs: (_ for _ in ()).throw(requests.Timeout("offline")))
    monkeypatch.setattr(script.status, "assertions", lambda *args: (_ for _ in ()).throw(AssertionError("must not build")))
    with pytest.raises(SystemExit) as ended:
        script.main(["build", "--outbox", str(tmp_path / "status")])
    assert ended.value.code == 1
    assert "orbit_gap.json unreadable" in capsys.readouterr().err
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize("raw", [b'{', b'[]', b'{}', b'{"day":"bad","satellites":[]}',
                                 b'{"day":"2026-12-15","satellites":[{"satellite":"x","health":"healthy"}]}'])
def test_invalid_orbit_gap_names_the_source_and_builds_nothing(monkeypatch, tmp_path, raw):
    monkeypatch.setattr(requests, "get", lambda *args, **kwargs: SimpleNamespace(content=raw, raise_for_status=lambda: None))
    with pytest.raises(script.SourceReadError, match="orbit_gap.json"):
        script.build(tmp_path)
    assert not list(tmp_path.iterdir())


def test_unreadable_registry_names_its_source_and_builds_nothing(monkeypatch, tmp_path):
    monkeypatch.setattr(requests, "get", lambda *args, **kwargs: SimpleNamespace(content=RAW, raise_for_status=lambda: None))
    monkeypatch.setattr(script, "read_table", lambda name: (_ for _ in ()).throw(OSError("unreadable table")))
    with pytest.raises(script.SourceReadError, match=script.REGISTRY_DASHBOARD_SATELLITES_FILE):
        script.build(tmp_path)
    assert not list(tmp_path.iterdir())


def test_missing_history_is_not_silently_treated_as_no_evidence(monkeypatch, tmp_path):
    monkeypatch.setattr(script, "get_data_file_path", lambda *args: tmp_path / "navic_gp_history.json")
    with pytest.raises(script.SourceReadError, match="navic_gp_history.json"):
        script._commissioning([], [])


@pytest.mark.parametrize("raw", [b'not JSON', b'{}', b'{"satellites":{"NVS-03":[{"EPOCH":"bad"}]}}'])
def test_malformed_history_names_the_file(monkeypatch, tmp_path, raw):
    path = tmp_path / "navic_gp_history.json"
    path.write_bytes(raw)
    monkeypatch.setattr(script, "get_data_file_path", lambda *args: path)
    with pytest.raises(script.SourceReadError, match=path.name):
        script._commissioning([], [])


def test_one_record_without_an_element_set_does_not_stop_the_batch(monkeypatch, tmp_path):
    bare = {k: v for k, v in orbit_record("2026-12-15T00:00:00", 1.0027).items() if not k.startswith("TLE_LINE")}
    path = tmp_path / "history.json"
    path.write_text(json.dumps({"satellites": {"NVS-03": [bare, orbit_record("2026-12-16T00:00:00", 1.0027)]}}))
    monkeypatch.setattr(settings, "HISTORY_SYSTEMS", {"NavIC": "NavIC"})
    monkeypatch.setattr(script, "get_data_file_path", lambda *args: path)
    script._commissioning([{"svn": "I012", "dashboard_name": "NVS-03"}],
                          [{"svn": "I012", "sat_id": "2023-076A", "system": "NavIC"}])


def test_commissioning_reads_raw_history_derives_drift_and_uses_newest_epoch(monkeypatch, tmp_path):
    path = tmp_path / "history.json"
    records = [orbit_record("2026-12-15T01:02:03.123", 2.0, ecc=0.7),
               orbit_record("2026-12-16T03:04:05+00:00", 1.0027379)]
    path.write_text(json.dumps({"satellites": {"NVS-03": records}}))
    monkeypatch.setattr(script, "get_data_file_path", lambda *args: path)
    stages, epochs = script._commissioning([{"svn": "I012", "dashboard_name": "NVS-03"}],
                                          [{"svn": "I012", "constellation": "NavIC"}])
    assert stages == {"NVS-03": {"stage": commissioning.NEWLY_PARKED, "observed_at": "2026-12-16T03:04:05Z"}}
    assert max(epochs) == "2026-12-16T03:04:05Z"


def test_missing_receipt_assertion_id_prevents_decisions(api, monkeypatch, tmp_path):
    fake_inputs(monkeypatch)
    outbox = tmp_path / "status"
    script.build(outbox)
    client.replay(outbox, "test-status")
    path = next((outbox / settings.SENT).glob("*.receipt.json"))
    receipt = json.loads(path.read_bytes())
    receipt["assertions"] = {}
    path.write_text(json.dumps(receipt))
    with pytest.raises(SystemExit) as ended:
        script.main(["decide", "--outbox", str(outbox)])
    assert ended.value.code == 1 and len(api.calls) == 1


def test_a_newly_tracked_satellite_with_no_source_yet_is_a_new_batch_not_a_stopped_build(api, monkeypatch, tmp_path):
    """Its assertions are the same (no source reports on it), but it must still get its "unknown" decision."""
    data = fake_inputs(monkeypatch)
    outbox = tmp_path / "status"
    first = json.loads(script.build(outbox).read_bytes())["idempotency_key"]
    data["dashboard_rows"].append({"svn": "G081", "dashboard_name": "NAVSTAR 84"})
    second = json.loads(script.build(outbox).read_bytes())["idempotency_key"]
    assert first != second and len(list((outbox / settings.OUTBOX).glob("*.json"))) == 2


def test_identity_default_sends_canonical_batch_and_prints_receipt(api, monkeypatch, tmp_path, capsys):
    section = {"satellites": []}
    seen = []
    api.snap["satellites"] = [{"svn": "E201", "slot": "E/1/1"}]
    monkeypatch.setattr(identity, "build", lambda *args: seen.append(args) or section)
    identity_script.main(["--outbox", str(tmp_path)])
    batch = api.calls[0][1]
    assert api.calls[0][0] == "test-registry"
    assert seen == [("registry-sha", AT, {"E201": "E/1/1"}, {"E201": {"NORAD": None, "COSPAR": None}},
                     {"E201": {"block": None, "launch": None}})]
    keyed = {**section, "identifiers": [], "numbers": identity.numbers(), "assignments": identity.assignments(),
             "commit": "registry-sha"}
    assert batch["idempotency_key"] == "registry:" + hashlib.sha256(script._json_bytes(keyed)).hexdigest()
    assert batch["run"]["job"] == settings.IDENTITY_JOB and batch["run"]["code_version"] == "registry-sha"   # the commit it syncs
    assert json.loads(capsys.readouterr().out)["run_id"] == 2
    assert sent_records(tmp_path)


def test_identity_supports_build_then_send_and_stable_key(api, monkeypatch, tmp_path):
    monkeypatch.setattr(identity, "build", lambda *args: {"satellites": []})
    first = identity_script.build_batch(tmp_path)
    second = identity_script.build_batch(tmp_path)
    assert first == second   # byte for byte: the run is dated by the registry's commit, never the clock
    identity_script.main(["build", "--outbox", str(tmp_path)])
    assert not api.calls
    identity_script.main(["send", "--outbox", str(tmp_path)])
    assert len(api.calls) == 1 and sent_records(tmp_path)


def test_identity_does_not_use_unavailable_snapshot(api, monkeypatch, tmp_path):
    monkeypatch.setattr(snapshot, "read", lambda **kwargs: {"snapshot": None, "live": False, "error": "offline"})
    with pytest.raises(SystemExit) as ended:
        identity_script.main(["--outbox", str(tmp_path)])
    assert ended.value.code == 1 and not api.calls


def test_a_satellite_parked_for_a_year_is_not_commissioning_and_a_new_one_on_its_way_is(monkeypatch, tmp_path):
    """stage() only sorts satellites moving_to_slot or settling_in already picked; asked about a long-parked one it
    answers "newly parked". With the 17 Dec 2026 files it marked 24 settled BeiDou, NavIC and QZSS satellites testing."""
    def record(day, motion, ecc=0.001):
        return orbit_record(f"2026-{day}T00:00:00", motion, ecc)
    settled = [record(f"{m:02d}-01", 1.0027) for m in range(1, 13)]
    new = [record("11-20", 2.5, ecc=0.7), record("12-10", 1.05), record("12-16", 1.05)]   # transfer, then drifting
    path = tmp_path / "navic.json"
    path.write_text(json.dumps({"satellites": {"IRNSS-1B": settled, "NVS-09": new}}))
    monkeypatch.setattr(settings, "HISTORY_SYSTEMS", {"NavIC": "NavIC"})
    monkeypatch.setattr(script, "get_data_file_path", lambda system, kind: path)
    dashboard = [{"svn": "I002", "dashboard_name": "IRNSS-1B"}, {"svn": "I099", "dashboard_name": "NVS-09"}]
    stages, _ = script._commissioning(dashboard, [{"svn": "I002", "constellation": "NavIC"}, {"svn": "I099", "constellation": "NavIC"}])
    assert "IRNSS-1B" not in stages
    assert stages["NVS-09"]["stage"] == commissioning.ON_ITS_WAY



def test_a_satellite_only_in_sightings_is_seen_by_the_commissioning_check(monkeypatch, tmp_path):
    """NVS-03 was listed only in sightings.csv (stand-in SVN I-101228) before the IGS file named it."""
    path = tmp_path / "history.json"
    new = [orbit_record("2026-11-20T00:00:00", 2.5, ecc=0.7), orbit_record("2026-12-16T00:00:00", 1.05)]
    path.write_text(json.dumps({"satellites": {"NVS-03": new}}))
    monkeypatch.setattr(settings, "HISTORY_SYSTEMS", {"NavIC": "NavIC"})
    monkeypatch.setattr(script, "get_data_file_path", lambda *args: path)
    stages, _ = script._commissioning([{"svn": "I-101228", "dashboard_name": "NVS-03"}], [])
    assert stages["NVS-03"]["stage"] == commissioning.ON_ITS_WAY


def test_orbit_gap_is_read_from_the_file_the_workflow_took_from_the_branch(monkeypatch, tmp_path):
    path = tmp_path / "orbit_gap.json"
    path.write_bytes(RAW)
    monkeypatch.setattr(requests, "get", lambda *args, **kwargs: pytest.fail("read over the network"))
    raw, day = script._orbit_gap(path)
    assert raw == RAW and day == "2026-12-15T00:00:00Z"


def test_an_identity_rerun_over_the_same_registry_keeps_its_key_after_the_slots_were_written(api, monkeypatch, tmp_path):
    sections = iter([{"satellites": [], "slot_periods": [{"svn": "E210", "slot": "E/2/B05", "valid_from": AT}]},
                     {"satellites": [], "slot_periods": []}])
    monkeypatch.setattr(identity, "build", lambda *args: next(sections))
    assert identity_script.build_batch(tmp_path)["idempotency_key"] == identity_script.build_batch(tmp_path)["idempotency_key"]



def test_a_slot_swap_is_a_new_identity_batch(api, monkeypatch, tmp_path):
    monkeypatch.setattr(identity, "build", lambda *args: {"satellites": [], "slot_periods": []})
    monkeypatch.setattr(identity, "assignments", lambda: [["G063", "G/A/1"], ["G064", None]])
    before = identity_script.build_batch(tmp_path)["idempotency_key"]
    monkeypatch.setattr(identity, "assignments", lambda: [["G063", None], ["G064", "G/A/1"]])
    assert identity_script.build_batch(tmp_path)["idempotency_key"] != before


def test_after_its_own_write_identity_never_takes_nothing_published_for_an_empty_almanac(api, monkeypatch, tmp_path):
    monkeypatch.setattr(identity, "build", lambda *args: {"satellites": [], "slot_periods": []})
    identity_script.main(["--outbox", str(tmp_path)])
    monkeypatch.setattr(snapshot, "read", lambda **kwargs: {"snapshot": None, "live": True, "error": "nothing", "empty": True})
    with pytest.raises(snapshot.SnapshotError):
        identity_script.build_batch(tmp_path)


def test_identity_reads_slots_from_its_own_newest_receipt_when_the_pointer_lags(api, monkeypatch, tmp_path):
    seen = []
    monkeypatch.setattr(identity, "build", lambda sha, at, slots, numbers=None, satellites=None: seen.append(slots) or {"satellites": [], "slot_periods": []})
    identity_script.main(["--outbox", str(tmp_path)])
    api.snap["satellites"] = [{"svn": "G063", "slot": "G/A/1"}]
    monkeypatch.setattr(snapshot, "read", lambda **kwargs: {"snapshot": {"version": 0, "satellites": []}, "live": True,
                                                          "error": None, "empty": False})
    identity_script.build_batch(tmp_path)
    assert seen[-1] == {"G063": "G/A/1"}


def test_a_retirement_the_catalogue_dates_only_roughly_is_dated_when_we_learned_it():
    data = input_data()
    data["dashboard_rows"] = [{"svn": "I011", "dashboard_name": "NVS-02"}]
    data["satellites_rows"] = [{"svn": "I011", "signal_id_now": ""}]
    data["catalogue_rows"] = [{"svn": "I011", "operations_ended": "2025 Feb?"}]
    rows = [row for row in script.status.assertions(data) if row["source"] == settings.CATALOGUE_SOURCE]
    assert {row["valid_from"] for row in rows} == {AT} and all("2025 Feb?" in row["evidence"] for row in rows)



def test_a_revert_to_an_earlier_registry_is_sent_not_taken_as_held(api, monkeypatch, tmp_path):
    monkeypatch.setattr(identity, "build", lambda *args: {"satellites": [], "slot_periods": []})
    first = identity_script.build_batch(tmp_path)["idempotency_key"]
    monkeypatch.setattr(identity_script, "_git", lambda *args: f"revert-sha {AT}" if "log" in args else "code-sha")
    assert identity_script.build_batch(tmp_path)["idempotency_key"] != first


def test_a_rule_change_over_the_same_inputs_is_a_new_batch_decided_by_the_new_rules(api, monkeypatch, tmp_path):
    fake_inputs(monkeypatch)
    outbox = tmp_path / "status"
    first = json.loads(script.build(outbox).read_bytes())["idempotency_key"]
    monkeypatch.setattr(settings, "RULE_VERSION", str(int(settings.RULE_VERSION) + 1))
    second = json.loads(script.build(outbox).read_bytes())["idempotency_key"]
    assert first != second


def test_identity_failing_never_stops_todays_status_in_the_workflow():
    text = (settings_root() / ".github/workflows/almanac-status.yml").read_text()
    steps = {block.split("\n", 1)[0].strip(): block for block in text.split("      - name: ")[1:]}
    assert "continue-on-error: true" in steps["Build identity"] and "continue-on-error: true" in steps["Send identity"]
    assert "\n        if:" not in steps["Read orbit_gap.json from orbit-checks"]
    assert "\n        if:" not in steps["Build status outbox"]
    assert "identity_build" in steps["Fail if identity or the registry facts failed"]
    for name in ("Send status outbox", "Send any decision batch left waiting", "Decide", "Send decisions"):
        assert "steps.identity_build.outcome == 'success' && steps.identity.outcome == 'success'" in steps[name], name
    assert not (settings_root() / ".github/workflows/almanac-identity.yml").exists()   # one identity writer, never two


@pytest.mark.parametrize("event, conclusion, runs", [
    ("workflow_run", "success", True), ("workflow_run", "failure", True), ("workflow_run", "timed_out", True),
    ("workflow_run", "cancelled", False), ("workflow_run", "skipped", False),
    ("push", None, True), ("workflow_dispatch", None, True)])
def test_the_status_job_runs_after_every_rinex_check_that_finished(event, conclusion, runs):
    """26 Dec: IGS had no daily file newer than 22 Dec, the check failed three times, and status and risk stood still for
    18 hours although BKG's live files, the operators' notices and the orbits were all there to read."""
    text = (settings_root() / ".github/workflows/almanac-status.yml").read_text()
    condition = text.split("\n  write:", 1)[1].split("\n    if: ", 1)[1].split("\n", 1)[0]
    github = SimpleNamespace(repository="Open-GNSS/GNSS-Constellation-Health-Monitoring-System", event_name=event,
                             event=SimpleNamespace(workflow_run=SimpleNamespace(conclusion=conclusion)))
    said = eval(condition.replace("&&", "and").replace("||", "or"),   # GitHub's own words are Python's but for these two
                {"github": github, "fromJSON": json.loads, "contains": lambda held, one: one in held})
    assert said is runs


def settings_root():
    return Path(__file__).resolve().parent.parent


# ---- PR 2 round 3 (DeepSeek Pro): what the tests did not yet prove

@pytest.mark.parametrize("unreadable", [script.REGISTRY_DASHBOARD_SATELLITES_FILE, script.REGISTRY_LEFT_OUT_FILE,
                                        script.REGISTRY_SATELLITES_FILE, script.REGISTRY_CATALOGUE_FILE])
def test_each_registry_source_unreadable_fails_the_build_and_builds_nothing(monkeypatch, tmp_path, unreadable):
    path = tmp_path / "orbit_gap.json"
    path.write_bytes(RAW)
    real = script.read_table
    monkeypatch.setattr(script, "read_table", lambda name: (_ for _ in ()).throw(OSError("gone")) if name == unreadable else real(name))
    with pytest.raises(script.SourceReadError, match=unreadable):
        script.build(tmp_path / "status", path)
    assert not (tmp_path / "status").exists()


def test_a_rerun_after_a_lost_answer_writes_nothing_twice(api, monkeypatch, tmp_path):
    """The receipt was lost on the way back: the rerun sends the same bytes, and the API answers the first receipt."""
    fake_inputs(monkeypatch)
    outbox = tmp_path / "status"
    script.build(outbox)
    seen = {}
    real_post = api.post
    def post(url, data, headers, timeout, allow_redirects=True):
        key = json.loads(data)["idempotency_key"]
        if key in seen:
            receipt = {**seen[key], "replayed": True}
            return SimpleNamespace(status_code=200, headers={}, json=lambda: receipt)
        reply = real_post(url, data, headers, timeout, allow_redirects)
        seen[key] = reply.json()
        return SimpleNamespace(status_code=503, headers={}, text="lost") if len(seen) == 1 else reply
    monkeypatch.setattr(api, "post", post)
    script.send_status(outbox)
    snap_version = api.snap["version"]
    assert sent_records(outbox)[0]["receipt"]["replayed"] is True and api.snap["version"] == snap_version


def test_the_workflow_pushes_after_every_send_and_always_reports():
    text = (settings_root() / ".github/workflows/almanac-status.yml").read_text()
    names = [block.split("\n", 1)[0].strip() for block in text.split("      - name: ")[1:]]
    blocks = {block.split("\n", 1)[0].strip(): block for block in text.split("      - name: ")[1:]}
    for index, name in enumerate(names):
        if name.startswith("Send"):
            assert names[index + 1].startswith("Save outbox after"), name
            assert "if: always()" in blocks[names[index + 1]]
        if name.startswith("Build") or name == "Decide":
            assert names[index + 1].startswith("Save outbox after"), name
    ping = blocks["Tell Healthchecks.io how almanac-write went"]
    assert "if: always()" in ping and "almanac-write" in ping


@pytest.mark.parametrize("days,newly_parked", [(29, True), (31, False)])
def test_parked_under_thirty_days_is_commissioning_and_over_is_not(monkeypatch, tmp_path, days, newly_parked):
    from datetime import datetime, timedelta
    parked = datetime(2026, 12, 16) - timedelta(days=days)
    def at(when, motion, ecc=0.001):
        return orbit_record(when.strftime("%Y-%m-%dT%H:%M:%S"), motion, ecc)
    records = [at(parked - timedelta(days=30), 2.5, ecc=0.7), at(parked - timedelta(days=1), 1.05), at(parked, 1.0027),
               at(datetime(2026, 12, 16), 1.0027)]
    path = tmp_path / "history.json"
    path.write_text(json.dumps({"satellites": {"NVS-09": records}}))
    monkeypatch.setattr(settings, "HISTORY_SYSTEMS", {"NavIC": "NavIC"})
    monkeypatch.setattr(script, "get_data_file_path", lambda *args: path)
    stages, _ = script._commissioning([{"svn": "I099", "dashboard_name": "NVS-09"}], [])
    assert ("NVS-09" in stages) is newly_parked



def test_an_identity_build_waits_while_an_earlier_batch_is_still_queued(api, monkeypatch, tmp_path):
    monkeypatch.setattr(identity, "build", lambda *args: {"satellites": [], "slot_periods": []})
    identity_script.main(["build", "--outbox", str(tmp_path)])
    queued = list((tmp_path / settings.OUTBOX).glob("*.json"))
    monkeypatch.setattr(identity, "assignments", lambda: [["G063", "G/A/2"]])   # a later registry change
    identity_script.main(["build", "--outbox", str(tmp_path)])
    assert list((tmp_path / settings.OUTBOX).glob("*.json")) == queued   # not built against a snapshot without it
    identity_script.main(["--outbox", str(tmp_path)])   # sync: the waiting batch goes first, then the new one
    assert len(api.calls) == 2 and not list((tmp_path / settings.OUTBOX).glob("*.json"))



def test_a_satellite_only_in_sightings_counts_for_the_catalogue_rule_too(monkeypatch, tmp_path):
    path = tmp_path / "orbit_gap.json"
    path.write_bytes(RAW)
    real = script.read_table
    sighting = {"svn": "I-101228", "constellation": "NavIC", "block": "NVS", "cospar_id": "2026-123A", "catalogue_no": "101228",
                "signal_id_now": "", "plane": "", "slot": "", "note": ""}
    monkeypatch.setattr(script, "read_table", lambda name: [sighting] if name == script.REGISTRY_SIGHTINGS_FILE else real(name))
    monkeypatch.setattr(script, "_commissioning", lambda dashboard, satellites: ({}, []))
    inputs = script.read_inputs(path)
    assert any(row["svn"] == "I-101228" for row in inputs["satellites_rows"])



# ---- PR 2 round 6 (blind Claude, 5 minor)

def test_a_registry_change_reverted_the_same_day_is_a_new_status_batch(api, monkeypatch, tmp_path):
    fake_inputs(monkeypatch)
    outbox = tmp_path / "status"
    first = json.loads(script.build(outbox).read_bytes())["idempotency_key"]
    send_all(outbox)
    monkeypatch.setattr(script, "_git", lambda *args: "revert-commit" if "log" in args else "code-sha")
    again = json.loads(script.build(outbox).read_bytes())["idempotency_key"]
    assert again != first


def test_an_identity_build_put_off_tells_the_workflow_so_status_waits(monkeypatch, tmp_path):
    (tmp_path / settings.OUTBOX).mkdir(parents=True)
    (tmp_path / settings.OUTBOX / "20261216T000000000000Z-000000000000.json").write_text("{}")
    out = tmp_path / "github_output"
    monkeypatch.setenv("GITHUB_OUTPUT", str(out))
    identity_script.main(["build", "--outbox", str(tmp_path)])
    assert out.read_text() == "deferred=true\n"
    text = (settings_root() / ".github/workflows/almanac-status.yml").read_text()
    steps = {block.split("\n", 1)[0].strip(): block for block in text.split("      - name: ")[1:]}
    for name in ("Send status outbox", "Send any decision batch left waiting", "Decide", "Send decisions"):
        assert "steps.identity_build.outputs.deferred != 'true'" in steps[name], name


def _decided(run_id, *rows):
    """One sent decision batch and its receipt: rows are (id, entity, value, valid_from, supersedes)."""
    return ({"decisions": [{"ref": f"{e}/s", "entity": e, "kind": settings.STATUS_KIND, "value": v, "valid_from": at,
                            "supersedes": before} for _, e, v, at, before in rows]},
            {"run_id": run_id, "decisions": {f"{e}/s": i for i, e, _, _, _ in rows}})


def test_a_start_is_the_earliest_of_the_unbroken_run_of_the_same_value():
    batches = [_decided(3, (30, "G001", "in service", "2026-12-25T00:00:00Z", 20), (31, "C019", "in service", "2026-12-25T00:00:00Z", 21)),
               _decided(1, (10, "G001", "in service", "2026-12-16T00:00:00Z", None), (11, "C019", "in service", "2026-12-16T00:00:00Z", None)),
               _decided(2, (20, "G001", "in service", "2026-12-18T00:00:00Z", 10), (21, "C019", "not usable", "2026-12-22T00:00:00Z", 11))]
    assert script.starts(batches) == {("G001", settings.STATUS_KIND): (30, "2026-12-16T00:00:00Z"),
                                      ("C019", settings.STATUS_KIND): (31, "2026-12-25T00:00:00Z")}   # its value changed between


def test_a_batch_missing_from_the_branch_breaks_the_run_rather_than_guessing():
    batches = [_decided(1, (10, "G001", "in service", "2026-12-16T00:00:00Z", None)),
               _decided(3, (30, "G001", "in service", "2026-12-25T00:00:00Z", 20))]
    assert script.starts(batches)["G001", settings.STATUS_KIND] == (30, "2026-12-25T00:00:00Z")


def test_more_changes_than_a_run_ever_makes_stop_it_until_a_person_accepts(api, monkeypatch, tmp_path):
    fake_inputs(monkeypatch)
    outbox = tmp_path / "status"
    script.build(outbox)
    script.send_status(outbox)
    monkeypatch.setattr(settings, "MAX_STATUS_CHANGES", 0)
    api.snap["decisions"] = [{"id": 5, "entity": "E201", "kind": settings.STATUS_KIND, "value": "spare", "rule": "x",
                              "rule_version": "4", "valid_from": AT, "evidence": None}]
    with pytest.raises(RuntimeError, match="E201 spare -> "):
        script.decide(outbox)
    assert not list((tmp_path / "decider" / settings.OUTBOX).glob("*.json"))   # nothing queued: yesterday's stands
    assert script.decide(outbox, accept_many=True)


def test_registry_facts_never_stop_status_or_risk_and_always_report():
    text = (settings_root() / ".github/workflows/almanac-status.yml").read_text()
    block = text.split("      - name: Write registry facts")[1].split("      - name: ")[0]
    assert "continue-on-error: true" in block and block.index('save "$command"') < block.index("done")
    assert "steps.facts.outcome != 'failure'" in text.split("Tell Healthchecks.io how almanac-write went")[1]
    risk = text.split("      - name: Build risk outbox")[1].split("      - name: ")[0]
    assert "facts" not in risk.split("run:")[0]
    # the decider's outbox is shared: a facts decision that could not be sent would stop risk's, so facts go last
    assert text.index("name: Send risk decisions") < text.index("name: Write registry facts") < text.index("name: Check the record")
    # status and risk are written by then: a facts step that fails must not skip the check of them, nor their saved copy
    assert "facts" not in text.split("      - name: Check the record holds together")[1].split("run: |")[0]


def test_only_a_record_that_holds_together_is_saved_as_the_copy_pages_fall_back_on(api, monkeypatch, tmp_path):
    outbox = tmp_path / "outbox" / "status"
    monkeypatch.setattr(script.client, "sent", lambda root: [({}, {"snapshot": {"version": 1, "sha256": "a" * 64}})])
    monkeypatch.setattr(script.content_check, "problems", lambda *_: ["G001 has 2 current values"])
    assert script.check(outbox) == ["G001 has 2 current values"] and not (tmp_path / "snapshot.json").exists()
    (tmp_path / "outbox").mkdir()
    monkeypatch.setattr(script.content_check, "problems", lambda *_: [])
    assert script.check(outbox) == []
    assert json.loads((tmp_path / settings.SNAPSHOT_COPY).read_bytes()) == api.snap


def test_the_stop_counts_changes_of_value_and_never_of_start():
    """The first run of these rules moves 126 starts back to their true day and changes one value: it must go through."""
    current = {settings.STATUS_KIND: {f"G{i:03}": {"value": "in service", "valid_from": "2026-12-25T00:00:00Z"} for i in range(149)}}
    same = [{"entity": f"G{i:03}", "kind": settings.STATUS_KIND, "value": "in service", "valid_from": "2026-12-16T00:00:00Z"}
            for i in range(149)]
    changed = [{**row, "value": "unknown"} for row in same]
    assert script.too_many(changed[:1] + same[1:127], current) == []
    assert script.too_many(changed[:settings.MAX_STATUS_CHANGES] + same[settings.MAX_STATUS_CHANGES:], current) == []
    assert len(script.too_many(changed[:settings.MAX_STATUS_CHANGES + 1], current)) == settings.MAX_STATUS_CHANGES + 1
