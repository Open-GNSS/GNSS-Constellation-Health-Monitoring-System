"""Risk card on Overview: words, planes per view, escaping, and the golden snapshot fixture."""
import json
import re
from pathlib import Path

from almanac import decider, settings
from ui import almanac_risk

from tests.test_almanac_risk import AT, golden_inputs, evidence, rows

FIXTURE = Path(__file__).parent / "fixtures" / "almanac_risk_snapshot.json"
FORBIDDEN = re.compile(
    r"\b(S[0-6]|P[0-3]|C1|risk_[0-9]|operating_status|design_life|evidence_sha256|used_fraction)\b")


def _reading(snapshot):
    return {"snapshot": snapshot, "live": True, "error": None, "age_seconds": 0}


def build_snapshot():
    """Registry golden inputs, risk assertions, and decider-shaped risk decisions for preview."""
    data = golden_inputs()
    built = rows(data)
    snap = data["snapshot"]
    assertions = [{**row, "id": index} for index, row in enumerate(built.values(), 1)]
    context = {"risk": settings.RISK_RULES, "tracked": [], "observed_at": AT, "sources": settings.SOURCES,
               "rule_version": settings.RULE_VERSION}
    risk_decisions = decider.decide(assertions, {}, context)
    by_entity = {row["entity"]: row for row in assertions}
    decisions = list(snap.get("decisions") or [])
    for row in risk_decisions:
        winner = by_entity.get(row["entity"])
        why = ""
        if winner:
            findings = evidence(winner).get("findings") or []
            if findings:
                why = findings[0]["says"]
        decisions.append({**row, "evidence": winner["evidence"] if winner else None, "why": why})
    snap = {**snap, "schema": "almanac-snapshot/1", "decisions": decisions}
    return snap


def test_fixture_snapshot_written():
    snap = build_snapshot()
    FIXTURE.write_text(json.dumps(snap, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    assert FIXTURE.exists()
    loaded = json.loads(FIXTURE.read_text(encoding="utf-8"))
    assert any(d["kind"] == settings.RISK_KIND and d.get("why") for d in loaded["decisions"])


def test_beidou_meo_high_risk_lists_three_planes():
    html = almanac_risk.card_html("BeiDou-3 MEO", _reading(build_snapshot()))
    assert "High risk" in html
    assert "Plane A" in html and "Plane B" in html and "Plane C" in html
    assert "3 of 3 planes are high risk." in html


def test_beidou_igso_geo_lists_only_its_planes():
    html = almanac_risk.card_html("BeiDou-3", _reading(build_snapshot()))
    assert "Plane G" in html and "Plane I" in html
    assert "Plane A" not in html and "Plane B" not in html and "Plane C" not in html


def test_almanac_not_read_without_snapshot():
    html = almanac_risk.card_html("GPS", _reading(None))
    assert "Almanac not read" in html
    assert "Low risk" not in html and "High risk" not in html


def test_no_rule_ids_or_field_names_and_text_is_escaped():
    snap = build_snapshot()
    for row in snap["decisions"]:
        if row.get("entity") == "C/1" and row.get("kind") == settings.RISK_KIND:
            payload = json.loads(row["evidence"])
            payload["findings"][0]["says"] = "Watch <b>&amp;</b> here"
            row["evidence"] = json.dumps(payload)
            row["why"] = payload["findings"][0]["says"]
            break
    html = almanac_risk.card_html("BeiDou-3 MEO", _reading(snap))
    assert FORBIDDEN.search(html) is None
    assert "Watch &lt;b&gt;&amp;amp;&lt;/b&gt; here" in html
    assert "Watch <b>" not in html


def test_risk_card_matches_fixture_file():
    snap = build_snapshot()
    assert snap == json.loads(FIXTURE.read_text(encoding="utf-8"))