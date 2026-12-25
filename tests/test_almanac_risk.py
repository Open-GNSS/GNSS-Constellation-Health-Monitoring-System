"""Risk contract: all findings survive; missing evidence never becomes low risk."""
from copy import deepcopy
import hashlib
import json
from pathlib import Path
from unittest import mock

import pytest

from almanac import decider, settings
from evidence import registry_tables
from evidence.registry_settings import REGISTRY_DIR
from evidence.registry_tables import read_table
from reviewed_registry import REVIEWED_REGISTRY

AT = "2026-12-17T06:00:00Z"


def inputs(launch="2020-12-17", years="10", operating="in service"):
    return {
        "snapshot": {"version": 42, "published_at": AT,
                     "satellites": [{"svn": "E210", "constellation": "E", "slot": "E/2/B05"}],
                     "slots": [{"id": "E/2/B05", "plane": "E/2"}],
                     "planes": [{"id": "E/2", "constellation": "E", "name": "2"}],
                     "constellations": [{"id": "E", "name": "Galileo"}],
                     "decisions": [{"entity": "E210", "kind": "operating_status", "value": operating,
                                    "inputs": [{"role": "won", "value": operating, "source": {"origin": "operator"}}]}]},
        "snapshot_sha256": "a" * 64,
        "dashboard_rows": [{"svn": "E210", "dashboard_name": "GSAT0210"}],
        "satellites_rows": [{"svn": "E210", "constellation": "Galileo", "block": "GAL-2", "plane": "2",
                             "slot": "B05", "signal_id_now": "E01", "catalogue_no": "41550", "note": f"Launched {launch}"}],
        "design_life_rows": [{"block": "GAL-2", "years": years, "source": "EUSPA", "url": "https://example.test",
                              "other_years": "", "other_source": ""}],
        "budget_rows": [], "satcat_rows": [], "orbit_rows": [],
        "orbit_source": {"name": "orbit-data/latest_gnss.json", "sha256": "b" * 64},
        "satcat_sources": [],
    }


def rows(data):
    from almanac import risk
    return {row["entity"]: row for row in risk.assertions(data)}


def evidence(row):
    return json.loads(row["evidence"])


@pytest.mark.parametrize("launch,years,status,word,rules", [
    ("2020-12-17", "10", "in service", "low", {"S0"}),
    ("2018-12-17", "10", "in service", "moderate", {"S5"}),
    ("2016-12-17", "10", "in service", "high", {"S4"}),
    ("2020-12-17", "", "in service", "no data", {"S3"}),
    ("2020-12-17", "10", "unknown", "no data", {"S2"}),
    ("2010-12-17", "10", "unknown", "high", {"S2", "S4"}),
    ("2010-12-17", "10", "not usable", "out of service", {"S1", "S4"}),
    ("2020-12-17", "", "retired", "out of service", {"S1", "S3"}),
])
def test_every_satellite_rule(launch, years, status, word, rules):
    row = rows(inputs(launch, years, status))["E210"]
    assert row["value"] == word
    assert {finding["rule"] for finding in evidence(row)["findings"]} == rules
    assert all(finding["used"] for finding in evidence(row)["findings"])


def test_confirmation_needs_a_different_origin_and_a_confirming_role():
    data = inputs(operating="not usable")
    assert "not yet confirmed" in evidence(rows(data)["E210"])["findings"][0]["says"]
    confirmation = {"role": "confirms", "value": "not usable", "source": {"origin": "operator"}}
    data["snapshot"]["decisions"][0]["inputs"].append(confirmation)
    assert "not yet confirmed" in evidence(rows(data)["E210"])["findings"][0]["says"]
    confirmation["source"]["origin"] = "person"
    assert "not yet confirmed" not in evidence(rows(data)["E210"])["findings"][0]["says"]


