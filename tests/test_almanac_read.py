"""Reading Almanac logs over HTTPS with fallback and retraction handling."""

import csv
import sqlite3

import requests
import pytest

from almanac import read as almanac_read


FACT_CSV = """id,svn,kind,value,valid_from,source,reference,seen_at,written_by
f1,E202,operating_status,not usable,2026-12-15,broadcast health flag,orbit_gap.json:GSAT0202,2026-12-16T06:00:00Z,job:test
"""

DECISION_CSV = """svn,kind,fact_id,rule,beat,decided_at
E202,operating_status,f1,rule_2_broadcast_health,,2026-12-16T06:00:00Z
"""

RETRACTION_CSV = "fact_id,reason,at,by\n"
RUN_CSV = "id,job,started,finished,result\nrun-1,almanac status,2026-12-16T06:00:00Z,2026-12-16T06:01:00Z,success\n"


@pytest.fixture(autouse=True)
def _clear_cache():
    almanac_read._clear_cache_for_tests()
    yield
    almanac_read._clear_cache_for_tests()


class _Reply:
    def __init__(self, text, status_code=200):
        self.text = text
        self.status_code = status_code

    def raise_for_status(self):
        if self.status_code >= 400:
            error = requests.HTTPError(f"{self.status_code}")
            error.response = self
            raise error
        return None


def _good_reply(url, timeout):
    if url.endswith("fact.csv"):
        return _Reply(FACT_CSV)
    if url.endswith("decision.csv"):
        return _Reply(DECISION_CSV)
    if url.endswith("retraction.csv"):
        return _Reply(RETRACTION_CSV)
    if url.endswith("run.csv"):
        return _Reply(RUN_CSV)
    raise AssertionError(url)


def test_reader_keeps_last_good_copy_when_a_read_fails(monkeypatch):
    almanac_read._clear_cache_for_tests()
    monkeypatch.setattr(almanac_read.requests, "get", _good_reply)
    assert almanac_read.status("E202")[0] == "not usable"

    monkeypatch.setattr(
        almanac_read.requests,
        "get",
        lambda url, timeout: (_ for _ in ()).throw(requests.Timeout("offline")),
    )
    assert almanac_read.status("E202")[0] == "not usable"


def test_reader_treats_missing_retraction_log_as_empty(monkeypatch):
    def _no_retraction(url, timeout):
        if url.endswith("retraction.csv"):
            return _Reply("Not Found", status_code=404)
        return _good_reply(url, timeout)

    almanac_read._clear_cache_for_tests()
    monkeypatch.setattr(almanac_read.requests, "get", _no_retraction)
    assert almanac_read.status("E202")[0] == "not usable"


def test_reader_raises_when_fact_log_is_missing(monkeypatch):
    almanac_read._clear_cache_for_tests()
    monkeypatch.setattr(
        almanac_read.requests,
        "get",
        lambda url, timeout: _Reply("Not Found", status_code=404) if url.endswith("fact.csv") else _good_reply(url, timeout),
    )
    try:
        almanac_read.status("E202")
    except Exception as error:
        assert "fact" in str(error).lower()
    else:
        raise AssertionError("missing fact log should raise")


def test_reader_ignores_retracted_latest_fact_and_uses_next_decision(monkeypatch):
    almanac_read._clear_cache_for_tests()
    fact = """id,svn,kind,value,valid_from,source,reference,seen_at,written_by
f1,E202,operating_status,in service,2026-12-14,broadcast health flag,orbit_gap.json:GSAT0202,2026-12-14T06:00:00Z,job:test
f2,E202,operating_status,not usable,2026-12-16,broadcast health flag,orbit_gap.json:GSAT0202,2026-12-16T06:00:00Z,job:test
"""
    decision = """svn,kind,fact_id,rule,beat,decided_at
E202,operating_status,f1,rule_2_broadcast_health,,2026-12-14T06:00:00Z
E202,operating_status,f2,rule_2_broadcast_health,f1,2026-12-16T06:00:00Z
"""
    retraction = "fact_id,reason,at,by\nf2,bad source,2026-12-16T07:00:00Z,job:test\n"

    def _with_retraction(url, timeout):
        if url.endswith("fact.csv"):
            return _Reply(fact)
        if url.endswith("decision.csv"):
            return _Reply(decision)
        if url.endswith("retraction.csv"):
            return _Reply(retraction)
        if url.endswith("run.csv"):
            return _Reply(RUN_CSV)
        raise AssertionError(url)

    monkeypatch.setattr(almanac_read.requests, "get", _with_retraction)
    assert almanac_read.status("E202")[0] == "in service"


def test_reader_wraps_csv_errors_as_almanac_read_error(monkeypatch):
    almanac_read._clear_cache_for_tests()
    monkeypatch.setattr(almanac_read.requests, "get", _good_reply)
    monkeypatch.setattr(
        almanac_read.logs,
        "read_rows_from_text",
        lambda _text: (_ for _ in ()).throw(csv.Error("bad csv")),
    )
    with pytest.raises(almanac_read.AlmanacReadError) as raised:
        almanac_read.status("E202")
    assert isinstance(raised.value.__cause__, csv.Error)


def test_reader_wraps_sqlite_errors_as_almanac_read_error(monkeypatch):
    almanac_read._clear_cache_for_tests()
    monkeypatch.setattr(almanac_read.requests, "get", _good_reply)
    monkeypatch.setattr(almanac_read, "_schema", lambda: "CREATE TABLE fact(")
    with pytest.raises(almanac_read.AlmanacReadError) as raised:
        almanac_read.status("E202")
    assert isinstance(raised.value.__cause__, sqlite3.Error)


@pytest.mark.parametrize("error_type", [ValueError, KeyError])
def test_reader_wraps_value_and_key_errors_as_almanac_read_error(monkeypatch, error_type):
    almanac_read._clear_cache_for_tests()
    monkeypatch.setattr(
        almanac_read,
        "_load_logs",
        lambda: (_ for _ in ()).throw(error_type("bad payload")),
    )
    with pytest.raises(almanac_read.AlmanacReadError) as raised:
        almanac_read.status("E202")
    assert isinstance(raised.value.__cause__, error_type)
