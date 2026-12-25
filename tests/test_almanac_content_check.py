"""What must hold in the record after every update (almanac/content_check.py)."""
from copy import deepcopy

import pytest

from almanac import content_check, facts, settings


def good():
    said = [{"entity": row["entity"], "kind": row["kind"], "value": row["value"], "source": "ISRO", "evidence": row["evidence"]}
            for kind in facts.FACTS for row in facts.approved(kind).values()]
    status = [{"entity": svn, "kind": kind, "value": "unknown"} for svn in ("G001", "I003") for kind in settings.RULE_TABLES]
    return {"satellites": [{"svn": "G001", "prn": "G01", "norad": "1", "cospar": "a"},
                           {"svn": "I003", "prn": "I03", "norad": "2", "cospar": "b"}], "decisions": said + status}


def wrong(snapshot):
    return content_check.problems(snapshot, {"G001", "I003"}, {"G001", "I003"})


def test_a_whole_record_has_no_problem():
    assert wrong(good()) == []


def _drop(snap, **which):
    snap["decisions"] = [row for row in snap["decisions"] if any(row[key] != value for key, value in which.items())]


def test_a_stand_in_whose_satellite_now_has_its_igs_number_stays_in_the_record_and_is_no_fault():
    """The record is append-only: I-101228 stays written, with its catalogue number, when the IGS file lists it as I012."""
    snap = good()
    snap["satellites"].append({"svn": "I-101228", "prn": None, "norad": "2", "cospar": "b"})
    assert wrong(snap) == []


@pytest.mark.parametrize("spoil,says", [
    (lambda s: s["decisions"].append(dict(s["decisions"][-1])), "I003 has 2 current values of lifecycle_phase"),
    (lambda s: _drop(s, entity="G001", kind="operating_status"), "G001 has no operating_status"),
    (lambda s: s["satellites"][1].update(prn="G01"), "PRN G01 is held by 2 satellites"),
    (lambda s: s["satellites"][1].update(norad="1"), "NORAD 1 is held by 2 satellites"),
    (lambda s: s["decisions"][0].update(evidence=None), "has no source or no evidence"),
    (lambda s: s["satellites"].pop(0), "G001 is in the registry and not in the record"),
    (lambda s: _drop(s, entity="I003", kind="declared_use"), "I003 declared_use: None held, 'Operational for Messaging"),
])
def test_each_thing_that_can_be_wrong_is_named(spoil, says):
    snap = deepcopy(good())
    spoil(snap)
    assert any(says in line for line in wrong(snap)), wrong(snap)
