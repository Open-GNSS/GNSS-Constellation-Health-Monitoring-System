"""Rule ordering, independent origins, unknowns and append-only supersession."""
import pytest

from almanac import decider, settings

AT = "2026-12-16T06:00:00Z"


def context():
    return {**settings.RULE_TABLES, "sources": [dict(row) for row in settings.SOURCES],
            "tracked": ["G001"], "observed_at": AT}


def assertion(id=1, source=settings.LEFT_OUT_SOURCE, value="retired", observed_at=AT):
    return {"id": id, "entity": "G001", "kind": settings.STATUS_KIND, "source": source,
            "value": value, "observed_at": observed_at, "valid_from": "2026-12-01T00:00:00Z"}


def status_decision(rows, current=None, tables=None):
    return next(row for row in decider.decide(rows, current or {}, tables or context())
                if row["kind"] == settings.STATUS_KIND)


def test_every_assertion_has_a_role_and_winner_uses_rule_words():
    rows = [assertion(), assertion(2, value="spare"), assertion(3, settings.BROADCAST_SOURCE, "in service"),
            assertion(4, settings.CATALOGUE_SOURCE)]
    result = status_decision(rows)
    assert {row["assertion"]: row["role"] for row in result["inputs"]} == {1: "won", 2: "beat", 3: "contradicts", 4: "confirms"}
    assert result["inputs"][0]["why"] == settings.STATUS_RULES[0][2]
    assert all(row["why"] for row in result["inputs"])


def test_same_origin_beats_even_a_different_source_with_a_different_value():
    tables = context()
    broadcast = next(row for row in tables["sources"] if row["id"] == settings.BROADCAST_SOURCE)
    broadcast["origin"] = tables["sources"][0]["origin"]
    result = status_decision([assertion(), assertion(2, settings.BROADCAST_SOURCE, "in service")], tables=tables)
    assert result["inputs"][1]["role"] == "beat"


def test_lowest_rank_then_newest_observation_then_lowest_id():
    rows = [assertion(1, observed_at="2026-12-15T00:00:00Z"), assertion(9), assertion(4),
            assertion(2, settings.BROADCAST_SOURCE, observed_at="2026-12-17T00:00:00Z")]
    result = status_decision(list(reversed(rows)))
    assert next(row["assertion"] for row in result["inputs"] if row["role"] == "won") == 4
    assert result["valid_from"] == "2026-12-01T00:00:00Z"
    assert result == status_decision(rows)


def test_unknown_has_no_inputs_and_uses_newest_run_observation_for_both_kinds():
    tables = context()
    tables["tracked"].append("E001")
    rows = [assertion(observed_at="2026-12-17T00:00:00Z")]
    result = [row for row in decider.decide(rows, {}, tables) if row["entity"] == "E001"]
    assert len(result) == 2
    assert all(row["value"] == "unknown" and row["inputs"] == [] and row["supersedes"] is None for row in result)
    assert all(row["valid_from"] == "2026-12-17T00:00:00Z" for row in result)
    assert {row["rule"] for row in result} == {"rule_6_unknown", settings.LIFECYCLE_RULES[-1][0]}
    assert all(row["value"] == "unknown" for row in decider.decide([], {}, context()))


def test_no_decision_when_value_and_rule_are_unchanged():
    first = decider.decide([assertion()], {}, context())
    current = {row["kind"]: {row["entity"]: {**row, "id": i}} for i, row in enumerate(first, 10)}
    assert decider.decide([assertion(99)], current, context()) == []


def test_changed_value_supersedes_current_id():
    current = {settings.STATUS_KIND: {"G001": {"id": 42, "value": "spare", "rule": "rule_1_left_out"}}}
    result = status_decision([assertion()], current)
    assert result["supersedes"] == 42 and result["value"] == "retired"


def test_changed_rule_with_same_value_also_supersedes_current_id():
    current = {settings.STATUS_KIND: {"G001": {"id": 42, "value": "retired", "rule": "rule_5_no_signal_and_ops_ended"}}}
    assert status_decision([assertion()], current)["supersedes"] == 42


def test_persons_explicit_unknown_obeys_api_no_winner_check():
    result = status_decision([assertion(value="unknown"), assertion(2, settings.BROADCAST_SOURCE, "in service")])
    assert result["value"] == "unknown"
    assert result["rule"] == "rule_1_left_out"
    assert len(result["inputs"]) == 2
    assert not any(row["role"] == "won" for row in result["inputs"])


def test_lifecycle_puts_our_commissioning_check_before_the_broadcast_flag_and_status_does_not():
    """A new satellite broadcasts (often flagged unhealthy) while it is still moving to its slot: its status follows
    the operator's flag, but its lifecycle phase is commissioning, not operational."""
    rows = []
    for id, kind, source, value in [(1, settings.STATUS_KIND, settings.BROADCAST_SOURCE, "not usable"),
                                    (2, settings.STATUS_KIND, settings.COMMISSIONING_SOURCE, "testing"),
                                    (3, settings.LIFECYCLE_KIND, settings.BROADCAST_SOURCE, "operational"),
                                    (4, settings.LIFECYCLE_KIND, settings.COMMISSIONING_SOURCE, "commissioning")]:
        rows.append({**assertion(id, source, value), "kind": kind})
    decided = {row["kind"]: row for row in decider.decide(rows, {}, context())}
    assert decided[settings.STATUS_KIND]["value"] == "not usable"
    assert decided[settings.LIFECYCLE_KIND]["value"] == "commissioning"
    assert decided[settings.LIFECYCLE_KIND]["rule"] == "lifecycle_2_commissioning"


