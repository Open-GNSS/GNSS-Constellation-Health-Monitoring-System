"""The draft's eight status cases, now expressed as assertions and decisions."""

import hashlib
import json

import pytest

from analysis import commissioning
from almanac import decider, settings, status

AT = "2026-12-16T06:00:00Z"
DAY = "2026-12-15"


def inputs(svn="E201", name="GSAT0201", *, health=None, reason=None, stage=None, ended=None, signal=""):
    return {"dashboard_rows": [{"svn": svn, "dashboard_name": name}],
            "left_out_rows": [] if reason is None else [{"svn": svn, "reason": reason}],
            "satellites_rows": [{"svn": svn, "signal_id_now": signal}],
            "catalogue_rows": [] if ended is None else [{"svn": svn, "operations_ended": ended}],
            "registry_commit_time": AT, "observed_at": AT,
            "orbit_gap_bytes": json.dumps({"day": DAY, "satellites": [
                {"satellite": name, "health": health, "signal_id": svn[0] + "01"}]}).encode(),
            "commissioning": {} if stage is None else {name: {"stage": stage, "observed_at": "2026-12-14T12:34:56.123"}}}


def evaluate(data):
    rows = status.assertions(data)
    context = {**settings.RULE_TABLES, "sources": settings.SOURCES,
               "tracked": [row["svn"] for row in data["dashboard_rows"]], "observed_at": AT}
    decisions = decider.decide([{**row, "id": index} for index, row in enumerate(rows, 1)], {}, context)
    return rows, {row["kind"]: row for row in decisions}


def test_rule_1_left_out_wins_and_can_set_reason_status():
    rows, decisions = evaluate(inputs("J001", "QZS-1", health=0, reason="spare while replacement is in service"))
    assert {row["value"] for row in rows if row["kind"] == settings.STATUS_KIND} == {"spare", "in service"}
    assert decisions[settings.STATUS_KIND]["rule"] == "rule_1_left_out"
    assert decisions[settings.STATUS_KIND]["value"] == "spare"
    assert decisions[settings.LIFECYCLE_KIND]["value"] == "spare"


def test_left_out_reason_not_in_service_is_not_inferred_as_in_service():
    rows, decisions = evaluate(inputs(reason="not in service", health=0))
    assert "in service" in {row["value"] for row in rows}
    assert decisions[settings.STATUS_KIND]["value"] == "retired"
    assert decisions[settings.STATUS_KIND]["rule"] == "rule_1_left_out"


@pytest.mark.parametrize("health,value", [(0, "in service"), (130, "not usable")])
def test_rule_3_broadcast_health_sets_in_service_or_not_usable(health, value):
    data = inputs(health=health)
    rows, decisions = evaluate(data)
    assert decisions[settings.STATUS_KIND]["value"] == value
    assert decisions[settings.STATUS_KIND]["rule"] == "rule_3_broadcast_health"
    assert decisions[settings.LIFECYCLE_KIND]["value"] == "operational"
    assert all(row["valid_from"] == row["observed_at"] == DAY + "T00:00:00Z" for row in rows)
    assert all(row["evidence_sha256"] == hashlib.sha256(data["orbit_gap_bytes"]).hexdigest() for row in rows)
    assert all(all(word in row["evidence"] for word in ("orbit_gap.json", DAY, "GSAT0201", "healthy")) for row in rows)
    assert all(row["basis"] == "reported" and row["valid_to"] is None for row in rows)


@pytest.mark.parametrize("stage,phase", [(commissioning.ON_ITS_WAY, "drifting to slot"),
                                         (commissioning.NEWLY_PARKED, "commissioning")])
def test_rule_4_commissioning_stage_marks_testing(stage, phase):
    rows, decisions = evaluate(inputs("I012", "NVS-03", stage=stage))
    assert decisions[settings.STATUS_KIND]["value"] == "testing"
    assert decisions[settings.STATUS_KIND]["rule"] == "rule_4_commissioning"
    assert decisions[settings.LIFECYCLE_KIND]["value"] == phase
    assert all(row["observed_at"] == "2026-12-14T12:34:56Z" and row["basis"] == "measured" for row in rows)


