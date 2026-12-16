"""System totals use Almanac operating status (in service/not usable only)."""

import pytest

from ui import data, system_summary


def _status(value):
    return (
        value,
        {"source": "test source", "seen_at": "2026-12-16T06:00:00Z"},
        {"rule": "test"},
    )


def _gap(names, prefix):
    return {
        "day": "2026-12-15",
        "broadcast_newest": {prefix: "2026-12-15T06:00:00Z"},
        "broadcast_source": {prefix: "IGS daily file"},
        "satellites": [{"satellite": name, "health": 0, "signal_id": f"{prefix}00"} for name in names],
    }


def test_summary_counts_only_in_service_and_not_usable_and_tracks_unknown(monkeypatch):
    result = data.load("NavIC", 90)
    names = [str(row["Satellite"]) for _, row in result["health"].iterrows()] + list(result["set_aside"])
    statuses = {name: _status("in service") for name in names}
    statuses[names[0]] = _status("not usable")
    statuses[names[1]] = _status("retired")
    statuses[names[2]] = _status("testing")
    statuses[names[3]] = _status("unknown")
    monkeypatch.setattr(system_summary.almanac_read, "statuses", lambda constellation: (statuses, True))

    summary = system_summary.summary("NavIC", result, _gap(names, "I"))

    assert summary["total"] == sum(statuses[name][0] in ("in service", "not usable") for name in names)
    assert summary["unknown"] == 1
    assert summary["healthy"] == sum(
        sat["placed"] and sat["operating_status"] == "in service" for sat in summary["sats"]
    )
    assert all(
        not sat["ok"] for sat in summary["sats"] if sat["operating_status"] != "in service"
    )


def test_whole_adds_totals_and_unknown_from_parts(monkeypatch):
    monkeypatch.setattr(system_summary.systems, "SYSTEMS", {"Test": ("Part A", "Part B")})
    monkeypatch.setattr(system_summary.systems, "part_name", lambda part: part)

    part_a = {
        "name": "Part A",
        "sats": [],
        "flag_agrees": (0, 0),
        "burn_record": None,
        "healthy": 3,
        "total": 5,
        "unknown": 1,
        "settling": {},
        "checked": 0,
        "broadcast_newest": None,
        "broadcast_source": None,
        "flagged_healthy": None,
        "score": None,
        "score_parts": [],
    }
    part_b = {
        **part_a,
        "name": "Part B",
        "healthy": 4,
        "total": 6,
        "unknown": 2,
    }

    whole = system_summary.whole("Test", [part_a, part_b])
    assert whole["healthy"] == 7
    assert whole["total"] == 11
    assert whole["unknown"] == 3


def test_summary_treats_no_data_only_statuses_as_read(monkeypatch):
    result = data.load("NavIC", 90)
    names = [str(row["Satellite"]) for _, row in result["health"].iterrows()] + list(result["set_aside"])
    statuses = {name: _status("no data") for name in names}
    monkeypatch.setattr(system_summary.almanac_read, "statuses", lambda _constellation: (statuses, True))

    summary = system_summary.summary("NavIC", result, _gap(names, "I"))

    assert summary["almanac_read"] is True
    assert all(sat["operating_line"] == "No data" for sat in summary["sats"])


def test_summary_marks_almanac_not_read_without_in_service_claims(monkeypatch):
    result = data.load("NavIC", 90)
    names = [str(row["Satellite"]) for _, row in result["health"].iterrows()] + list(result["set_aside"])
    monkeypatch.setattr(system_summary.almanac_read, "statuses", lambda _constellation: ({}, False))
    summary = system_summary.summary("NavIC", result, _gap(names, "I"))

    assert summary["almanac_read"] is False
    assert summary["total"] == len(summary["sats"])
    assert all(sat["operating_status"] is None for sat in summary["sats"])
    assert all(sat["operating_line"] == "Almanac not read" for sat in summary["sats"])


def test_summary_does_not_swallow_unexpected_status_errors(monkeypatch):
    result = data.load("NavIC", 90)
    names = [str(row["Satellite"]) for _, row in result["health"].iterrows()] + list(result["set_aside"])

    monkeypatch.setattr(
        system_summary.almanac_read,
        "statuses",
        lambda _constellation: (_ for _ in ()).throw(ValueError("bad test input")),
    )

    with pytest.raises(ValueError):
        system_summary.summary("NavIC", result, _gap(names, "I"))
