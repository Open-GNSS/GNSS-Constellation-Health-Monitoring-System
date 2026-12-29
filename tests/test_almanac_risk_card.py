"""Risk card on Overview: words, planes per view, escaping, and the golden snapshot fixture."""
import json
import os
import re
from pathlib import Path

import pytest

from almanac import decider, settings
from ui import almanac_risk, almanac_status

from evidence.registry_tables import dashboard_systems
from tests.test_almanac_risk import AT, golden_inputs, evidence, live_inputs, rows

FIXTURE = Path(__file__).parent / "fixtures" / "almanac_risk_snapshot.json"
pytestmark = pytest.mark.usefixtures("reviewed_registry")   # the snapshots here are built from that copy
FORBIDDEN = re.compile(
    r"\b(S[0-6]|P[0-3]|C1|risk_[0-9]|operating_status|design_life|evidence_sha256|used_fraction)\b")


def _reading(snapshot):
    return {"snapshot": snapshot, "live": True, "error": None, "age_seconds": 0}


def build_snapshot(data=None):
    """Registry golden inputs, risk assertions, and decider-shaped risk decisions for preview."""
    data = data or golden_inputs()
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


def test_beidou_meo_high_risk_lists_three_planes():
    html = almanac_risk.card_html("BeiDou-3 MEO", _reading(build_snapshot()))
    assert "High risk" in html
    assert "Plane A" in html and "Plane B" in html and "Plane C" in html
    assert html.count('<details class="opens risk-plane bad"') == 3   # each row in the colour of its own word
    assert re.search(r'</div><span class="risk-word bad">.*?<h3', html)   # founder, 29 Dec: the word itself opens nothing
    # none is past its design life or high risk itself, so the card must say why the word is High
    assert re.search(r'<div class="risk-sub">Every plane is High risk\. Plane A: \d+ of \d+ in-service satellites reach design life', html)
    assert _headline(html) == ""


def test_beidou_igso_geo_lists_only_its_planes():
    html = almanac_risk.card_html("BeiDou-3", _reading(build_snapshot()))
    assert "GEO" in html and "IGSO" in html   # named as the page groups them
    assert "Plane A" not in html and "Plane B" not in html and "Plane C" not in html


