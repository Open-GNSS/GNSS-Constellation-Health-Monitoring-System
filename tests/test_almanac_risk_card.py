"""Risk card on Overview: words, planes per view, escaping, and the golden snapshot fixture."""
import json
import os
import re
from pathlib import Path

import pytest

from almanac import decider, settings
from ui import almanac_risk, almanac_status
from ui.overview_settings import LOSS_ALL, LOSS_NONE, LOSS_SOME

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
    assert "3 of 3 planes are high risk" in html
    assert 'class="calm-card risk-summary" tabindex="0"' in html   # it opens: its chevron and focus ring (ui/theme.css)


def test_beidou_igso_geo_lists_only_its_planes():
    html = almanac_risk.card_html("BeiDou-3", _reading(build_snapshot()))
    assert "GEO" in html and "IGSO" in html   # named as the page groups them
    assert "Plane A" not in html and "Plane B" not in html and "Plane C" not in html


def test_risk_not_read_without_snapshot():
    html = almanac_risk.card_html("GPS", _reading(None))
    assert "tabindex" not in html   # a card that does not open shows no chevron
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
    """The detail panel of one plane row."""
    row = html.split(f"<b>{plane}</b>", 1)[1]
    return row.split('class="calm-detail"', 1)[1].split("</div></div>", 1)[0]


def test_only_the_rows_are_openable_cards_not_the_card_around_them():
    """The outer card must not be a calm-card: :focus-within on it opened every plane's panel at once."""
    html = almanac_risk.card_html("BeiDou-3 MEO", _reading(build_snapshot()))
    assert html.startswith("<section") and "calm-card" not in html.split(">", 1)[0]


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
    assert "Its satellites" in detail and "C232" in detail   # its PRN when the snapshot has one
    assert re.search(r"(Low|Moderate|High) risk\.", detail)


def test_a_part_page_takes_its_word_from_its_own_planes():
    """Review round 2 (Grok): both BeiDou pages showed the constellation's word, so a high MEO plane made the IGSO & GEO
    page High risk while its own line said no plane was high."""
    snap = build_snapshot()
    for d in snap["decisions"]:
        if d["kind"] == settings.RISK_KIND and d["entity"] in ("C/G", "C/I"):
            d["value"] = "low"
    html = almanac_risk.card_html("BeiDou-3", _reading(snap))
    face = re.search(r'<div class="risk-word [^"]*">(.*?)</div>', html).group(1)
    assert "Low risk" in face and "High risk" not in face
    assert "BeiDou-3 as a whole, across all its planes: High risk." in html   # the panel still says the whole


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
    face = re.search(r'<div class="risk-word [^"]*">(.*?)</div>', html).group(1)
    assert "IGSO: No data" in face and "GEO: Low risk" not in face


def _headline(html):
    """What the constellation's word counts, in its panel (above the planes until 29 Dec)."""
    return html.split('<span class="risk-counts">', 1)[1].split("</span>", 1)[0]


def test_the_headline_names_high_risk_satellites_when_no_plane_is_high():
    """Live GPS card, 18 Dec: "No plane is high risk" above six planes that each hold high-risk satellites."""
    html = almanac_risk.card_html("GPS", _reading(build_snapshot(live_inputs()[0])))
    assert _headline(html) == "No plane is high risk · 18 of 32 satellites are high risk or out of service."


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


def test_one_plane_and_one_satellite_read_in_the_singular():
    line = almanac_risk._high_line([{"word": "High risk", "inputs": {"satellites": {"E201": {"word": "high"}}}}])
    assert line == "1 of 1 plane is high risk · 1 of 1 satellite is high risk or out of service."


