"""The glossary on the Library (ui/glossary.py): every entry complete, no term defined twice, an address for each."""
import re
from pathlib import Path

import pytest

from ui import glossary, nutshell
from ui import glossary_settings as gs


@pytest.mark.parametrize("term", gs.TERMS)
def test_every_entry_is_complete(term):
    entry = gs.TERMS[term]
    assert entry["term"] and entry["means"].endswith(".") and (not entry["more"] or entry["more"].endswith("."))
    assert re.fullmatch(r"[a-z0-9-]+", term)   # it is part of an address
    assert entry["sources"] and all(name and re.match(r"https://|/library\?rule=", href) for name, href in entry["sources"])
    assert entry["pages"] and set(entry["pages"]) <= set(glossary.pages())
    assert not entry["picture"] or entry["picture"] in nutshell.PICTURES
    said = f'{entry["means"]} {entry["more"]}'
    assert "almanac" not in said.lower() and not re.search(r"\bsystems?\b", said)   # the dashboard's own words


def test_no_term_or_symbol_is_defined_twice():
    names = [entry["term"].lower() for entry in gs.TERMS.values()]
    symbols = [symbol for entry in gs.TERMS.values() for symbol in entry["symbol"].split(", ") if symbol]
    assert len(names) == len(set(names)) and len(symbols) == len(set(symbols))
    assert len({entry["means"] for entry in gs.TERMS.values()}) == len(gs.TERMS)


def test_the_page_lists_every_term_once_from_a_to_z():
    ids = re.findall(r'class="gl-row" id="([^"]+)"', glossary.html())
    assert sorted(ids) == sorted(map(glossary.anchor, gs.TERMS)) and len(ids) == len(set(ids))
    filed = [gs.TERMS[i.removeprefix("term-")]["az"].lower() for i in ids]
    assert filed == sorted(filed)


def test_each_term_has_an_address_and_only_a_known_one_is_followed():
    for term in gs.TERMS:
        assert glossary.jump(glossary.link(term).removeprefix("/library?term=")) == glossary.anchor(term)
    assert glossary.jump("DELTA-V") == "term-delta-v"
    assert [glossary.jump(asked) for asked in (None, "", "nonsense", '"><script>')] == [None] * 4
    with pytest.raises(KeyError):
        glossary.link("nonsense")


def test_a_satellites_window_holds_the_scores_glossary_link_for_a_finger_and_the_tooltip_stays_shut_behind_it():
    """A tap on the score opens the card's window, not its tooltip (Grok's review, 25 Dec: the window covered the link)."""
    from test_satellite_score import _reading
    from ui import glossary, surfaces
    tile = surfaces.calm_tile("S", score=90.0, slot="in slot", slot_status="ok", scored=_reading(90.0))
    face, window = tile.split('<div class="sat-detail calm-detail">')
    assert glossary.link("score") in face and glossary.link("score") in window
    css = Path("ui/theme.css").read_text()
    kept = ":has(.tt-trigger:focus-visible:not(.calm-detail *), .tt-card a:focus:not(.calm-detail *))"
    assert f".calm-card{kept} :is(.calm-detail, .calm-scrim) {{ opacity: 0; visibility: hidden" in css
    assert f".calm-card:focus-within:not({kept}) .tt:not(.calm-detail *) > .tt-card {{ visibility: hidden" in css


def test_the_help_on_lost_clocks_links_the_two_sources_its_tooltip_no_longer_shows():
    from ui import limits, nutshell_health
    from views import home
    for name, url in limits.CLOCK_SUPPLIER["NavIC"][1]:
        link = f'href="{url}" target="_blank" rel="noopener noreferrer">{name}</a>'
        assert link in home._how() and link in nutshell_health.method({"name": "NavIC", "score_parts": []})[1]
