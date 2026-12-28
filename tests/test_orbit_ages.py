"""Daily orbit ages are written to the archive, from CelesTrak's copy or Space-Track's newer records, both in the Almanac.
No network."""
import csv
import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import requests

from almanac.files import FilesError
from evidence.archive import log_run, read_runs

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import orbit_ages  # noqa: E402

NOW = datetime(2026, 10, 26, 3, 30, tzinfo=timezone.utc)


def epoch(days):
    return (NOW - timedelta(days=days)).replace(tzinfo=None).isoformat()


def track(monkeypatch):
    monkeypatch.setattr(orbit_ages.config, "NAVIK_SATS", {"IRNSS-1B": 39635})
    monkeypatch.setattr(orbit_ages.config, "QZSS_SATS", {"QZS-2": 40547})
    monkeypatch.setattr(orbit_ages.config, "BEIDOU3_SATS", {"BeiDou-3 I1": 44204})
    monkeypatch.setattr(orbit_ages.config, "MEO_SATS", {"GPS": {"GPS IIF-1": 36585}, "GLONASS": {}, "Galileo": {}})


def newer_orbits(monkeypatch, rows=None, note="ok"):
    """The Almanac's file of Space-Track's records: {catalogue number: [days since each record's epoch]}."""
    saved = {"rows": {str(norad): [{"EPOCH": epoch(days)} for days in ages] for norad, ages in (rows or {}).items()},
             "tried": NOW.isoformat(), "fetched": NOW.isoformat(), "refused_until": None, "note": note}
    monkeypatch.setattr(orbit_ages.last_good, "current", {"newer_orbits": saved}.__getitem__)


def by_name(rows):
    return {row["satellite"]: row for row in rows}


def test_statuses_space_track_fallback_and_outcome_json(monkeypatch, tmp_path):
    track(monkeypatch)

    def celestrak_fetch(norads):   # the collector's copy: the only CelesTrak data this job reads
        assert sorted(norads) == [36585, 39635, 40547, 44204]
        return {
            39635: {"EPOCH": epoch(1.9)},
            40547: {"EPOCH": epoch(2.0)},
            44204: {"EPOCH": epoch(3.0)},
        }, {36585, 39635, 40547, 44204}, NOW

    monkeypatch.setattr(orbit_ages.celestrak, "fetch_copy", celestrak_fetch)
    newer_orbits(monkeypatch, {40547: [1.5, 1.0], 44204: [3.5], 39635: [0.1]})   # the last is not old: CelesTrak's stands
    outcome = tmp_path / "outcome.json"

    orbit_ages.run(tmp_path, outcome, now=NOW)

    rows = list(csv.DictReader((tmp_path / "runs" / "orbit-age-by-satellite.csv").open(newline="", encoding="utf-8")))
    named = by_name(rows)
    assert named["IRNSS-1B"]["status"] == "ok" and named["IRNSS-1B"]["source"] == "CelesTrak"
    assert named["QZS-2"]["status"] == "ok" and named["QZS-2"]["source"] == "Space-Track"
    assert named["BeiDou-3 I1"]["status"] == "stale" and named["BeiDou-3 I1"]["source"] == "CelesTrak"
    assert named["GPS IIF-1"]["status"] == "missing" and named["GPS IIF-1"]["source"] == ""
    assert named["IRNSS-1B"]["age_days"] == "1.9"
    assert named["QZS-2"]["age_days"] == "1.0"
    assert named["BeiDou-3 I1"]["age_days"] == "3.0"
    assert named["GPS IIF-1"]["age_days"] == ""

    run_line = read_runs(tmp_path, "orbit-ages")[0]
    assert run_line["result"] == "success"
    assert "4 satellites" in run_line["changed"] and "1 from Space-Track" in run_line["changed"]
    saved = json.loads(outcome.read_text())
    assert not saved["all_fresh"]
    assert saved["line"] == run_line["changed"]
    assert saved["old"] == ["BeiDou-3 I1 3.0 days", "GPS IIF-1 missing"]


def test_space_track_login_refused_is_a_note_not_a_failure(monkeypatch, tmp_path):
    track(monkeypatch)
    monkeypatch.setattr(orbit_ages.celestrak, "fetch_copy", lambda norads: ({39635: {"EPOCH": epoch(2.1)}}, set(norads), NOW))
    newer_orbits(monkeypatch, note="login refused")
    outcome = tmp_path / "outcome.json"

    orbit_ages.run(tmp_path, outcome, now=NOW)

    run_line = read_runs(tmp_path, "orbit-ages")[0]
    assert run_line["result"] == "success"
    assert "Space-Track: login refused" in run_line["changed"]
    assert json.loads(outcome.read_text())["all_fresh"] is False


