"""Operating-status rule order and decisions for Almanac v1."""

from analysis import commissioning
from almanac import status as almanac_status


SEEN_AT = "2026-12-16T06:00:00Z"
WRITTEN_BY = "job:test-run-1"


def _dashboard(svn, name):
    return {"svn": svn, "dashboard_name": name}


def _satellite(svn, signal_id_now):
    return {"svn": svn, "signal_id_now": signal_id_now}


def _catalogue(svn, operations_ended):
    return {"svn": svn, "operations_ended": operations_ended}


def _decision_of(decisions, svn):
    return next(row for row in decisions if row["svn"] == svn)


def test_rule_1_left_out_wins_and_can_set_reason_status():
    facts, decisions = almanac_status.evaluate_statuses(
        dashboard_rows=[_dashboard("J001", "QZS-1 (Michibiki-1)")],
        left_out_rows=[{"svn": "J001", "reason": "spare while replacement is in service"}],
        orbit_gap_payload={"satellites": [{"satellite": "QZS-1 (Michibiki-1)", "health": 0, "signal_id": "J01"}]},
        stage_by_satellite={},
        satellites_rows=[],
        catalogue_rows=[],
        seen_at=SEEN_AT,
        written_by=WRITTEN_BY,
    )

    values = {row["value"] for row in facts if row["svn"] == "J001"}
    assert values == {"spare", "in service"}
    decision = _decision_of(decisions, "J001")
    assert decision["rule"] == "rule_1_left_out"


def test_left_out_reason_not_in_service_is_not_inferred_as_in_service():
    facts, decisions = almanac_status.evaluate_statuses(
        dashboard_rows=[_dashboard("E202", "GSAT0202")],
        left_out_rows=[{"svn": "E202", "reason": "not in service"}],
        orbit_gap_payload={"satellites": [{"satellite": "GSAT0202", "health": 0, "signal_id": "E14"}]},
        stage_by_satellite={},
        satellites_rows=[],
        catalogue_rows=[],
        seen_at=SEEN_AT,
        written_by=WRITTEN_BY,
    )
    values = {row["value"] for row in facts if row["svn"] == "E202"}
    assert "in service" in values
    assert _decision_of(decisions, "E202")["rule"] == "rule_1_left_out"
    assert next(row["value"] for row in facts if row["id"] == _decision_of(decisions, "E202")["fact_id"]) == "retired"


def test_rule_2_broadcast_health_sets_in_service_or_not_usable():
    facts, decisions = almanac_status.evaluate_statuses(
        dashboard_rows=[_dashboard("E201", "GSAT0201"), _dashboard("E202", "GSAT0202")],
        left_out_rows=[],
        orbit_gap_payload={"satellites": [
            {"satellite": "GSAT0201", "health": 0, "signal_id": "E01"},
            {"satellite": "GSAT0202", "health": 130, "signal_id": "E14"},
        ]},
        stage_by_satellite={},
        satellites_rows=[],
        catalogue_rows=[],
        seen_at=SEEN_AT,
        written_by=WRITTEN_BY,
    )

    by_svn = {row["svn"]: row["value"] for row in facts}
    assert by_svn["E201"] == "in service"
    assert by_svn["E202"] == "not usable"
    assert _decision_of(decisions, "E201")["rule"] == "rule_2_broadcast_health"
    assert _decision_of(decisions, "E202")["rule"] == "rule_2_broadcast_health"


def test_rule_3_commissioning_stage_marks_testing():
    facts, decisions = almanac_status.evaluate_statuses(
        dashboard_rows=[_dashboard("I012", "NVS-03")],
        left_out_rows=[],
        orbit_gap_payload={"satellites": []},
        stage_by_satellite={"NVS-03": commissioning.ON_ITS_WAY},
        satellites_rows=[],
        catalogue_rows=[],
        seen_at=SEEN_AT,
        written_by=WRITTEN_BY,
    )

    assert [row["value"] for row in facts if row["svn"] == "I012"] == ["testing"]
    assert _decision_of(decisions, "I012")["rule"] == "rule_3_commissioning"


def test_rule_4_no_signal_id_and_catalogue_operations_ended_marks_retired():
    facts, decisions = almanac_status.evaluate_statuses(
        dashboard_rows=[_dashboard("E104", "GSAT0104")],
        left_out_rows=[],
        orbit_gap_payload={"satellites": []},
        stage_by_satellite={},
        satellites_rows=[_satellite("E104", "")],
        catalogue_rows=[_catalogue("E104", "2014 May 27")],
        seen_at=SEEN_AT,
        written_by=WRITTEN_BY,
    )

    assert [row["value"] for row in facts if row["svn"] == "E104"] == ["retired"]
    assert _decision_of(decisions, "E104")["rule"] == "rule_4_no_signal_and_ops_ended"


def test_silent_in_daily_file_is_unknown_when_no_other_rule_applies():
    facts, decisions = almanac_status.evaluate_statuses(
        dashboard_rows=[_dashboard("I002", "IRNSS-1B")],
        left_out_rows=[],
        orbit_gap_payload={"satellites": [
            {"satellite": "IRNSS-1B", "health": None, "note": "not in the day's broadcast file", "signal_id": "I01"}
        ]},
        stage_by_satellite={},
        satellites_rows=[],
        catalogue_rows=[],
        seen_at=SEEN_AT,
        written_by=WRITTEN_BY,
    )

    assert [row["value"] for row in facts if row["svn"] == "I002"] == ["unknown"]
    assert _decision_of(decisions, "I002")["rule"] == "rule_5_unknown"


def test_nothing_known_is_unknown():
    facts, decisions = almanac_status.evaluate_statuses(
        dashboard_rows=[_dashboard("G080", "NAVSTAR 83")],
        left_out_rows=[],
        orbit_gap_payload={},
        stage_by_satellite={},
        satellites_rows=[],
        catalogue_rows=[],
        seen_at=SEEN_AT,
        written_by=WRITTEN_BY,
    )

    assert [row["value"] for row in facts if row["svn"] == "G080"] == ["unknown"]
    assert _decision_of(decisions, "G080")["rule"] == "rule_5_unknown"


def test_disagreement_is_kept_and_decision_records_what_it_beat():
    facts, decisions = almanac_status.evaluate_statuses(
        dashboard_rows=[_dashboard("J001", "QZS-1 (Michibiki-1)")],
        left_out_rows=[{"svn": "J001", "reason": "retired"}],
        orbit_gap_payload={"satellites": [{"satellite": "QZS-1 (Michibiki-1)", "health": 0, "signal_id": "J01"}]},
        stage_by_satellite={},
        satellites_rows=[],
        catalogue_rows=[],
        seen_at=SEEN_AT,
        written_by=WRITTEN_BY,
    )

    own = [row for row in facts if row["svn"] == "J001"]
    assert {row["value"] for row in own} == {"retired", "in service"}
    decision = _decision_of(decisions, "J001")
    assert decision["rule"] == "rule_1_left_out"
    assert decision["beat"]
