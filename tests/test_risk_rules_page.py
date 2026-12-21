"""The risk rules on the Library: built from the rules the code holds, and every risk-rules link lands on them."""
import ast
import re
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from almanac import settings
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
    assert "100 × (1 − chance × loss)" in html
    assert "IRNSS-1B" in html and "0.3" in html and "= 70.0" in html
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
    # a satellite's score cites the rule that set its risk word
    snap = build_snapshot()
    read = satellite_score.readings("NavIC", {"IRNSS-1B": 90.0}, _reading(snap), LOSS)["IRNSS-1B"]
    rules = [href for words, href in read["sources"] if words == RISK_ENGINE_SOURCE[0]]
    assert rules and lands(rules[0]) == risk_rules.anchor("S4")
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
    """The engine's name stays inside: the public pages (views/ and ui/, not the console's system design) never show
    it to a reader."""
    files = [*ROOT.glob("views/*.py"), *(p for p in ROOT.glob("ui/**/*.py") if p.name != "system_design.py")]
    said = [(p.relative_to(ROOT), s) for p in files for s in _shown_strings(p) if "Almanac" in s]
    assert not said, said
    assert "Almanac" not in _page()
