"""Facts a person approves in registry/: what the Almanac is told, and the one way pages read them back."""
import json
import re
from html import unescape
from pathlib import Path

import pytest

from almanac import client, decider, facts, settings, snapshot
from test_real_day import opened
from evidence.registry_tables import dashboard_registry_rows
from scripts import almanac_facts as script
from ui import almanac_status, satellite_score, surfaces

ROOT = Path(__file__).resolve().parent.parent
AT = "2026-12-25T08:00:00Z"
LATER = "2026-12-26T08:00:00Z"
KIND = settings.DECLARED_USE_KIND


def context(**more):
    return {**settings.FACT_RULES, "sources": settings.SOURCES, "rule_version": settings.FACT_RULE_VERSION,
            "tracked": [], "observed_at": AT, **more}


def decided(rows, current=None, observed_at=AT):
    """The decisions over these rows, shaped as the snapshot publishes them."""
    numbered = [{**row, "id": i} for i, row in enumerate(rows, 1)]
    names = {row["id"]: row["name"] for row in settings.SOURCES}
    out = []
    for i, row in enumerate(decider.decide(numbered, {KIND: current or {}}, context(observed_at=observed_at)), 100):
        won = next((numbered[x["assertion"] - 1] for x in row["inputs"] if x["role"] == "won"), {})
        out.append({**row, "id": i, "evidence": won.get("evidence"), "source": names.get(won.get("source"))})
    return out


def snap(rows):
    return {"satellites": [], "as_of": {}, "decisions": rows}


def reading(snapshot_):
    return {"snapshot": snapshot_, "live": True, "error": None}


def test_every_row_says_isros_own_words_its_date_and_its_link():
    rows = {row["entity"]: row for row in facts.assertions({KIND: AT}, (KIND,))}
    assert set(rows) == {"I001", "I002", "I003", "I004", "I005", "I006", "I007", "I009", "I010"}
    row = rows["I003"]
    assert row["value"] == "Operational for Messaging service/Disaster Alerts" and row["source"] == settings.ISRO_SOURCE
    assert row["valid_from"] == "2026-04-10T00:00:00Z" and row["observed_at"] == AT and row["basis"] == "reported"
    said = json.loads(row["evidence"])
    assert said["file"] == "registry/declared_use.csv" and said["source_link"].startswith("https://www.isro.gov.in/")
    assert rows["I004"]["value"].startswith("Not operational")
    source = next(s for s in settings.SOURCES if s["id"] == settings.ISRO_SOURCE)
    assert all(json.loads(r["evidence"])["source_name"].startswith(source["name"]) for r in rows.values())


@pytest.mark.parametrize("snapshot_", [None, snap([]), snap(decided(facts.assertions({KIND: AT}, (KIND,))))],
                         ids=["the Almanac down, no copy", "before the kind is written", "written"])
def test_the_page_reads_the_same_with_the_almanac_and_without_it(snapshot_):
    listed = almanac_status.declared_in_use("NavIC", reading(snapshot_))
    assert set(listed) == {"IRNSS-1A", "IRNSS-1B", "IRNSS-1C", "IRNSS-1E", "IRNSS-1F", "IRNSS-1G", "IRNSS-1I", "NVS-01"}   # not 1D
    assert listed["IRNSS-1C"]["source_name"] == "ISRO, Satellites launched so far (list of 10 Apr 2026)"
    assert not almanac_status.declared_in_use("GLONASS", reading(snapshot_))
    assert not almanac_status.declared_in_use("BeiDou-3", reading(snapshot_))


def test_the_almanacs_value_is_the_one_read_not_the_files(monkeypatch):
    rows = [row for row in facts.assertions({KIND: AT}, (KIND,)) if row["entity"] == "I003"]
    held = snap(decided(rows))
    approved = {**facts.approved(KIND)["I003"], "evidence": '{"what": "the file"}'}
    monkeypatch.setattr(facts, "approved", lambda kind: {"I003": approved, "I099": approved})
    read = facts.held(KIND, held)
    assert read["I003"]["what"].startswith("Operational for Messaging")
    assert read["I099"]["what"] == "the file"   # approved since the last write: never decided, so the file's row until it is
    monkeypatch.setattr(facts, "approved", lambda kind: (_ for _ in ()).throw(OSError("unreadable")))
    assert set(facts.held(KIND, held)) == {"I003"}   # an unreadable file costs nothing the Almanac holds
    with pytest.raises(OSError):
        facts.held(KIND, None)


