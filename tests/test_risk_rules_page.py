"""The risk rules on the Library: built from the rules the code holds, and every risk-rules link lands on them."""
import ast
import re
from pathlib import Path
from urllib.parse import parse_qs, urlparse
from datetime import date

import pytest

from almanac import settings
from analysis import stop_chance
from evidence.registry_settings import REGISTRY_STOPS_FILE
from evidence.registry_tables import read_table
from ui import almanac_risk, risk_rules, satellite_score
from ui.overview_settings import RISK_ENGINE_SOURCE
from tests.test_almanac_risk_card import _reading, build_snapshot

ROOT = Path(__file__).resolve().parent.parent
LOSS = {"base": 0.95, "by_satellite": {"IRNSS-1B": 1.0}, "made": "m", "day": "21 Dec", "file": "NavIC-2026-12-21"}


def _page(loss=LOSS):
    return risk_rules.html(_reading(build_snapshot()), loss)


def _anchors(html):
    return set(re.findall(r'id="([^"]+)"', html))


def test_the_page_lists_every_rule_with_its_id_beside_its_sentence():
    html = _page()
    for rule, sentence in settings.RISK_FINDING_RULES.items():
        row = re.search(rf'id="{risk_rules.anchor(rule)}".*?</div></div>', html, re.S)
        assert row, rule
        assert f">{rule}<" in row.group(0) and sentence.replace("'", "&#x27;") in row.group(0), rule
    assert html.index('id="risk-rule-s1"') < html.index('id="risk-rule-p1"') < html.index('id="risk-rule-c1"')


def test_the_chain_comes_first_and_the_words_in_their_order():
    html = _page()
    chain = html.index("risk-rules-chain")
    assert chain < html.index('id="risk-rule-s1"')
    assert [w for w in re.findall(r"Satellite|Plane|Constellation", html[chain:html.index("</ol>", chain)])][:3] == \
        ["Satellite", "Plane", "Constellation"]
    words = [settings.RISK_WORDS[value] for value in settings.RISK_SEVERITY]
    at = [html.index(f"<span>{word}</span>") for word in words]
    assert at == sorted(at)


def test_the_score_rule_works_today_s_navic_example():
    html = _page()
    assert "100 × (1 − probability of leaving service × loss)" in html
    said = re.search(r"IRNSS-1B \(NavIC\) has used (\d+)% .*?within 12 months is ([\d.]+);.*?= ([\d.]+)\.", html)
    assert said and int(said[1]) > 100 and float(said[3]) == pytest.approx(100 * (1 - float(said[2])), abs=0.06)   # its loss is 1


def test_every_constellation_s_record_of_stops_is_said_and_linked():
    html = _page()
    for name, own in stop_chance.records(date(2026, 12, 17)).items():   # the snapshot's day
        assert f"{own['stops']} of {own['satellites']} satellites" in html, name
    assert "registry/stops.csv" in html and "next 12 months" in html
    assert "BeiDou-2 and BeiDou-3" in html and ">BeiDou-3<" not in html   # its five stops are BeiDou-2 satellites
    assert "planned retirements included" in html
    reported = [row for row in read_table(REGISTRY_STOPS_FILE) if row["stopped_on"] == "2025-07-24"]
    assert len(reported) == 4 and all(row["name"].removeprefix("IRNSS-") in risk_rules.rs.STOPS_UNSURE["NavIC"] for row in reported)
    assert risk_rules.rs.STOPS_UNSURE["NavIC"] in html
    past = stop_chance.tested(date(2026, 12, 17))
    assert f"it expected {past['expected']:.0f} satellites in all" in html and f"{past['left']} did" in html


def test_the_example_waits_for_its_loss():
    assert "not published yet" in _page(loss=None)


def test_version_and_freshness_are_said_in_words():
    assert risk_rules.summary(_reading(build_snapshot())) == "version 1, published 17 Dec 2026 · 13 rules"
    assert risk_rules.summary(None) == "version 1, not published yet · 13 rules"


def test_every_source_named_is_a_dotted_link_and_the_data_sits_at_the_foot():
    html = _page()
    links = re.findall(r'<a class="([^"]*)" href="([^"]+)"', html)
    assert links and all("tt-src" in classes for classes, _ in links)
    data = [href for _, href in links if href.endswith("/v1/snapshot/latest")]
    assert len(data) == 1 and html.rindex(data[0]) > html.index('id="risk-rule-c1"')