def test_risk_not_read_without_snapshot():
    html = almanac_risk.card_html("GPS", _reading(None))
    assert "<details" not in html   # a card that does not open shows no chevron
    assert "Risk not read" in html
    assert "Almanac" not in html   # founder, 17 Dec: no "Almanac" in public dashboard text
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
    """After a change that is meant to alter the card: WRITE_FIXTURES=1 pytest tests/test_almanac_risk_card.py, and read
    the diff of the file before committing it."""
    snap = build_snapshot()
    if os.environ.get("WRITE_FIXTURES") == "1":
        FIXTURE.write_text(json.dumps(snap, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    assert snap == json.loads(FIXTURE.read_text(encoding="utf-8"))


def _plane_detail(html, plane):
    """What one plane's row opens to."""
    return html.split(f"<b>{plane}</b>", 1)[1].split('class="risk-more"', 1)[1].split("</details>", 1)[0]


def _satellites(html):
    """{satellite: the words of its row in its plane's table}, in the order they are listed."""
    rows = re.findall(r"<tr id=.*?</tr>", html)
    return {re.search(r"<b>(.*?)</b>", row).group(1): re.sub(r"<[^>]+>", " ", row) for row in rows}


def test_nothing_in_the_card_floats():
    """29 Dec: a plane opened a window to the right while Home's cards grow in place. The card holds no floating one."""
    for page in ("GPS", "BeiDou-3"):
        html = almanac_risk.card_html(page, _reading(build_snapshot(live_inputs()[0])))
        assert "calm-detail" not in html and "calm-scrim" not in html and "tabindex" not in html


def test_a_planes_sources_name_each_design_life_and_never_a_file_path():
    detail = _plane_detail(almanac_risk.card_html("BeiDou-3 MEO", _reading(build_snapshot())), "Plane B")
    assert "Launch dates from the IGS satellite metadata file" in detail   # the offline fixture has no SATCAT rows
    assert "BDS-3M-CAST: 10 years (Space-PNT Report #4, citing Xinhua); 12 years in CAST" in detail
    assert "latest_gnss.json" not in detail and "orbit-data/" not in detail and "registry/" not in detail


def test_why_is_a_list_with_plain_dots_not_numbers():
    detail = _plane_detail(almanac_risk.card_html("BeiDou-3 MEO", _reading(build_snapshot())), "Plane B")
    assert '<ul class="risk-why"><li>' in detail and "<ol" not in detail


def test_regional_planes_are_named_as_the_page_groups_them():
    """Review round 1 (Grok): QZSS plane I read "Plane I" under a page that groups it as QZO."""
    from almanac.risk import plane_name
    assert plane_name("I", "QZSS") == "QZO"
    assert plane_name("I", "NavIC") == "IGSO" and plane_name("G", "NavIC") == "GEO"
    assert plane_name("G", "BeiDou") == "GEO" and plane_name("I", "BeiDou") == "IGSO"
    assert plane_name("1", "BeiDou") == "Plane A"


def test_a_no_data_constellation_still_lists_its_planes():
    """Review round 1 (both): with the constellation at No data the card dropped every plane row."""
    snap = build_snapshot()
    snap["decisions"] = [{**d, "value": "no data"} if d["kind"] == settings.RISK_KIND and d["entity"] == "C" else d
                         for d in snap["decisions"]]
    html = almanac_risk.card_html("BeiDou-3 MEO", _reading(snap))
    assert "No data" in html and "Plane A" in html and "Plane B" in html


def test_a_planes_panel_lists_each_satellite_with_its_word():
    """The contract: v1 shows satellites inside the plane panel (review round 1, Grok)."""
    detail = _plane_detail(almanac_risk.card_html("BeiDou-3 MEO", _reading(build_snapshot())), "Plane B")
    rows = _satellites(detail)
    assert "C232" in rows   # its PRN when the snapshot has one
    assert all(re.search(r"(Low|Moderate|High) risk|Out of service", words) for words in rows.values())


def test_a_part_page_takes_its_word_from_its_own_planes():
    """Review round 2 (Grok): both BeiDou pages showed the constellation's word, so a high MEO plane made the IGSO & GEO
    page High risk while its own line said no plane was high."""
    snap = build_snapshot()
    for d in snap["decisions"]:
        if d["kind"] == settings.RISK_KIND and d["entity"] in ("C/G", "C/I"):
            d["value"] = "low"
    html = almanac_risk.card_html("BeiDou-3", _reading(snap))
    face = re.search(r'<span class="risk-word [^"]*">(.*?)</span><h3', html).group(1)
    assert "Low risk" in face and "High risk" not in face
    assert _headline(html).endswith(" BeiDou-3 as a whole is High risk.")   # the card still says the whole


def test_a_part_pages_plane_names_the_whole_constellations_word():
    """Review round 3 (Grok): on BeiDou's IGSO & GEO page a GEO plane said "BeiDou-3 ... is Low risk too" while
    BeiDou as a whole was High risk."""
    snap = build_snapshot()
    for d in snap["decisions"]:
        if d["kind"] == settings.RISK_KIND and d["entity"] in ("C/G", "C/I"):
            d["value"] = "low"
    html = almanac_risk.card_html("BeiDou-3", _reading(snap))
    assert "BeiDou-3 takes its worst plane, so it is Low risk too." not in html
    assert "BeiDou-3 as a whole is High risk" in html


def test_launch_and_life_lines_say_which_source_is_missing_or_overridden():
    """Review round 4 (DeepSeek): mixed "not checked" reasons read "SATCAT has none of them"; an operator override hid
    the design-life table's own figure."""
    line = almanac_risk._launch_line(["not checked: no registry launch date", "not checked: no launch date from SATCAT"])
    assert "SATCAT has none" not in line and "1 with no registry launch date" in line
    life = {"years": 20.0, "source": "Operator", "file": "registry/bus_budgets.csv",
            "block": {"block": "BDS-3M-CAST", "years": "10", "source": "Space-PNT", "other_years": "12", "other_source": "CAST"}}
    text = almanac_risk._life_line(life)
    assert "20 years (Operator)" in text and "10 years in Space-PNT" in text


def test_a_part_pages_first_reason_is_the_plane_that_set_its_word():
    """Review round 5 (both): GEO Low and IGSO No data read "No data: GEO: Low risk."."""
    snap = build_snapshot()
    for d in snap["decisions"]:
        if d["kind"] == settings.RISK_KIND and d["entity"] == "C/G":
            d["value"] = "low"
        if d["kind"] == settings.RISK_KIND and d["entity"] == "C/I":
            d["value"] = "no data"
    html = almanac_risk.card_html("BeiDou-3", _reading(snap))
    face = re.search(r'<span class="risk-word [^"]*">(.*?)</span><h3', html).group(1)
    assert "IGSO: No data" in face and "GEO: Low risk" not in face


def _headline(html):
    """How many satellites are high risk, under the planes; "" where none is."""
    return "".join(re.findall(r'<p class="risk-counts">(.*?)</p>', html))


def test_the_headline_names_high_risk_satellites_when_no_plane_is_high():
    """Live GPS card, 18 Dec: no plane is high risk, yet each of the six holds high-risk satellites."""
    html = almanac_risk.card_html("GPS", _reading(build_snapshot(live_inputs()[0])))
    assert _headline(html) == "18 of 32 satellites are high risk or out of service."


def test_every_page_headline_counts_the_satellites_its_planes_count():
    """Every page: the headline's satellite count is the satellites of its shown planes that are high risk or out of
    service, the same satellites the plane rows count, and plane counts agree in number."""
    snap = build_snapshot(live_inputs()[0])
    for page in (row["page_name"] for row in dashboard_systems()):
        html = almanac_risk.card_html(page, _reading(snap))
        planes = [almanac_risk.risk.card(snap, plane) for plane in almanac_risk._plane_ids(page, snap)
                  if any(d["entity"] == plane and d["kind"] == settings.RISK_KIND for d in snap["decisions"])]
        satellites = {svn: s["word"] for card in planes for svn, s in card["inputs"]["satellites"].items()}
        raised = sum(word in ("high", "out of service") for word in satellites.values())
        line = _headline(html)
        if raised:
            assert f"{raised} of {len(satellites)} satellite" in line, (page, line)
        else:
            assert "high risk or out of service" not in line, (page, line)
        assert "1 of 1 planes" not in line and "1 planes" not in line, (page, line)


def test_one_satellite_reads_in_the_singular():
    line = almanac_risk._counts_line([{"inputs": {"satellites": {"E201": {"word": "high"}, "E202": {"word": "low"}}}}], {})
    assert line == "1 of 2 satellites is high risk or out of service."


def test_every_level_reads_in_the_same_risk_words():
    """Founder, 21 Dec: one set of words at every level, or it confuses. The engine's stored rule texts stay as they are."""
    snap = build_snapshot(live_inputs()[0])
    words = {"Low risk", "Moderate risk", "High risk", "Out of service", "No data"}
    for page in ("Galileo", "NavIC"):
        html = almanac_risk.card_html(page, _reading(snap))
        said = {re.sub(r"<[^>]+>", "", word).strip() for word in re.findall(r'<span class="life-word">(.*?)</span>(?=<small|</td)', html)}
        assert said and said <= words, (page, said - words)
        assert "Within design life" not in html and "No risk rule is raised" not in html
    assert "is high risk or out of service, whatever its operating status" in html   # How we decide, as the engine says


def test_a_planes_satellites_are_listed_oldest_first_with_their_age_and_score():
    """29 Dec: a paragraph a satellite, in no order, said too much and showed too little. Now a row each: the share of its
    design life, when that is used up, how likely it is to leave service, its score."""
    snap = build_snapshot(live_inputs()[0])
    names = {svn: name for name, svn in almanac_status.svns("GPS", snap).items()}
    prn = {row["svn"]: row.get("prn") or row["svn"] for row in snap["satellites"]}
    plane = next(p for p in almanac_risk._plane_ids("GPS", snap) if almanac_risk.risk.card(snap, p)["name"] == "Plane B")
    ages = {svn: almanac_risk.risk.card(snap, svn)["inputs"]["used_fraction"] for svn in almanac_risk.risk.card(snap, plane)["inputs"]["assigned"]}
    oldest = max(ages, key=ages.get)
    # 23 Dec: a satellite with a dependability and no score took the whole GLONASS page down
    html = almanac_risk.card_html("GPS", _reading(snap), {names[oldest]: {"score": None, "dependability": 99.9}, names[min(ages, key=ages.get)]: {"score": 87.654}})
    rows = _satellites(_plane_detail(html, "Plane B"))
    assert list(rows) == [prn[svn] for svn in sorted(ages, key=ages.get, reverse=True)]
    assert f"{int(100 * ages[oldest])}%" in rows[prn[oldest]] and rows[prn[oldest]].rstrip().endswith("no data")
    assert list(rows.values())[-1].rstrip().endswith("87.7")


def test_a_satellite_out_of_service_is_not_given_a_chance_of_leaving_it():
    rows = _satellites(almanac_risk.card_html("Galileo", _reading(build_snapshot(live_inputs()[0]))))
    out = [words for words in rows.values() if "Out of service" in words]
    assert out and all("out already" in words for words in out) and not any("out already" in words for words in rows.values() if words not in out)


def test_every_dot_names_its_satellite_and_leads_to_its_row():
    """29 Dec: a dot said nothing until its plane was opened and read."""
    for page in ("GPS", "Galileo", "BeiDou-3", "NavIC"):
        html = almanac_risk.card_html(page, _reading(build_snapshot(live_inputs()[0])))
        dots, rows = re.findall(r'data-row="([^"]+)" aria-label="([^"]+)"', html), re.findall(r'<tr id="([^"]+)"><td[^>]*><b>(.*?)</b>', html)
        assert len(rows) == len(set(rows)) and dots and all(label.split(",")[0] == dict(rows)[row] for row, label in dots), page


def test_the_card_opens_one_row_at_a_time():
    """29 Dec: with every plane open there were as many "How this is decided" as planes."""
    html = almanac_risk.card_html("GPS", _reading(build_snapshot(live_inputs()[0])))
    launches = html.count('class="opens pl-launch"')   # Grok review, 29 Dec: a launch's row stayed open beside a plane's
    assert launches and html.count('name="risk-open"') == html.count('class="opens risk-plane ') + launches == 6 + launches


def test_how_a_plane_was_decided_turns_the_row_over_and_back():
    detail = _plane_detail(almanac_risk.card_html("BeiDou-3 MEO", _reading(build_snapshot())), "Plane B")
    front, back = detail.split('<div class="nut-back">')
    assert front.index('class="nut-flip"') < front.index("life-table")   # the switch comes first: CSS hides only what follows it
    assert "risk-front" in front and ">Back</span>" in front and "How we decide" not in front
    assert back.index("How we decide") < back.index("Launch dates") < back.index("Design lives") and "/library?rule=" in back


def test_the_scale_runs_to_the_oldest_satellite_and_marks_where_the_design_life_ends():
    """29 Dec: a satellite at 352% of its design life had the same square as one at 101%."""
    def sat(used):
        return {"word": "High risk", "inputs": {"used_fraction": used}}
    assert almanac_risk._axis([sat(3.52), sat(.1)]) == (400, range(0, 401, 100))
    assert almanac_risk._axis([sat(1.26)]) == (150, range(0, 151, 50)) and almanac_risk._axis([sat(None)])[0] == 150   # 100% is always on it
    assert almanac_risk._axis([sat(2.0)]) == (200, range(0, 201, 50))
    drawn = almanac_risk._dots(dict(zip("ABCD", [sat(3.52), sat(1.01), sat(1.02), sat(None)])), (400, range(0, 401, 100)), {})
    assert re.findall(r'style="left:([\d.]+)%;--row:(\d)".*?life-dot (\w+)', drawn) == [("25.2", "0", "drop"), ("25.5", "1", "drop"), ("88.0", "0", "old")]
    assert almanac_risk._percent(.997) == "99%"   # it has not reached it


def test_the_headline_says_how_many_satellites_no_plane_counts_and_what_they_lack():
    """24 Dec: BeiDou-3's IGSO & GEO card read "4 of 7 satellites" on a page that tracks 10: three have no slot listed."""
    html = almanac_risk.card_html("BeiDou-3", _reading(build_snapshot(live_inputs()[0])))
    counted = int(re.search(r"of (\d+) satellites", _headline(html)).group(1))
    left = len(almanac_status.dashboard_registry_rows("BeiDou-3")) - counted
    assert left > 1 and _headline(html).endswith(f"{left} more have no slot listed and are in no plane here.")

    def line(tracked, word="high"):
        return almanac_risk._counts_line([{"inputs": {"satellites": {"E201": {"word": word}}}}], tracked)
    assert line({"E201": None}).endswith("high risk or out of service.")   # no slot, but its orbit places it (medium orbit)
    assert line({"E201": "A1", "E202": None}).endswith("1 more has no slot listed and is in no plane here.")
    assert line({"E201": "A1", "E202": "A9"}).endswith("1 more is in no plane here.")   # it has a slot: no other reason is given
    assert line({"E202": None}, "low") == "1 satellite has no slot listed and is in no plane here."


def test_the_finding_counts_the_satellites_past_their_design_life_and_says_if_they_still_work():
    def sat(used, status="in service", word="High risk", reached="2020-05-01"):
        return {"word": word, "inputs": {"used_fraction": used, "design_life_date": reached, "operating_status": {"value": status}}}
    fleet = {"G01": sat(1.2), "G02": sat(1.5, reached="2008-01-09"), "G03": sat(0.9), "G04": sat(0.1), "G05": sat(None)}
    assert almanac_risk.finding(fleet, "The next planned launch: 2029") == (
        "2 of 5 satellites are past their design life. The next planned launch: 2029",
        "All 2 are still in service. G02 has used the most of its design life, 150%, and reached it in January 2008.")
    # a status we do not know is never said to be out of service
    assert almanac_risk.finding({**fleet, "G01": sat(1.2, "unknown")}, "")[1].startswith("1 of the 2 is known to be in service.")
    assert almanac_risk.finding({"G03": fleet["G03"], "G04": fleet["G04"]}, "")[0] == "No satellite is past its design life; 1 of 2 is in the last fifth of it"
    assert almanac_risk.finding({"G05": fleet["G05"]}, "")[0] == "No design life is held for these satellites"
    assert [almanac_risk._life(card) for card in [*fleet.values(), sat(2.0), sat(1.1, word="Out of service")]] == ["drop", "drop", "late", "ok", "idle", "old", "bad"]


def test_every_plane_shows_its_own_word_and_colour():
    """Founder, 29 Dec: what the big word opened to is on the card itself, so nothing needs opening to see why."""
    for page, planes in (("GPS", 6), ("Galileo", 4)):
        html = almanac_risk.card_html(page, _reading(build_snapshot(live_inputs()[0])))
        rows = re.findall(r'<details class="opens risk-plane (\w+)" name="risk-open"><summary class="risk-plane-face">(.*?)</summary>', html)
        assert len(rows) == planes
        assert all(f'<span class="risk-plane-word"><span class="calm-value-dot"><i class="calm-dot {tone} ' in face for tone, face in rows)
        assert page != "GPS" or all(face.count("life-dot ") == int(re.search(r"\d+ of (\d+) past", face).group(1)) for _, face in rows)


@pytest.mark.parametrize("page, name", [("NavIC", r"(?:IRNSS|NVS)-\w+"), ("QZSS", r"QZS-\w+"), ("GPS", r"G\d+")])
def test_the_finding_names_a_satellite_as_the_page_does(page, name):
    """29 Dec: NavIC's said "I01 reached its design life first" under tiles that say IRNSS-1A."""
    html = almanac_risk.card_html(page, _reading(build_snapshot(live_inputs()[0])))
    first = re.search(r"([\w-]+) has used the most of its design life", html)
    assert first is None or re.fullmatch(name, first.group(1)), first.group(1)