def test_a_row_taken_out_is_decided_unknown_and_no_longer_read():
    rows = facts.assertions({KIND: AT}, (KIND,))
    first = {row["entity"]: row for row in decided(rows)}
    fewer = [row for row in rows if row["entity"] != "I007"]
    later = decided(fewer, first, LATER)
    assert [(row["entity"], row["value"], row["inputs"], row["supersedes"]) for row in later] == [
        ("I007", "unknown", [], first["I007"]["id"])]
    assert "I007" not in facts.held(KIND, snap([*(row for key, row in first.items() if key != "I007"), *later]))


def test_a_corrected_launch_date_wins_and_the_igs_files_is_kept_as_the_one_that_lost():
    rows = [row for row in facts.assertions({settings.LAUNCH_KIND: AT}, (settings.LAUNCH_KIND,)) if row["entity"] == "I004"]
    numbered = [{**row, "id": i} for i, row in enumerate(rows, 1)]
    [made] = decider.decide(numbered, {}, context())
    roles = {numbered[x["assertion"] - 1]["value"]: x["role"] for x in made["inputs"]}
    assert (made["value"], made["rule"]) == ("2015-03-28", "launch_date_1_corrected")
    assert roles == {"2015-03-28": "won", "2015-03-08": "contradicts"}
    assert facts.held(settings.LAUNCH_KIND, None)["I004"]["date"] == "2015-03-28"   # the checkout chooses as the decider does


def test_the_checkout_and_the_decider_choose_the_same_row_for_every_fact():
    for kind in facts.FACTS:
        numbered = [{**row, "id": i} for i, row in enumerate(facts.assertions({kind: AT}, (kind,)), 1)]
        made = {row["entity"]: row["value"] for row in decider.decide(numbered, {}, context())}
        assert made == {entity: row["value"] for entity, row in facts.approved(kind).items()} and made


def test_a_satellites_own_design_life_comes_before_its_generations_and_nonsense_is_refused():
    satellite = [{"svn": "E210", "block": "GAL-2", "note": "Launched 2016-05-24"}]
    block = [{"block": "GAL-2", "years": "12", "source": "EUSPA"}]
    own = [{"satellite": "GSAT0210", "design_life_years": "20", "source_name": "Operator"}]
    named = [{"svn": "E210", "dashboard_name": "GSAT0210"}]
    told = list(facts.design_lives(satellite, [], block, own, named))
    assert [(row[1], row[2]) for row in told] == [("block-design-life", "12"), ("satellite-design-life", "20")]
    assert not list(facts.design_lives(satellite, [], [{"block": "GAL-2", "years": ""}], [], named))
    for years in ("0", "-1", "nan", "inf", "twelve"):
        with pytest.raises(ValueError):
            list(facts.design_lives(satellite, [], [{**block[0], "years": years}], [], named))


def test_an_unchanged_fact_is_not_decided_again_and_a_corrected_link_is():
    rows = facts.assertions({KIND: AT}, (KIND,))
    first = {row["entity"]: row for row in decided(rows)}
    assert decided([{**row, "observed_at": LATER} for row in rows], first, LATER) == []
    fixed = [{**row, "evidence": row["evidence"].replace("10th_April_2025", "new")} if row["entity"] == "I002" else row
             for row in rows]
    assert [row["entity"] for row in decided(fixed, first)] == ["I002"]


def test_a_copy_whose_evidence_cannot_be_read_falls_back_to_the_file():
    broken = [{**row, "evidence": "not json"} for row in decided(facts.assertions({KIND: AT}, (KIND,)))]
    assert set(facts.held(KIND, snap(broken))) == {row["entity"] for row in facts.assertions({KIND: AT}, (KIND,))}


def test_only_a_change_is_sent_and_a_change_undone_is_sent_again(monkeypatch, tmp_path):
    monkeypatch.setattr(script.status_job, "_git", lambda *args: AT if "--format=%cI" in args else commit[0])
    real, commit = facts.assertions, ["sha-1"]

    def sent(path):   # what a send leaves behind
        target = tmp_path / settings.SENT / path.name
        target.parent.mkdir(exist_ok=True)
        path.rename(target)
        number = len(list(target.parent.iterdir()))
        target.with_name(path.stem + ".receipt.json").write_text(json.dumps({"run_id": number}))

    first = script.build(tmp_path)
    sent(first)
    commit[0] = "sha-2"
    assert script.build(tmp_path) is None   # another registry commit, the same facts
    monkeypatch.setattr(facts, "assertions", lambda times: real(times)[1:])
    second = script.build(tmp_path)
    assert second is not None
    sent(second)
    monkeypatch.setattr(facts, "assertions", real)
    commit[0] = "sha-3"
    third = script.build(tmp_path)
    assert third is not None and third.name != first.name
    assert client.held(tmp_path, json.loads(third.read_bytes())["idempotency_key"]) == third


