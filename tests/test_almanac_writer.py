"""Almanac writer rules: required metadata and append-only behavior."""

from almanac import write as almanac_write


def _fact(row_id="f1"):
    return {
        "id": row_id,
        "svn": "E202",
        "kind": "operating_status",
        "value": "not usable",
        "valid_from": "2026-12-15",
        "source": "broadcast health flag, BKG daily file",
        "reference": "orbit_gap.json: GSAT0202",
        "seen_at": "2026-12-16T06:00:00Z",
        "written_by": "job:test-run-1",
    }


def _decision():
    return {
        "svn": "E202",
        "kind": "operating_status",
        "fact_id": "f1",
        "rule": "rule_2_broadcast_health",
        "beat": "",
        "decided_at": "2026-12-16T06:00:00Z",
    }


def _run(run_id="run-1"):
    return {
        "id": run_id,
        "job": "almanac status",
        "started": "2026-12-16T06:00:00Z",
        "finished": "2026-12-16T06:01:00Z",
        "result": "success",
    }


def test_writer_refuses_fact_without_required_metadata():
    for field in ("source", "reference", "seen_at", "written_by"):
        row = _fact()
        row[field] = ""
        try:
            almanac_write.validate_fact(row)
        except ValueError as error:
            assert field in str(error)
        else:
            raise AssertionError(f"missing {field} should fail")


def test_second_run_with_no_change_appends_nothing(tmp_path):
    first = almanac_write.append_status_logs(tmp_path, [_fact()], [_decision()], _run("run-1"))
    before = {name: (tmp_path / f"{name}.csv").read_text(encoding="utf-8")
              for name in ("fact", "decision", "run")}

    second = almanac_write.append_status_logs(tmp_path, [_fact()], [_decision()], _run("run-2"))
    after = {name: (tmp_path / f"{name}.csv").read_text(encoding="utf-8")
             for name in ("fact", "decision", "run")}

    assert first == {"facts": 1, "decisions": 1, "runs": 1}
    assert second == {"facts": 0, "decisions": 0, "runs": 0}
    assert after == before


def test_writer_creates_all_four_logs_with_headers(tmp_path):
    almanac_write.append_status_logs(tmp_path, [_fact()], [_decision()], _run("run-1"))
    expected = {
        "fact": "id,svn,kind,value,valid_from,source,reference,seen_at,written_by\n",
        "decision": "svn,kind,fact_id,rule,beat,decided_at\n",
        "retraction": "fact_id,reason,at,by\n",
        "run": "id,job,started,finished,result\n",
    }
    for name, header in expected.items():
        path = tmp_path / f"{name}.csv"
        assert path.exists(), f"{path} should exist"
        assert path.read_text(encoding="utf-8").startswith(header)