def test_every_level_reads_in_the_same_risk_words():
    """Founder, 21 Dec: one set of words at every level, or it confuses. A satellite row keeps the gain of the design-life
    wording in its sentence; the engine's stored values, rule ids and rule texts stay as they are."""
    stored = json.dumps(settings.RISK_FINDING_RULES)
    snap = build_snapshot(live_inputs()[0])
    words = {"Low risk", "Moderate risk", "High risk", "Out of service", "No data"}
    for page in ("Galileo", "NavIC"):
        html = almanac_risk.card_html(page, _reading(snap))
        rows = re.findall(r'calm-list-label">[^<]+</span><span[^>]*>([^<.]*)\.', html)
        assert rows and set(rows) <= words, (page, set(rows) - words)
        assert "design life or out of service" not in html and "Within design life" not in html
        assert "No risk rule is raised" not in html
    html = almanac_risk.card_html("Galileo", _reading(snap))
    assert re.search(r"High risk\. \w+ has used \d+% of its \d+-year design life", html)
    assert re.search(r"Low risk\. \w+ has used \d+% of its \d+-year design life\.", html)
    assert "is high risk or out of service, whatever its operating status" in html   # How we decide, as the engine says
    assert json.dumps(settings.RISK_FINDING_RULES) == stored


def _rows(html):
    return dict(re.findall(r'calm-list-label">([^<]+)</span><span[^>]*>([^<]*)<', html))


def test_a_raised_satellite_row_says_what_its_risk_does_to_its_score():
    """Founder, 21 Dec: the card must not contradict the tile. A high or moderate satellite says what others cover for,
    the dependability that leaves and its score, in the tile's own words."""
    snap = build_snapshot(live_inputs()[0])
    names = {svn: name for name, svn in almanac_status.svns("Galileo", snap).items()}
    prn = {row["svn"]: row.get("prn") or row["svn"] for row in snap["satellites"]}
    raised = [svn for svn in names if almanac_risk.risk.card(snap, svn)["word"] in ("High risk", "Moderate risk")]
    calm_one = next(svn for svn in names if almanac_risk.risk.card(snap, svn)["word"] == "Low risk")
    covered, lowered, orbit_lower, unread = raised[:4]
    readings = {names[covered]: {"score": 100.0, "dependability": 100.0, "likely": f"5.0% likely to leave service within 12 months, but {LOSS_NONE}"},
                names[lowered]: {"score": 66.0, "dependability": 70.0, "likely": f"30.0% likely to leave service within 12 months, and {LOSS_ALL}"},
                names[orbit_lower]: {"score": 57.5, "dependability": 94.0, "likely": "30.0% likely to leave service within 12 months, and " + LOSS_SOME.format(share="20%")},
                names[unread]: {"score": 88.0, "dependability": None, "likely": ""},
                names[calm_one]: {"score": 100.0, "dependability": 100.0, "likely": f"5.0% likely to leave service within 12 months, but {LOSS_NONE}"}}
    rows = _rows(almanac_risk.card_html("Galileo", _reading(snap), readings))
    assert rows[prn[covered]].endswith("It is 5.0% likely to leave service within 12 months, but losing it changes nothing: others cover, so its dependability is 100.0% and its score 100.0.")
    assert rows[prn[lowered]].endswith("It is 30.0% likely to leave service within 12 months, and no other satellite can cover for it, so its dependability is 70.0% and its score 66.0.")
    assert rows[prn[orbit_lower]].endswith("It is 30.0% likely to leave service within 12 months, and without it a position is 20% less accurate on average, so its dependability is 94.0% and its score 57.5.")
    assert "its score" not in rows[prn[unread]] and "its score" not in rows[prn[calm_one]]
    assert "its score" not in almanac_risk.card_html("Galileo", _reading(snap))   # no readings, no clause


def test_a_high_risk_satellite_with_no_score_gets_no_score_clause():
    """23 Dec: COSMOS 2434 lost its plane in the registry, so it had no orbit score and so no score, while its
    dependability was known; formatting the missing score took the whole GLONASS page down."""
    snap = build_snapshot(live_inputs()[0])
    names = {svn: name for name, svn in almanac_status.svns("Galileo", snap).items()}
    prn = {row["svn"]: row.get("prn") or row["svn"] for row in snap["satellites"]}
    high = next(svn for svn in names if almanac_risk.risk.card(snap, svn)["word"] == "High risk")
    readings = {names[high]: {"score": None, "health": None, "dependability": 99.9, "likely": "30.0% likely to leave service within 12 months, and " + LOSS_SOME.format(share="0.5%")}}
    row = _rows(almanac_risk.card_html("Galileo", _reading(snap), readings))[prn[high]]
    assert row.startswith("High risk.") and "its score" not in row