def test_within_one_rank_the_newest_observation_wins_then_the_lowest_id():
    rows = [assertion(5, settings.BROADCAST_SOURCE, "in service", "2026-12-15T00:00:00Z"),
            assertion(9, settings.BROADCAST_SOURCE, "not usable", "2026-12-16T00:00:00Z"),
            assertion(7, settings.BROADCAST_SOURCE, "in service", "2026-12-16T00:00:00Z")]
    won = next(row for row in status_decision(rows)["inputs"] if row["role"] == "won")
    assert won["assertion"] == 7


@pytest.mark.parametrize("kind,higher,lower", [
    (settings.STATUS_KIND, settings.LEFT_OUT_SOURCE, settings.BROADCAST_SOURCE),
    (settings.STATUS_KIND, settings.BROADCAST_SOURCE, settings.COMMISSIONING_SOURCE),
    (settings.STATUS_KIND, settings.COMMISSIONING_SOURCE, settings.CATALOGUE_SOURCE),
    (settings.LIFECYCLE_KIND, settings.LEFT_OUT_SOURCE, settings.COMMISSIONING_SOURCE),
    (settings.LIFECYCLE_KIND, settings.COMMISSIONING_SOURCE, settings.BROADCAST_SOURCE),
    (settings.LIFECYCLE_KIND, settings.BROADCAST_SOURCE, settings.CATALOGUE_SOURCE),
])
def test_each_rule_outranks_the_next_in_written_order(kind, higher, lower):
    rows = [{**assertion(1, lower, "a"), "kind": kind}, {**assertion(2, higher, "b"), "kind": kind}]
    decided = next(row for row in decider.decide(rows, {}, context()) if row["kind"] == kind)
    assert decided["value"] == "b"



def test_a_new_rule_version_re_decides_even_when_value_and_rule_are_unchanged():
    first = decider.decide([assertion()], {}, context())
    current = {row["kind"]: {row["entity"]: {**row, "id": i}} for i, row in enumerate(first, 10)}
    newer = {**context(), "rule_version": str(int(settings.RULE_VERSION) + 1)}
    again = decider.decide([assertion(99)], current, newer)
    assert again and all(row["rule_version"] == newer["rule_version"] and row["supersedes"] in (10, 11) for row in again)


def test_a_new_notice_or_rule_with_the_same_word_never_moves_the_start():
    """25 Dec: 122 satellites read "in service from 25 Dec" after a rule change; their unbroken record starts 16 Dec."""
    held = {"id": 7, "value": "in service", "rule": "rule_3_broadcast_health", "rule_version": "3",
            "valid_from": "2026-12-25T05:59:00Z", "since": "2026-12-16T00:00:00Z"}
    row = {**assertion(1, settings.BROADCAST_LIVE_SOURCE, "in service"), "valid_from": "2026-12-25T08:00:00Z"}
    result = status_decision([row], {settings.STATUS_KIND: {"G001": held}})
    assert (result["valid_from"], result["supersedes"]) == ("2026-12-16T00:00:00Z", 7)


def test_a_start_already_right_is_left_alone_and_a_wrong_one_is_put_right_once():
    row = {**assertion(1, settings.BROADCAST_LIVE_SOURCE, "in service"), "valid_from": "2026-12-25T08:00:00Z"}
    held = {"id": 7, "value": "in service", "rule": "rule_3_broadcast_health", "rule_version": settings.RULE_VERSION,
            "valid_from": "2026-12-25T05:59:00Z", "since": "2026-12-16T00:00:00Z"}
    decide = lambda now: [d for d in decider.decide([row], {settings.STATUS_KIND: {"G001": now}}, context())   # noqa: E731
                          if d["kind"] == settings.STATUS_KIND]
    assert [d["valid_from"] for d in decide(held)] == ["2026-12-16T00:00:00Z"]
    assert decide({**held, "valid_from": "2026-12-16T00:00:00Z"}) == []


def test_a_changed_word_starts_when_its_own_source_says():
    held = {"id": 7, "value": "not usable", "rule": "rule_3_broadcast_health", "rule_version": settings.RULE_VERSION,
            "valid_from": "2026-12-20T00:00:00Z", "since": "2026-12-16T00:00:00Z"}
    row = {**assertion(1, settings.BROADCAST_LIVE_SOURCE, "in service"), "valid_from": "2026-12-25T08:00:00Z"}
    assert status_decision([row], {settings.STATUS_KIND: {"G001": held}})["valid_from"] == "2026-12-25T08:00:00Z"


def test_no_data_keeps_its_start_too():
    held = {"id": 7, "value": "unknown", "rule": "rule_6_unknown", "rule_version": settings.RULE_VERSION,
            "valid_from": "2026-12-25T00:00:00Z", "since": "2026-12-16T00:00:00Z"}
    assert status_decision([], {settings.STATUS_KIND: {"G001": held}})["valid_from"] == "2026-12-16T00:00:00Z"
