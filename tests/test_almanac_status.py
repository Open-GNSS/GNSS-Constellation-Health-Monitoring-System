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


def isro(svn="I004", in_use="no", when="2026-04-10T00:00:00Z"):
    return [{"entity": svn, "source": settings.ISRO_SOURCE, "valid_from": when, "observed_at": AT, "evidence": json.dumps({
        "file": "registry/declared_use.csv", "svn": svn, "what": "Not operational / Planned to be decommission", "in_use": in_use,
        "when": "10 Apr 2026", "source_name": "ISRO, Satellites launched so far (list of 10 Apr 2026)",
        "source_link": "https://www.isro.gov.in/list.pdf"})}]


def test_the_operators_own_list_says_a_quiet_satellite_is_not_usable():
    """The founder, 25 Dec 2026, on IRNSS-1D: ISRO says it is not operational, so that is what we show."""
    _, decisions = evaluate({**inputs("I004", "IRNSS-1D"), "declared": isro()})
    status_ = decisions[settings.STATUS_KIND]
    assert (status_["value"], status_["rule"], status_["valid_from"]) == ("not usable", "rule_3_operator_list", "2026-04-10T00:00:00Z")
    assert decisions[settings.LIFECYCLE_KIND]["value"] == "unknown"   # planned to be decommissioned is not decommissioned


def test_a_changed_row_of_the_list_renews_the_decision_and_the_same_row_does_not():
    """The card quotes the row: ISRO's next list, saying the same, must bring its own date and link."""
    context = {**settings.RULE_TABLES, "sources": settings.SOURCES, "tracked": ["I004"], "observed_at": AT}
    first, _ = evaluate({**inputs("I004", "IRNSS-1D"), "declared": isro()})
    status_ = next(row for row in first if row["kind"] == settings.STATUS_KIND)
    held = {"id": 7, "value": "not usable", "rule": "rule_3_operator_list", "rule_version": settings.RULE_VERSION,
            "valid_from": status_["valid_from"], "since": status_["valid_from"], "evidence": status_["evidence"]}

    def again(evidence):
        rows = [{**status_, "id": 9, "evidence": evidence}]
        return [row for row in decider.decide(rows, {settings.STATUS_KIND: {"I004": held}}, context) if row["kind"] == settings.STATUS_KIND]

    assert not again(status_["evidence"])
    assert again(status_["evidence"].replace("10 Apr 2026", "9 Oct 2026"))[0]["supersedes"] == 7


@pytest.mark.parametrize("held, start", [
    (("in service", "2026-12-16T00:00:00Z"), AT),                       # it worked until now: not usable from now, not April
    (("not usable", "2026-12-20T00:00:00Z"), "2026-12-20T00:00:00Z"),   # flagged unhealthy since the 20th, then quiet
    (("unknown", "2026-12-16T00:00:00Z"), "2026-04-10T00:00:00Z")])     # nothing else is known: the list's own date
def test_the_lists_date_never_reaches_back_over_a_status_held_since(held, start):
    context = {**settings.RULE_TABLES, "sources": settings.SOURCES, "tracked": ["I004"], "observed_at": AT}
    rows, _ = evaluate({**inputs("I004", "IRNSS-1D"), "declared": isro()})
    value, since = held
    now = {"id": 7, "value": value, "rule": "rule_3_broadcast_health", "rule_version": settings.RULE_VERSION,
           "valid_from": since, "since": since, "evidence": "health=1"}
    decided = decider.decide([{**row, "id": i} for i, row in enumerate(rows, 1)], {settings.STATUS_KIND: {"I004": now}}, context)
    row = next(row for row in decided if row["kind"] == settings.STATUS_KIND)
    assert (row["value"], row["rule"], row["valid_from"]) == ("not usable", "rule_3_operator_list", start)


def test_a_message_the_satellite_sends_after_the_list_says_more_than_the_list():
    _, decisions = evaluate({**inputs("I004", "IRNSS-1D", health=0), "declared": isro()})
    status_ = decisions[settings.STATUS_KIND]
    assert (status_["value"], status_["rule"]) == ("in service", "rule_3_broadcast_health")
    assert [row["role"] for row in status_["inputs"]] == ["won", "beat"]   # the list stays in the record


def test_a_satellite_the_list_says_works_gets_no_status_from_it():
    """ISRO calls messaging satellites operational; that says nothing of their navigation signal."""
    _, decisions = evaluate({**inputs("I004", "IRNSS-1D"), "declared": isro(in_use="yes")})
    assert decisions[settings.STATUS_KIND]["value"] == "unknown"
    rows, _ = evaluate({**inputs("I005", "IRNSS-1E"), "declared": isro()})
    assert not rows   # one we do not follow