def test_every_risk_rules_link_resolves_to_its_rule_on_the_page():
    anchors = _anchors(_page())
    words, link = RISK_ENGINE_SOURCE
    assert words == "OpenGNSS risk rules v1" and "almanac" not in link.lower()

    def lands(href):
        url = urlparse(href)
        assert url.path == "/library", href
        target = risk_rules.jump(parse_qs(url.query)["rule"][0])
        assert target == "" or target in anchors, href
        return target

    assert all(lands(risk_rules.link(rule)) for rule in settings.RISK_FINDING_RULES)
    assert lands(risk_rules.link()) == ""
    assert risk_rules.jump("nonsense") is None and risk_rules.jump(None) is None
    # a satellite's score cites the rules and the record its chance comes from
    snap = build_snapshot()
    read = satellite_score.readings("NavIC", {"IRNSS-1B": 90.0}, _reading(snap), LOSS)["IRNSS-1B"]
    rules = [href for words, href in read["sources"] if words == RISK_ENGINE_SOURCE[0]]
    assert rules and lands(rules[0]) == ""
    assert any(href.endswith("registry/stops.csv") for _, href in read["sources"])
    # and the Risk card's own link, in each detail
    card = almanac_risk.card_html("NavIC", _reading(snap))
    hrefs = re.findall(r'href="(/library\?[^"]+)"', card)
    assert hrefs and all(lands(href.replace("&amp;", "&")) for href in hrefs)


def _shown_strings(path):
    """The string constants of a module that are not docstrings."""
    tree = ast.parse(path.read_text())
    docs = {id(node.body[0].value) for node in ast.walk(tree)
            if isinstance(node, (ast.Module, ast.FunctionDef, ast.ClassDef, ast.AsyncFunctionDef)) and node.body
            and isinstance(node.body[0], ast.Expr) and isinstance(node.body[0].value, ast.Constant)}
    return [node.value for node in ast.walk(tree)
            if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in docs]


def test_no_public_page_says_almanac():
    """The engine's name stays inside: the public pages (views/ and ui/, not the console's two pictures of the system)
    never show it to a reader."""
    console_only = ("system_design.py", "hosting.py")
    files = [*ROOT.glob("views/*.py"), *(p for p in ROOT.glob("ui/**/*.py") if p.name not in console_only)]
    assert not [p for p in files if re.search(r"import.*\b(system_design|hosting)", p.read_text())]   # no public page can show them
    said = [(p.relative_to(ROOT), s) for p in files for s in _shown_strings(p) if "Almanac" in s]
    assert not said, said
    assert "Almanac" not in _page()


def test_a_constellation_with_no_design_life_held_says_no_data(monkeypatch):
    held = [satellite for satellite in stop_chance._counted() if satellite[0] != "NavIC"]
    monkeypatch.setattr(stop_chance, "_counted", lambda: held)
    stop_chance.records.cache_clear(), stop_chance.tested.cache_clear()
    try:
        assert risk_rules.rs.STOPS_NONE in risk_rules._stops(None)
    finally:
        stop_chance.records.cache_clear(), stop_chance.tested.cache_clear()


def test_the_record_says_that_a_satellite_counted_as_gone_may_still_broadcast():
    """COSMOS 2434 moved to R30 on 10 December and still broadcasts: a reader who hears it must not find the page wrong."""
    html = risk_rules.html({"snapshot": None}, None)
    assert "still broadcast" in risk_rules.rs.STOPS_UNSURE["GLONASS"] and risk_rules.rs.STOPS_UNSURE["GLONASS"] in html
    assert " a 8" not in html and " a 11" not in html   # "a 8.4% probability"


def test_the_record_s_rows_say_which_year_what_the_test_knew_and_who_is_left_out():
    """GPT's and DeepSeek's reviews, 26 and 27 Dec 2026."""
    html = risk_rules.html({"snapshot": None}, None)
    assert "in the 12 months around the end of its design life" in html and "a year for one at the end" not in html
    # NAVSTAR 53 left on 2 Dec 2021 and was declared removed on 18 Jan 2022: the day is our record's, not what was known then
    assert "departures dated before it (with the corrected dates and the design lives we hold today, not those known at the time)" in html and "from only what had happened by then" not in html
    assert "GSAT0201 and GSAT0202" in html and "never part of the service" not in html   # usable as extras, 2020 to 2021