def test_satcat_missing_is_not_checked_and_disagreement_prevents_age_rules():
    data = inputs("2000-01-01")
    assert "not checked" in evidence(rows(data)["E210"])["inputs"]["launch"]["check"]
    data["satcat_rows"] = [{"NORAD_CAT_ID": "41550", "LAUNCH_DATE": "2000-01-02"}]
    row = rows(data)["E210"]
    assert row["value"] == "no data"
    assert "launch date sources disagree" in row["evidence"]
    assert not {"S4", "S5"} & {f["rule"] for f in evidence(row)["findings"]}
    data["satcat_rows"][0]["LAUNCH_DATE"] = "2000-01-01"
    assert rows(data)["E210"]["value"] == "high"


def test_override_wins_and_both_block_figures_are_named():
    data = inputs("2016-12-17")
    data["design_life_rows"][0].update(other_years="12", other_source="Other publisher")
    assert "Other publisher" in rows(data)["E210"]["evidence"]
    data["budget_rows"] = [{"satellite": "GSAT0210", "design_life_years": "20", "source_name": "Operator",
                            "source_link": "https://example.test/budget"}]
    row = rows(data)["E210"]
    assert row["value"] == "low" and evidence(row)["inputs"]["design_life"]["years"] == 20


def test_a_corrected_launch_date_is_not_credited_to_the_igs_file():
    data = golden_inputs(REGISTRY_DIR)
    data["satcat_rows"] = [{"NORAD_CAT_ID": "40547", "LAUNCH_DATE": "2015-03-28"}]
    built = rows(data)
    sources = {svn: evidence(built[svn])["inputs"]["launch"]["source"] for svn in ("I004", "I005")}
    assert built["I004"]["value"] == "high"   # past its 10-year design life; "no data" while its date disagreed with SATCAT
    assert sources["I004"].startswith("registry/launch_corrections.csv") and "2015-03-08" in sources["I004"]
    assert sources["I005"] == "IGS satellite metadata file via registry/satellites.csv"


def test_missing_or_future_launch_is_no_data():
    for launch in ("", "2027-01-01"):
        assert rows(inputs(launch))["E210"]["value"] == "no data"


def plane_data(launches, years="10"):
    data = inputs(years=years)
    template = deepcopy(data)
    for key in ("dashboard_rows", "satellites_rows"):
        data[key] = []
    data["snapshot"]["satellites"] = []
    data["snapshot"]["decisions"] = []
    for i, launch in enumerate(launches):
        svn = f"E{210+i}"
        data["dashboard_rows"].append({"svn": svn, "dashboard_name": svn})
        data["satellites_rows"].append({**template["satellites_rows"][0], "svn": svn, "note": f"Launched {launch}"})
        data["snapshot"]["satellites"].append({**template["snapshot"]["satellites"][0], "svn": svn})
        data["snapshot"]["decisions"].append({**template["snapshot"]["decisions"][0], "entity": svn})
    return data


@pytest.mark.parametrize("launches,word", [
    (["2017-11-01", "2018-09-01", "2020-01-01", "2024-01-01"], "high"),
    (["2020-01-01", "2022-01-01", "2024-01-02", "2026-12-01"], "moderate"),
    (["2019-12-17", "2021-12-17", "2025-01-01", "2026-12-01"], "high"),
    (["2019-12-18", "2021-12-18", "2025-01-01", "2026-12-01"], "moderate"),
])
def test_half_in_two_years_and_three_year_start_boundary(launches, word):
    row = rows(plane_data(launches))["E/2"]
    assert row["value"] == word
    finding = next(f for f in evidence(row)["findings"] if f["rule"] == "P2")
    assert finding["word"] == word and "2 of 4" in finding["says"]


def test_plane_under_half_data_empty_and_high_member():
    data = plane_data(["2000-01-01", "2020-01-01", "2024-01-01"])
    data["satellites_rows"][1]["block"] = "unknown"
    data["satellites_rows"][2]["block"] = "unknown"
    row = rows(data)["E/2"]
    assert row["value"] == "moderate"   # P3 wins over P1; every rule still reported
    assert {f["rule"] for f in evidence(row)["findings"]} == {"P1", "P3"}
    assert "E/2" not in rows(plane_data([]))   # a plane with no tracked satellite is not assessed
    data = plane_data(["2020-01-01", "2023-01-01", "2026-01-01"])
    assert rows(data)["E/2"]["value"] == "low"