def test_the_headline_says_how_many_satellites_no_plane_counts_and_what_they_lack():
    """24 Dec: BeiDou-3's IGSO & GEO card read "4 of 7 satellites" on a page that tracks 10: three have no slot listed."""
    html = almanac_risk.card_html("BeiDou-3", _reading(build_snapshot(live_inputs()[0])))
    counted = int(re.search(r"of (\d+) satellites", _headline(html)).group(1))
    left = len(almanac_status.dashboard_registry_rows("BeiDou-3")) - counted
    assert left > 1 and _headline(html).endswith(f"{left} more have no slot listed and are in no plane here.")

    def line(tracked, word="high"):
        return almanac_risk._high_line([{"word": "Low risk", "inputs": {"satellites": {"E201": {"word": word}}}}], tracked)
    assert line({"E201": None}).endswith("high risk or out of service.")   # no slot, but its orbit places it (medium orbit)
    assert line({"E201": "A1", "E202": None}).endswith("1 more has no slot listed and is in no plane here.")
    assert line({"E201": "A1", "E202": "A9"}).endswith("1 more is in no plane here.")   # it has a slot: no other reason is given
    assert line({"E202": None}, "low") == "No plane is high risk. 1 satellite has no slot listed and is in no plane here."


def test_the_finding_counts_the_satellites_past_their_design_life_and_says_if_they_still_work():
    def sat(used, status="in service", word="High risk", reached="2020-05-01"):
        return {"word": word, "inputs": {"used_fraction": used, "design_life_date": reached, "operating_status": {"value": status}}}
    fleet = {"G01": sat(1.2), "G02": sat(1.5, reached="2008-01-09"), "G03": sat(0.9), "G04": sat(0.1), "G05": sat(None)}
    assert almanac_risk.finding(fleet, "The next planned launch: 2029") == (
        "2 of 5 satellites are past their design life. The next planned launch: 2029",
        "All 2 are still in service. G02 reached its design life first, in January 2008.")
    # a status we do not know is never said to be out of service
    assert almanac_risk.finding({**fleet, "G01": sat(1.2, "unknown")}, "")[1].startswith("1 of the 2 is known to be in service.")
    assert almanac_risk.finding({"G03": fleet["G03"], "G04": fleet["G04"]}, "")[0] == "No satellite is past its design life; 1 of 2 is in the last fifth of it"
    assert almanac_risk.finding({"G05": fleet["G05"]}, "")[0] == "No design life is held for these satellites"
    assert [almanac_risk._life(card) for card in [*fleet.values(), sat(1.1, word="Out of service")]] == ["drop", "drop", "late", "ok", "idle", "bad"]


def test_a_planes_own_word_shows_only_where_the_planes_differ():
    html = almanac_risk.card_html("GPS", _reading(build_snapshot(live_inputs()[0])))
    faces = re.findall(r'<div class="risk-plane-face">(.*?)</div>', html)
    assert len(faces) == 6 and len(set(re.findall(r"risk-word [a-z]+", html))) == 1 and not any("risk-plane-word" in face for face in faces)
    assert all(face.count("sg-sq ") == int(re.search(r"\d+ of (\d+) past", face).group(1)) for face in faces)
    html = almanac_risk.card_html("Galileo", _reading(build_snapshot(live_inputs()[0])))
    assert all("risk-plane-word" in face for face in re.findall(r'<div class="risk-plane-face">(.*?)</div>', html))


@pytest.mark.parametrize("page, name", [("NavIC", r"(?:IRNSS|NVS)-\w+"), ("QZSS", r"QZS-\w+"), ("GPS", r"G\d+")])
def test_the_finding_names_a_satellite_as_the_page_does(page, name):
    """29 Dec: NavIC's said "I01 reached its design life first" under tiles that say IRNSS-1A."""
    html = almanac_risk.card_html(page, _reading(build_snapshot(live_inputs()[0])))
    first = re.search(r"([\w-]+) reached its design life first", html)
    assert first is None or re.fullmatch(name, first.group(1)), first.group(1)