def test_without_space_tracks_file_the_day_is_still_recorded_and_the_csv_header_is_written_once(monkeypatch, tmp_path):
    track(monkeypatch)
    monkeypatch.setattr(orbit_ages.celestrak, "fetch_copy", lambda norads: ({39635: {"EPOCH": epoch(1.0)}}, set(norads), NOW))
    monkeypatch.setattr(orbit_ages.last_good, "current", lambda name: (_ for _ in ()).throw(FilesError("no such file")))

    orbit_ages.run(tmp_path, tmp_path / "first.json", now=NOW)
    orbit_ages.run(tmp_path, tmp_path / "second.json", now=NOW + timedelta(minutes=1))

    text = (tmp_path / "runs" / "orbit-age-by-satellite.csv").read_text(encoding="utf-8")
    assert text.count(",".join(orbit_ages.ORBIT_AGE_COLUMNS) + "\n") == 1
    assert "Space-Track's newer records not read: no such file" in read_runs(tmp_path, "orbit-ages")[0]["changed"]


def test_a_record_without_its_time_costs_only_space_tracks_records(monkeypatch, tmp_path):
    track(monkeypatch)
    monkeypatch.setattr(orbit_ages.celestrak, "fetch_copy", lambda norads: ({39635: {"EPOCH": epoch(1.0)}}, set(norads), NOW))
    newer_orbits(monkeypatch, {40547: [1.0]})
    orbit_ages.last_good.current("newer_orbits")["rows"]["40547"][0].pop("EPOCH")
    orbit_ages.run(tmp_path, tmp_path / "out.json", now=NOW)
    assert "IRNSS-1B" in (tmp_path / "runs" / "orbit-age-by-satellite.csv").read_text(encoding="utf-8")
    assert "Space-Track's newer records not read" in read_runs(tmp_path, "orbit-ages")[0]["changed"]


def test_celestrak_failure_is_not_fatal(monkeypatch, tmp_path):
    track(monkeypatch)
    monkeypatch.setattr(orbit_ages.celestrak, "fetch_copy",
                        lambda norads: (_ for _ in ()).throw(requests.Timeout("timed out")))
    newer_orbits(monkeypatch)
    outcome = tmp_path / "outcome.json"

    orbit_ages.run(tmp_path, outcome, now=NOW)

    run_line = read_runs(tmp_path, "orbit-ages")[0]
    assert run_line["result"] == "success"
    assert "CelesTrak copy failed:" in run_line["changed"]


def test_the_copy_note_follows_when_the_archive_last_checked_not_when_the_copy_last_changed(monkeypatch, tmp_path):
    track(monkeypatch)
    monkeypatch.setattr(orbit_ages.celestrak, "fetch_copy", lambda norads: ({}, set(), NOW - timedelta(days=1)))   # unchanged for a day
    newer_orbits(monkeypatch)
    log_run(tmp_path, "archive", "archive orbital", (NOW - timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M:%SZ"),
            NOW.strftime("%Y-%m-%dT%H:%M:%SZ"), "ok", "nothing")

    orbit_ages.run(tmp_path, tmp_path / "a.json", now=NOW)
    assert "last checked" not in read_runs(tmp_path, "orbit-ages")[0]["changed"]   # current but unchanged: no note

    log_run(tmp_path, "archive", "archive orbital", (NOW - timedelta(hours=2)).strftime("%Y-%m-%dT%H:%M:%SZ"),
            NOW.strftime("%Y-%m-%dT%H:%M:%SZ"), "ok; 1 skipped: asked less than the site's minimum gap ago", "nothing")
    orbit_ages.run(tmp_path, tmp_path / "b.json", now=NOW + timedelta(hours=5))   # last real check 6 h ago
    assert "CelesTrak copy last checked" in read_runs(tmp_path, "orbit-ages")[1]["changed"]


def test_a_run_that_only_waited_out_a_refusal_is_not_a_check(monkeypatch):
    from scripts import orbit_ages as ages

    rows = [{"job": "archive orbital", "started": "2026-11-19T00:15:00Z", "result": "ok"},
            {"job": "archive orbital", "started": "2026-11-19T02:15:00Z", "result": "ok; 1 waiting out a refusal"},
            {"job": "archive orbital", "started": "2026-11-19T04:15:00Z",
             "result": "ok; 1 skipped: asked less than the site's minimum gap ago"}]
    monkeypatch.setattr(ages, "read_runs", lambda archive, log: rows)
    assert ages._last_orbital_check("archive").hour == 0
    monkeypatch.setattr(ages, "read_runs", lambda archive, log: [])
    assert ages._last_orbital_check("archive") is None   # run() then notes that no check is recorded