def test_constellation_worst_and_card_plain_data():
    from almanac import risk
    data = inputs(years="")
    built = rows(data)
    assert built["E"]["value"] == "no data"
    snap = {**data["snapshot"], "decisions": list(built.values())}
    card = risk.card(snap, "E/2")
    assert card["word"] == "No data" and card["name"] == "Plane B"
    assert card["findings"] and card["inputs"]
    assert risk.card(None, "E")["word"] is None
    assert risk.card(None, "E")["says"] == "Risk not read"
    assert risk.card({"decisions": [{"entity": "E", "kind": "risk", "value": "unknown"}]}, "E")["word"] == "No data"


def test_a_satellite_with_no_status_decision_is_no_data_never_in_service():
    data = inputs()
    assert rows(data)["E210"]["value"] == "low"   # the same satellite, with its decision
    data["snapshot"]["decisions"] = []
    row = rows(data)["E210"]
    assert row["value"] == "no data"
    assert {f["rule"] for f in evidence(row)["findings"]} == {"S2"}


def test_what_was_never_assessed_reads_no_data_not_low_risk():
    from almanac import risk
    assert risk.card({"decisions": []}, "E")["word"] == "No data"
    data = plane_data([])   # a constellation none of whose planes holds a tracked satellite
    assert rows(data)["E"]["value"] == "no data"


def test_a_status_whose_source_is_not_named_is_not_confirmed_by_an_independent_one():
    data = inputs(operating="not usable")
    data["snapshot"]["decisions"][0]["inputs"] = [
        {"role": "confirms", "value": "not usable", "source": {"origin": "another"}}]
    assert "not yet confirmed by an independent source" in evidence(rows(data)["E210"])["findings"][0]["says"]