def test_rule_4_no_signal_id_and_catalogue_operations_ended_marks_retired():
    rows, decisions = evaluate(inputs("E104", "GSAT0104", ended="2014 May 27"))
    assert all(row["value"] == "retired" for row in rows)
    assert all(row["valid_from"] == "2014-05-27T00:00:00Z" and row["observed_at"] == AT for row in rows)
    assert all(row["source"] == settings.CATALOGUE_SOURCE and row["basis"] == "reported" for row in rows)
    assert decisions[settings.STATUS_KIND]["rule"] == "rule_5_no_signal_and_ops_ended"


def test_silent_in_daily_file_is_unknown_when_no_other_rule_applies():
    data = inputs("I002", "IRNSS-1B")
    payload = json.loads(data["orbit_gap_bytes"])
    payload["satellites"][0]["note"] = "not in the day's broadcast file"
    data["orbit_gap_bytes"] = json.dumps(payload).encode()
    rows, decisions = evaluate(data)
    assert rows == []
    assert all(row["value"] == "unknown" and row["inputs"] == [] for row in decisions.values())


def test_nothing_known_is_unknown():
    data = inputs("G080", "NAVSTAR 83")
    data["orbit_gap_bytes"] = b'{}'
    rows, decisions = evaluate(data)
    assert rows == []
    assert decisions[settings.STATUS_KIND]["rule"] == "rule_6_unknown"
    assert decisions[settings.STATUS_KIND]["value"] == "unknown"


def test_disagreement_is_kept_and_decision_records_every_input():
    rows, decisions = evaluate(inputs("J001", "QZS-1", reason="retired", health=0))
    assert {row["value"] for row in rows if row["kind"] == settings.STATUS_KIND} == {"retired", "in service"}
    assert [row["role"] for row in decisions[settings.STATUS_KIND]["inputs"]] == ["won", "contradicts"]


@pytest.mark.parametrize("reason,value,phase", [
    ("testing", "testing", "commissioning"), ("not usable", "not usable", None),
    ("unknown", "unknown", None), ("no longer in service", "retired", "retired"),
    ("out of service", "retired", "retired"), ("decommissioned", "retired", "retired"),
    ("clocks failed", None, None),                       # states no status: no guess, the other rules decide
    ("retired after testing", "retired", "retired"),     # the phrase that comes first in the text
    ("spare, earlier not usable", "spare", "spare"),
])
def test_reviewed_reason_status_and_lifecycle(reason, value, phase):
    rows = status.assertions(inputs(reason=reason))
    assert [row["value"] for row in rows if row["kind"] == settings.STATUS_KIND] == ([] if value is None else [value])
    assert [row["value"] for row in rows if row["kind"] == settings.LIFECYCLE_KIND] == ([] if phase is None else [phase])
    assert all(row["basis"] == "person" and row["observed_at"] == AT for row in rows)


@pytest.mark.parametrize("signal,ended", [("E01", "2014 May 27"), ("", "*"), ("", "")])
def test_retirement_requires_both_no_signal_and_an_end_date(signal, ended):
    assert status.assertions(inputs(signal=signal, ended=ended)) == []


def test_assertions_are_deterministic_and_ref_names_are_unique():
    data = inputs(reason="spare", health=130, stage=commissioning.NEWLY_PARKED, ended="2014 May 27")
    first = status.assertions(data)
    assert first == status.assertions(data)
    assert len({row["ref"] for row in first}) == len(first)
    assert all(row["ref"] == f"{row['entity']}/{row['kind']}/{row['source']}" for row in first)


def test_hash_is_of_original_file_bytes_and_not_reserialized_json():
    data = inputs(health=0)
    first = status.assertions(data)
    data["orbit_gap_bytes"] += b'\n'
    second = status.assertions(data)
    assert first[0]["evidence_sha256"] != second[0]["evidence_sha256"]


@pytest.mark.parametrize("health,value", [(1, "in service"), (16, "in service"), (32, "not usable"), (2, None)])
def test_qzss_keeps_the_drafts_signal_health_interpretation(health, value):
    rows = status.assertions(inputs("J001", "QZS-1", health=health))
    assert [row["value"] for row in rows if row["kind"] == settings.STATUS_KIND] == ([] if value is None else [value])