def test_every_kind_is_in_a_migration_and_every_source_is_named():
    seeded = "".join(path.read_text() for path in sorted((ROOT / "cloudflare/almanac/migrations").glob("*.sql")))
    for kind, rules in settings.FACT_RULES.items():
        assert re.search(rf"VALUES \('{kind}'", seeded), kind
        assert {source for _, source, _ in rules if source} <= {row["id"] for row in settings.SOURCES}


def test_no_page_or_job_reads_the_file_of_a_decided_fact():
    """The registry table is what a person approves; everything else asks almanac/facts.py."""
    allowed = {"almanac/facts.py", "evidence/registry_settings.py", "evidence/table_change_settings.py",
               # they write or compare the tables a person is asked to approve, before the Almanac is told
               "evidence/registry_tables.py", "evidence/registry_changes.py", "evidence/source_record.py", "scripts/build_registry.py"}
    names = {name for spec in facts.FACTS.values() for name in spec.readers}
    found = {str(path.relative_to(ROOT)) for folder in ("almanac", "analysis", "config", "console", "data", "evidence", "scripts",
                                                        "server", "ui", "views", "visualizations")
             for path in (ROOT / folder).rglob("*.py") if any(name in path.read_text(encoding="utf-8") for name in names)}
    found |= {path.name for path in ROOT.glob("*.py") if any(name in path.read_text(encoding="utf-8") for name in names)}
    assert found <= allowed, sorted(found - allowed)


def test_every_declared_satellite_is_followed_under_the_same_name():
    followed = {row["svn"]: name for name, row in dashboard_registry_rows("NavIC").items()}
    for row in facts.assertions({KIND: AT}, (KIND,)):
        assert followed[row["entity"]] == json.loads(row["evidence"])["name"]


def test_the_card_says_what_isro_said_with_its_date_and_link():
    row = {row["entity"]: row for row in facts.assertions({}, (KIND,))}["I004"]
    snapshot_ = {"version": 1, "satellites": [{"svn": "I004", "name": "IRNSS-1D"}], "decisions": [
        {"id": 1, "entity": "I004", "kind": settings.STATUS_KIND, "value": "not usable", "rule": "rule_3_operator_list",
         "source": "ISRO, Satellites launched so far", "evidence": row["evidence"]}]}
    notice = almanac_status.apply("NavIC", [], reading(snapshot_), ["IRNSS-1D"])["operating"]["IRNSS-1D"]["notice"]
    assert notice["face"] == "ISRO, 10 Apr 2026: not operational, planned to be decommissioned"
    card = unescape(surfaces.calm_tile("IRNSS-1D", slot="left its slot", slot_status="bad",
                                       operating={"value": "not usable", "source": "x"}, notice=notice))
    assert notice["face"] + "." in card and f'href="{json.loads(row["evidence"])["source_link"]}"' in card
    read = satellite_score.readings("NavIC", {"IRNSS-1D": 95.0}, reading(snapshot_), None)["IRNSS-1D"]
    assert read["score"] == 0.0 and read["sources"] == [("ISRO, Satellites launched so far", json.loads(row["evidence"])["source_link"])]
    assert facts.card_notice("orbit_gap.json: day=2026-12-25") is None and facts.card_notice(None) is None


def test_the_overview_card_says_what_isro_said(real_day, monkeypatch):
    """The card on the page, not one drawn by a test: the first build held ISRO's words and NavIC's Overview left them out."""
    evidence = {row["entity"]: row for row in facts.assertions({}, (KIND,))}["I004"]["evidence"]
    with real_day.at():
        snapshot_ = snapshot.read()["snapshot"]
        row = next(row for row in snapshot_["decisions"] if (row["entity"], row["kind"]) == ("I004", settings.STATUS_KIND))
        row.update(value="not usable", rule="rule_3_operator_list", source="ISRO, Satellites launched so far", evidence=evidence)
        monkeypatch.setattr(snapshot, "read_for_page", lambda now=None: reading(snapshot_))
        card = next(card for body in opened("Overview", scope="NavIC").get("html")
                    for card in body.proto.body.split('<div class="tile ')[1:] if 'class="sat-name">IRNSS-1D' in card)
    card = unescape(re.sub(r"<sup>\w+</sup>", "", card))   # the page writes a date as 10<sup>th</sup> Apr
    assert "ISRO, 10 Apr 2026: not operational, planned to be decommissioned." in card
    assert "Its operator marks it not usable" not in card and "We read no notices from ISRO" not in card
    assert json.loads(evidence)["source_link"] in card