def test_assertions_are_deterministic_and_hash_the_named_inputs():
    data = inputs()
    before = deepcopy(data)
    first = rows(data)
    assert rows(data) == first and data == before
    for row in first.values():
        assert row["basis"] == "projected" and row["method"] == "risk rules v1 (almanac/risk.py)"
        exact = json.dumps(evidence(row)["inputs"], sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()
        assert row["evidence_sha256"] == hashlib.sha256(exact).hexdigest()


def test_risk_decides_all_entity_types_and_renews_evidence_only():
    assertions = [{**row, "id": i} for i, row in enumerate(rows(inputs()).values(), 1)]
    context = {"risk": settings.RISK_RULES, "tracked": [], "observed_at": AT, "sources": settings.SOURCES}
    first = decider.decide(assertions, {}, context)
    assert {row["entity"] for row in first} == {"E210", "E/2", "E"}
    by_entity = {row["entity"]: row for row in assertions}
    held = {"risk": {row["entity"]: {**row, "id": i, "evidence": by_entity[row["entity"]]["evidence"]}
                     for i, row in enumerate(first, 50)}}
    assert decider.decide(assertions, held, context) == []
    assertions[0]["evidence"] += " "
    renewed = decider.decide(assertions, held, context)
    assert len(renewed) == 1 and renewed[0]["supersedes"] == held["risk"][assertions[0]["entity"]]["id"]
    unknown = decider.decide([], {}, {**context, "tracked": ["E/2"]})
    assert unknown[0]["value"] == "unknown" and unknown[0]["rule"] == "risk_2_unknown"


def golden_inputs(registry=REVIEWED_REGISTRY):
    """Real reviewed registry, local orbit-data copy, stub statuses; SATCAT is explicitly not checked."""
    from almanac import identity
    data = inputs()
    with mock.patch.object(registry_tables, "REGISTRY_DIR", registry):
        satellites = read_table("satellites.csv") + read_table("sightings.csv")
        dashboard = read_table("dashboard_satellites.csv")
        section = identity.build("stub-registry", AT, {})
        data.update(dashboard_rows=dashboard, satellites_rows=satellites,
                    design_life_rows=read_table("design_life.csv"), budget_rows=read_table("bus_budgets.csv"))
    by_svn = {row["svn"]: row for row in satellites}
    snap = data["snapshot"]
    snap.update({key: section[key] for key in ("satellites", "slots", "planes", "constellations")})
    for sat in snap["satellites"]:
        reg = by_svn[sat["svn"]]
        sat["slot"] = f"{sat['svn'][0]}/{reg['plane']}/{reg['slot']}" if reg["slot"] and reg["plane"] else None
    snap["decisions"] = [{"entity": row["svn"], "kind": "operating_status",
                          "value": "not usable" if row["svn"] == "E210" else "in service", "inputs": []}
                         for row in dashboard]
    raw = (Path(__file__).parent / "fixtures/risk_orbits.json").read_bytes()
    data.update(orbit_rows=json.loads(raw)["rows"],
                orbit_source={"name": "orbit-data/latest_gnss.json (local fixture)", "sha256": hashlib.sha256(raw).hexdigest()})
    data["snapshot_sha256"] = hashlib.sha256(json.dumps(snap, sort_keys=True).encode()).hexdigest()
    return data


def test_the_golden_words_do_not_follow_the_live_registry(monkeypatch, tmp_path):
    """13 and 20 Dec 2026: R811 joined and R809 got its slot, and the weekly registry job failed on its own new data."""
    monkeypatch.setattr(registry_tables, "REGISTRY_DIR", tmp_path)   # no live table can be read
    data, words = live_inputs()
    assert {entity: row["value"] for entity, row in rows(data).items()} == words


def test_the_live_registry_gives_every_tracked_satellite_a_word_and_no_unknown_design_life_reads_low():
    data = golden_inputs(REGISTRY_DIR)
    built = rows(data)
    assert {row["svn"] for row in data["dashboard_rows"]} <= built.keys()
    assert all(row["value"] != "low" for row in built.values()
               if any(f["rule"] == "S3" for f in evidence(row)["findings"]))


def test_reviewed_registry_golden_words_and_members():
    built = rows(golden_inputs())
    assert {key: built[key]["value"] for key in ("C/1", "C/2", "C/3", "C")} == {
        "C/1": "high", "C/2": "high", "C/3": "high", "C": "high"}
    assert {"C232", "C233"} <= set(evidence(built["C/2"])["inputs"]["members"])
    assert built["R809"]["kind"] == "risk"
    assert all("R809" not in evidence(row)["inputs"].get("assigned", []) for row in built.values())
    assert built["E210"]["value"] == "out of service" and "not yet confirmed" in built["E210"]["evidence"]
    assert all(row["value"] != "low" for row in built.values()
               if any(f["rule"] == "S3" for f in evidence(row)["findings"]))


def test_slotless_meo_requires_agreement_and_no_data_is_said_in_plane_evidence():
    data = golden_inputs()
    data["orbit_rows"] = []
    built = rows(data)
    assert not {"C232", "C233"} & set(evidence(built["C/2"])["inputs"]["members"])
    assert "no orbit data" in built["C/2"]["evidence"]
    data = golden_inputs()
    norad = next(row["catalogue_no"] for row in data["satellites_rows"] if row["svn"] == "C232")
    other = next(row["catalogue_no"] for row in data["satellites_rows"] if row["svn"] == "C203")
    raan = next(row["RA_OF_ASC_NODE"] for row in data["orbit_rows"] if str(row["NORAD_CAT_ID"]) == other)
    for row in data["orbit_rows"]:
        if str(row["NORAD_CAT_ID"]) == norad:
            row["RA_OF_ASC_NODE"] = raan
    built = rows(data)
    assert "C232" not in evidence(built["C/2"])["inputs"]["members"]
    assert "fitted plane disagrees" in built["C/2"]["evidence"]


@pytest.mark.parametrize("last", [True, False])
def test_the_newest_orbit_record_places_a_satellite_whatever_the_order(last):
    data = golden_inputs()
    norad = next(row["catalogue_no"] for row in data["satellites_rows"] if row["svn"] == "C232")   # has no slot
    plane = next(entity for entity, row in rows(data).items() if entity.startswith("C/")
                 and "C232" in evidence(row)["inputs"]["members"])
    old = [{**row, "EPOCH": "2026-12-10T00:00:00", "RA_OF_ASC_NODE": (float(row["RA_OF_ASC_NODE"]) + 120) % 360}
           for row in data["orbit_rows"] if str(row["NORAD_CAT_ID"]) == norad]
    data["orbit_rows"] = data["orbit_rows"] + old if last else old + data["orbit_rows"]
    assert "C232" in evidence(rows(data)[plane])["inputs"]["members"]


def test_outage_is_outside_window_counts_but_still_raises_plane_risk():
    data = plane_data(["2020-01-01", "2023-01-01", "2026-01-01", "2000-01-01"])
    data["snapshot"]["decisions"][-1]["value"] = "not usable"
    row = rows(data)["E/2"]
    assert row["value"] == "moderate"
    assert len(evidence(row)["inputs"]["members"]) == 3
    assert [f["rule"] for f in evidence(row)["findings"]] == ["P3"]


def test_fitted_plane_ties_are_reproducible_between_processes():
    import os
    import subprocess
    import sys
    values = []
    for seed in ("1", "2", "3"):
        values.append(subprocess.check_output(
            [sys.executable, "-c", "from analysis.meo_geometry import _name_planes; print(_name_planes([0,0], ['A','B'])[0])"],
            env={**os.environ, "PYTHONHASHSEED": seed}, text=True).strip())
    assert values == ["A", "A", "A"]


@pytest.mark.parametrize("lower,higher", [("low", "no data"), ("no data", "moderate"),
                                           ("moderate", "high"), ("high", "out of service")])
def test_severity_order(lower, higher):
    from almanac import risk
    assert risk.worst([higher, lower]) == higher
    assert risk.worst([lower, higher]) == higher


def test_calendar_boundaries_and_fractional_life():
    from almanac import risk
    from datetime import date
    assert risk._years(date(2020, 2, 29), 1) == date(2021, 2, 28)
    row = rows(inputs("2019-06-17", "7.5"))["E210"]
    assert row["value"] == "high"
    assert evidence(row)["inputs"]["design_life_date"].startswith("2026-12")


def test_exactly_half_design_lives_can_raise_window_risk():
    data = plane_data(["2017-01-01", "2018-01-01", "2020-01-01", "2026-01-01"])
    for row in data["satellites_rows"][2:]:
        row["block"] = "unknown"
    row = rows(data)["E/2"]
    assert row["value"] == "high"
    assert {f["rule"] for f in evidence(row)["findings"]} == {"P2"}


def test_geo_and_igso_slots_count_and_unassigned_regional_satellites_do_not():
    data = inputs()
    data["snapshot"]["planes"] = [{"id": "E/G", "name": "G", "constellation": "E"},
                                   {"id": "E/I", "name": "I", "constellation": "E"}]
    data["snapshot"]["satellites"][0]["slot"] = "E/G/117E"
    data["snapshot"]["slots"] = [{"id": "E/G/117E", "plane": "E/G"}]
    data["satellites_rows"][0].update(plane="I", slot="", constellation="NavIC")
    built = rows(data)
    assert evidence(built["E/G"])["inputs"]["members"] == ["E210"]
    assert "E/I" not in built   # no tracked satellite is in it, so it is not assessed
    data["snapshot"]["satellites"][0]["slot"] = None
    assert "only for MEO" in rows(data)["E/I"]["evidence"]


def test_the_first_finding_is_the_one_that_sets_the_word():
    """The card shows a plane's first finding as its one line, so it must be the worst one (live snapshot 4: the
    eccentric Galileo pair read "Moderate risk · There are no in-service satellites to assess")."""
    data = plane_data(["2020-12-17", "2020-12-17"])
    data["snapshot"]["decisions"] = [{**row, "value": "not usable"} if row["kind"] == "operating_status" else row
                                     for row in data["snapshot"]["decisions"]]
    for row in rows(data).values():
        found = evidence(row)["findings"]
        assert found[0]["word"] == row["value"], (row["entity"], [f["word"] for f in found])


@pytest.mark.parametrize("not_usable,word", [(2, "high"), (1, "moderate")])
def test_half_a_plane_out_of_service_is_high(not_usable, word):
    """Founder, 17 Dec: a plane with half or more of its satellites out of service is high risk, not moderate."""
    data = plane_data(["2024-01-01", "2024-06-01", "2025-01-01", "2025-06-01"])
    for row in data["snapshot"]["decisions"][:not_usable]:
        row["value"] = "not usable"
    plane = rows(data)["E/2"]
    assert plane["value"] == word
    if word == "high":
        assert evidence(plane)["findings"][0]["says"] == "2 of 4 satellites assigned to this plane are out of service."


def test_a_plane_with_no_tracked_satellite_is_not_assessed():
    """Review round 2 (Grok): NavIC's plane X holds only NVS-02, which the dashboard leaves out; its No data made the
    constellation No data while every plane with satellites was Low."""
    data = plane_data(["2024-01-01", "2024-06-01"])
    data["satellites_rows"].append({**data["satellites_rows"][0], "svn": "E299", "plane": "X", "slot": ""})
    out = rows(data)
    assert "E/X" not in out
    assert out["E"]["value"] == out["E/2"]["value"]


def test_the_shown_share_never_reaches_100_percent_before_the_rule_does():
    """Review round 3 (both): 99.6% read "used 100%" beside Moderate risk and "reaches"."""
    data = inputs(launch="2016-12-19", years="10")   # a day short of ten years before AT
    row = rows(data)["E210"]
    says = evidence(row)["findings"][0]["says"]
    assert row["value"] == "moderate" and "used 99%" in says and "reaches" in says


def test_no_registry_launch_date_is_not_called_checked_against_satcat():
    """Review round 3 (DeepSeek): with no registry date, SATCAT's date was still labelled a check."""
    data = inputs()
    data["satellites_rows"][0]["note"] = "NAME ONLY"
    data["satcat_rows"] = [{"NORAD_CAT_ID": "41550", "LAUNCH_DATE": "2020-12-17"}]
    launch = evidence(rows(data)["E210"])["inputs"]["launch"]
    assert launch["check"] != "checked against SATCAT"


def test_month_names_do_not_follow_the_locale(monkeypatch):
    """Review round 4 (DeepSeek): %b follows the process locale, so the same inputs could give another batch key."""
    import locale
    english = evidence(rows(inputs(launch="2016-12-19"))["E210"])["findings"][0]["says"]
    for name in ("de_DE.UTF-8", "fr_FR.UTF-8"):
        try:
            locale.setlocale(locale.LC_TIME, name)
        except locale.Error:
            continue
        try:
            assert evidence(rows(inputs(launch="2016-12-19"))["E210"])["findings"][0]["says"] == english
        finally:
            locale.setlocale(locale.LC_TIME, "C")
    assert "Dec 2026" in english


def test_a_window_in_the_past_or_one_month_reads_naturally():
    """Checkpoint B (17 Dec): BeiDou IGSO read "1 of 2 reach design life Mar 2024 – Mar 2024"."""
    past = evidence(rows(plane_data(["2010-03-01", "2010-03-15"]))["E/2"])["findings"]
    says = next(f["says"] for f in past if f["rule"] == "P2")
    assert says == "2 of 2 in-service satellites reached design life in Mar 2020."
    ahead = evidence(rows(plane_data(["2017-11-01", "2018-09-01", "2020-01-01", "2024-01-01"]))["E/2"])["findings"]
    assert next(f["says"] for f in ahead if f["rule"] == "P2") == "2 of 4 in-service satellites reach design life Nov 2027 – Sep 2028."


def test_out_of_service_says_independent_source_not_origin():
    """Checkpoint B (17 Dec): "not yet confirmed by another origin" is our internal word, not the reader's."""
    says = evidence(rows(inputs(operating="not usable"))["E210"])["findings"][0]["says"]
    assert says.endswith("is not usable; not yet confirmed by an independent source.") and "origin" not in says


def live_inputs():
    """The reviewed registry with every satellite's operating status as live risk snapshot 9 (18 Dec) held it."""
    live = json.loads((Path(__file__).parent / "fixtures/risk_live_2026-12-18.json").read_text())
    data = golden_inputs()
    data["snapshot"]["published_at"] = live["published_at"]
    data["snapshot"]["decisions"] = [{"entity": svn, "kind": "operating_status", "value": value, "inputs": []}
                                     for svn, value in sorted(live["statuses"].items())]
    data["satcat_rows"] = live["satcat_disagreements"]
    return data, live["words"]


def test_high_risk_satellites_of_unknown_status_count_in_their_plane():
    """Live page, 18 Dec: NavIC IGSO said "1 of 5 ... high risk or out of service" while I002 and I005 (status
    unknown) were both High."""
    built = rows(live_inputs()[0])
    says = next(f["says"] for f in evidence(built["I/I"])["findings"] if f["rule"] == "P3")
    assert says == "2 of 5 satellites assigned to this plane are high risk or out of service."
    assert {built[svn]["value"] for svn in ("I002", "I005")} == {"high"}


def test_the_design_life_window_says_it_counts_in_service_satellites():
    """Live page, 18 Dec: NavIC GEO read "1 of 1 reach design life in May 2035" beside three High satellites."""
    built = rows(live_inputs()[0])
    says = next(f["says"] for f in evidence(built["I/G"])["findings"] if f["rule"] == "P2")
    assert says == "1 of 1 in-service satellite reaches design life in May 2035."
    ahead = evidence(rows(plane_data(["2017-11-01", "2018-09-01", "2019-06-01", "2024-01-01", "2024-06-01"]))["E/2"])
    assert next(f["says"] for f in ahead["findings"] if f["rule"] == "P2").startswith("3 of 5 in-service satellites reach ")


def test_a_satellite_past_design_life_stores_each_sentence_once():
    """S4 and S5 stored the same sentence twice for a satellite at or past 100% of its design life."""
    for row in rows(live_inputs()[0]).values():
        said = [f["says"] for f in evidence(row)["findings"]]
        assert len(said) == len(set(said)), (row["entity"], said)


def test_satellites_sharing_a_slot_each_count_in_their_plane():
    """Review of the build (Cursor counted one satellite per slot): NavIC I004 and I005 share slot 112E; each is its
    own satellite and each counts."""
    plane = rows(plane_data(["2010-01-01", "2010-06-01"]))["E/2"]
    says = next(f["says"] for f in evidence(plane)["findings"] if f["rule"] == "P3")
    assert says == "2 of 2 satellites assigned to this plane are high risk or out of service."


def test_plane_counts_read_in_the_singular():
    """Review (DeepSeek): P3 and P4 read "1 of 1 satellites assigned to this plane are ..."."""
    one = evidence(rows(plane_data(["2010-01-01"]))["E/2"])["findings"]
    assert next(f["says"] for f in one if f["rule"] == "P3") == \
        "1 of 1 satellite assigned to this plane is high risk or out of service."
    data = plane_data(["2010-01-01"])
    data["snapshot"]["decisions"][0]["value"] = "not usable"
    lost = evidence(rows(data)["E/2"])["findings"]
    assert next(f["says"] for f in lost if f["rule"] == "P4") == "1 of 1 satellite assigned to this plane is out of service."
    some = evidence(rows(plane_data(["2010-01-01", "2024-01-01", "2024-06-01"]))["E/2"])["findings"]
    assert next(f["says"] for f in some if f["rule"] == "P3") == \
        "1 of 3 satellites assigned to this plane is high risk or out of service."
