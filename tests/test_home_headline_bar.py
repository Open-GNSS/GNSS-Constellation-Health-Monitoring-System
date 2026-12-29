"""Home headline: one line, four-part bar, operating-status share in the score."""
import re
from html import unescape

import pytest

from ui import almanac_status, system_summary
def _sat(operating_status, ok=True, broadcast="ok", name="A"):
    return {"name": name, "group": "GEO", "orbit": True, "station": True, "clock_steady": True, "care": True,
            "broadcast": broadcast, "operating_status": operating_status, "ok": ok, "placed": ok,
            "score": 90.0, "state": "in", "parts": {}}


def test_measures_usable_from_operating_status_not_broadcast_flags():
    sats = [_sat("in service")] * 3 + [_sat("not usable", ok=False)] + [_sat("unknown", ok=False)] * 2
    for sat in sats:
        sat["broadcast"] = "bad"
    measured = system_summary._measures(sats, "Galileo")
    assert measured["usable"] == (3, 6)   # in service stands; with no status, its own unhealthy flag says not usable


def test_no_snapshot_is_no_score():
    sats = [_sat(None)] * 4
    for sat in sats:
        sat["broadcast"] = "bad"
    measured = system_summary._measures(sats, "Galileo")
    assert measured["usable"] is None
    assert measured["score"] is None and measured["kept_score"] == 100


def test_count_words_writes_no_data_not_unknown():
    words = almanac_status.count_words({"unknown": 2, "almanac_line": "Operating status as of 06:41 UTC"}, "count")
    assert "no data" in words and "unknown" not in words
    both = almanac_status.combine([{"silent": 4, "not_usable": 1, "unknown": 1, "almanac_line": "as of 06:41 UTC"}])
    assert almanac_status.count_words(both, "healthy") == "healthy · 4 silent · 1 not usable · 1 no data · as of 06:41 UTC"


def _healthy_rows(html):
    """The healthy status's table: {constellation: how many}."""
    card = html.split("in service, healthy and in place</span><span class=\"tt-items", 1)[1].split("tt-lead", 1)[0]
    return dict(re.findall(r'mk-name">([^<]+)</span></b> <span class="tt-v"><b class="num">(\d+)</b> of', card))


def _fixture_wholes():
    return {
        "A": {"name": "A", "healthy": 2, "total": 4, "unknown": 1,   # total: no data in it
              "almanac_line": "Operating status as of 17 Dec 13:43 UTC",
              "sats": [
                  {"name": "SAT1", "group": "GEO", "ok": True, "placed": True, "operating_status": "in service", "score": 90,
                   "state": "in", "broadcast": "ok", "parts": {}},
                  {"name": "SAT2", "group": "GEO", "ok": False, "placed": False, "operating_status": "in service", "score": 50,
                   "state": "in", "broadcast": "bad", "parts": {}},
                  {"name": "SAT3", "group": "GEO", "ok": False, "placed": False, "operating_status": "not usable", "score": 90,
                   "state": "in", "broadcast": "ok", "parts": {}},
                  {"name": "SAT4", "group": "GEO", "ok": False, "placed": False, "operating_status": "unknown", "score": 90,
                   "state": "in", "broadcast": "ok", "parts": {}},
              ]},
        "B": {"name": "B", "healthy": 1, "total": 2, "unknown": 0,
              "almanac_line": "Operating status as of 17 Dec 13:43 UTC",
              "sats": [
                  {"name": "SAT5", "group": "GEO", "ok": True, "placed": True, "operating_status": "in service", "score": 95,
                   "state": "in", "broadcast": "ok", "parts": {}},
                  {"name": "SAT6", "group": "GEO", "ok": False, "placed": False, "operating_status": "in service", "score": 70,
                   "state": "in", "broadcast": "ok", "parts": {}},
              ]},
    }


def test_headline_renders_four_parts_tooltips_and_one_status_time():
    from views import home
    html = home._headline(_fixture_wholes())
    assert "3 of 6" in html and "in service, healthy and in place" in html
    assert html.count("as of") == 1
    assert "no data" in html and "unknown" not in html
    assert 'class="home-bar-seg ok"' in html and 'class="home-bar-seg warn"' in html
    assert 'class="home-bar-seg no"' in html and 'class="home-bar-seg none"' in html
    assert "home-bar-seg no" in html   # one not-usable satellite; no part with count zero is drawn
    plain = unescape(html)
    assert "SAT3" in plain and "SAT4" in plain
    assert "not counted healthy" in html


def test_only_the_first_number_of_x_of_y_counts_up(monkeypatch):
    """Both together would read "3 of 3" half way: everything healthy."""
    monkeypatch.undo()   # tests/conftest.py replaces count_up.figure() by its value
    from views import home
    html = home._headline(_fixture_wholes(), waited=True)
    assert 'data-figure="healthy" data-waited>3</span> of 6<' in html


def test_what_is_still_being_counted_has_its_place_and_never_reads_as_a_zero():
    from views import home
    html = home._headline()
    assert "across 6 constellations" in html and 'aria-busy="true"' in html
    assert '<div class="home-bar" role="img"' in html and "home-bar-seg" not in html
    card = home._waiting("GPS")
    assert "GPS" in card and 'aria-label="Score loading"' in card and "United States" in card
    for drawn in (html, card):   # every 00 is hidden from a screen reader
        assert drawn.count("to-come") == drawn.count('class="to-come" aria-hidden="true">00') > 0


def test_home_settings_how_never_says_almanac():
    from ui import home_settings
    blob = str(home_settings.HOW)
    assert "Almanac" not in blob

def test_the_bar_counts_every_satellite_the_line_counts_set_aside_included_and_drops_an_empty_part():
    """18 Dec: the bar's parts are the same satellites as "x of y" plus the no-data ones; a set-aside satellite is in
    the total (Need help: "in the total, never judged"), so it is in the bar too. A part with none is not drawn."""
    import re
    from views import home
    wholes = _fixture_wholes()
    wholes["B"]["sats"].append({"name": "SAT7", "group": "set aside", "ok": False, "placed": False, "operating_status": "not usable",
                                "score": None, "state": "left", "broadcast": None, "parts": {}})
    wholes["B"]["total"] += 1
    html = home._headline(wholes)
    counts = [int(n) for n in re.findall(r'<b class="num">(\d+)</b>(?! of)', html)]
    in_rows = [int(n) for n in re.findall(r'<b class="num">(\d+)</b> of', html)]   # the tables' rows count the same satellites
    total = sum(whole["total"] for whole in wholes.values())   # DeepSeek, 18 Dec: one denominator, no data in it
    assert sum(counts) == sum(in_rows) == total == 7 and f"3 of {total}" in html and "SAT7" in unescape(html)
    assert "flagged unhealthy: SAT2" in unescape(html)   # each not-counted-healthy one with its reason
    wholes["A"]["sats"] = [sat for sat in wholes["A"]["sats"] if sat["operating_status"] != "unknown"]
    assert "home-bar-seg none" not in home._headline(wholes) and "no data" not in home._headline(wholes)


def test_the_healthy_part_lists_how_many_in_each_constellation_not_every_name():
    """18 Dec: 106 names in one tooltip is a text dump; the healthy part says how many in each constellation."""
    from views import home
    html = unescape(home._headline(_fixture_wholes()))
    assert _healthy_rows(html) == {"A": "1", "B": "1"} and "SAT1" not in html and "SAT5" not in html
    assert "SAT3" in html and "SAT4" in html   # the other parts still name each satellite


def test_a_part_lists_its_satellites_with_numbers_in_number_order():
    from views import home
    sats = [{"name": f"BeiDou-3 M{n}"} for n in (10, 9, 2)]
    assert [sat["name"] for sat in sorted(sats, key=home._by_name)] == ["BeiDou-3 M2", "BeiDou-3 M9", "BeiDou-3 M10"]


def test_a_status_other_than_in_service_not_usable_or_unknown_stays_outside_the_bar_as_it_stays_outside_the_count():
    """DeepSeek review, 18 Dec: a testing, spare or retired satellite is in neither "x of y" nor "no data"."""
    from views import home
    wholes = _fixture_wholes()
    wholes["A"]["sats"].append({"name": "SAT8", "group": "GEO", "ok": False, "placed": False, "operating_status": "testing",
                                "score": 90, "state": "in", "broadcast": "ok", "parts": {}})
    html = unescape(home._headline(wholes))
    assert "SAT8" not in html and '<b class="num">1</b> no data' in html


def test_the_in_service_row_says_a_satellites_own_status_not_no_data():
    """DeepSeek review, 18 Dec: testing, spare and retired are statuses we hold, not no data."""
    from views import home
    whole = dict(_fixture_wholes()["A"])
    whole["sats"] = [dict(sat, operating_status=status, state=palette_in(), orbit=True, station=True, clock_steady=True,
                          care=None, score=90.0) for sat, status in zip(whole["sats"], ("in service", "testing", "spare", "unknown"))]
    whole.update(burn_record=None, score_parts=[("orbit", 100.0, 1.0)], usable=(1, 1), usable_part=(1, 1, 1.0),
                 name="Galileo")
    html = unescape(home._heat(whole, 0))
    assert "testing" in html and "spare" in html


def palette_in():
    from ui import palette
    return palette.SLOT_IN


def test_a_set_aside_satellite_in_service_is_listed_as_set_aside_not_by_a_missing_score():
    """DeepSeek review, 18 Dec: the card face says "set aside"; the bar's tooltip says the same."""
    from views import home
    wholes = _fixture_wholes()
    wholes["B"]["sats"].append({"name": "SAT9", "group": "set aside", "ok": False, "placed": False, "operating_status": "in service",
                                "score": None, "state": "left", "broadcast": None, "parts": {}})
    html = unescape(home._headline(wholes))
    assert "set aside: SAT9" in html and "no score" not in html


def test_the_in_service_row_leaves_a_set_aside_satellite_out_of_its_squares_as_out_of_its_count():
    """Grok review, 18 Dec: the row's squares are its count's. 25 Dec: a set-aside satellite is in neither."""
    from views import home
    whole = dict(_fixture_wholes()["A"])
    whole["sats"] = [dict(sat, group="set aside" if at == 0 else "GEO", operating_status="in service", state=palette_in(),
                          orbit=True, station=True, clock_steady=True, care=None, score=90.0)
                     for at, sat in enumerate(whole["sats"])]
    whole.update(burn_record=None, score_parts=[("orbit", 100.0, 1.0)], usable=(3, 3), usable_part=(3, 3, 1.0),
                 name="Galileo")
    html = home._heat(whole, 0)
    row = html.split(">in service<", 1)[1].split("says healthy", 1)[0]
    assert row.count("sg-sq ok") == 3 and "3 of 3" in row


def test_the_counting_line_is_the_loaded_line_with_its_figures_still_to_come():
    """Grok review, 18 Dec: while counting, the same words and time slot, so the cards below do not move."""
    from views import home
    html = home._headline()
    assert "in service, healthy and in place, across 6 constellations" in html and "Operating status as of …" in html


def test_a_status_with_no_time_never_says_unknown():
    """Grok review, 18 Dec: a snapshot whose as_of cannot be read said "Operating status as of unknown"."""
    line = almanac_status._age_line({"snapshot": {"as_of": {}}, "live": True})
    assert "unknown" not in line and line.startswith("Operating status as of")


def test_one_mark_means_one_thing_across_the_bar_and_the_cards():
    """Founder's rule (18 Dec, twice): a red square meant "set aside" on the cards and "not usable" on the bar, and one
    amber diamond meant four things. Every mark on Home means one thing wherever it is drawn: the bar's legend, each
    card's face and key, and the explainer's points."""
    import re
    from pathlib import Path
    from views import home
    from ui.home_settings import HEADLINE_BAR, HOW
    meaning = dict(HEADLINE_BAR) | {"accent": home.NEW_WORDS}
    assert len(set(meaning.values())) == len(meaning)
    # a card's face and key: the bar's parts, in the bar's words
    system = {"name": "NavIC", "sats": _card_sats(), "settling": {"NVS-03": "settling"}, "total": 6}
    split = home._split(system)
    assert [(kind, words) for kind, words, _ in split] == list(meaning.items())
    face = home._counted(system, split)
    assert set(re.findall(r'<i class="([a-z]+)"></i>', face)) == set(meaning)
    # the explainer: each mark beside its part's own words
    marked = [(point[2][5:], point[0]) for _, _, points in HOW for point in points
              if not isinstance(point, str) and point[2].startswith("mark:")]
    assert {kind for kind, _ in marked} == set(dict(HEADLINE_BAR))
    for kind, term in marked:
        assert term.lower() == meaning[kind], (kind, term)
    # each mark has its own shape in the theme (round, diamond, cross, dash, ring)
    css = Path("ui/theme.css").read_text()
    for kind in meaning:
        assert re.search(rf"\.dots i\.{kind}\b", css), kind

def _reading():
    return {"snapshot": {"satellites": [], "as_of": {}}, "live": True}


def test_a_card_counts_every_satellite_once_in_one_denominator(monkeypatch):
    """NavIC's card said "3 of 4 healthy and in place · 5 no data" for a constellation of 9: two denominators for one
    fact. The total is every satellite the bar counts: in service, not usable and no data."""
    from almanac import snapshot as almanac_snapshot
    statuses = {"in service": 4, "unknown": 5}
    picked = {f"S{status[:2]}{at}": status for status, n in statuses.items() for at in range(n)}
    sats = [_sat(None, name=name) for name in picked]
    monkeypatch.setattr(almanac_snapshot, "current", lambda snapshot, field: {
        name: {"value": picked[name]} for name in picked} if field == "operating_status" else {})
    monkeypatch.setattr(almanac_status, "dashboard_registry_rows", lambda name: {name: {"svn": name} for name in picked})
    counted = almanac_status.apply("NavIC", sats, _reading())
    assert counted["total"] == 9 and counted["unknown"] == 5


def test_testing_spare_and_retired_stay_outside_the_one_denominator(monkeypatch):
    from almanac import snapshot as almanac_snapshot
    picked = {"A": "in service", "B": "testing", "C": "unknown", "D": "not usable"}
    sats = [_sat(None, name=name) for name in picked]
    monkeypatch.setattr(almanac_snapshot, "current", lambda snapshot, field: {
        name: {"value": value} for name, value in picked.items()} if field == "operating_status" else {})
    monkeypatch.setattr(almanac_status, "dashboard_registry_rows", lambda name: {name: {"svn": name} for name in picked})
    assert almanac_status.apply("Galileo", sats, _reading())["total"] == 3   # the bar's parts: A, C, D


def _card_sats():
    from ui import palette
    base = {"group": "GEO", "score": 95.0, "state": palette.SLOT_IN, "broadcast": "ok", "parts": {}}
    return ([{**base, "name": "H1", "ok": True, "placed": True, "operating_status": "in service"}]
            + [{**base, "name": "N1", "ok": False, "placed": False, "operating_status": "unknown", "group": "set aside",
                "state": palette.SLOT_LEFT}]
            + [{**base, "name": "W1", "ok": False, "placed": False, "operating_status": "in service", "group": "set aside",
                "state": palette.SLOT_LEFT}]
            + [{**base, "name": f"W{at}", "ok": False, "placed": False, "operating_status": "in service", "score": 70.0} for at in (2, 3)]
            + [{**base, "name": "S1", "ok": False, "placed": False, "operating_status": "unknown", "broadcast": "silent"}]
            + [{**base, "name": "X1", "ok": False, "placed": False, "operating_status": "not usable"}])


def test_a_card_has_the_bar_parts_and_no_mark_of_its_own():
    """The NavIC card showed "2 set aside" beside a red square while the bar's red mark is "not usable, by its
    operator". A card's states are the bar's parts, each satellite in the part its operating status puts it."""
    from views import home
    from ui.home_settings import HEADLINE_BAR
    system = {"name": "NavIC", "sats": _card_sats(), "settling": {}}
    split = home._split(system)
    assert [(kind, count) for kind, _, count in split] == [("ok", 1), ("warn", 3), ("silent", 1), ("no", 1), ("none", 1)]
    assert [meaning for _, meaning, _ in split] == [label for _, label in HEADLINE_BAR]
    assert "set aside" not in [meaning for _, meaning, _ in split]


def test_the_amber_mark_is_one_part_whose_reasons_are_named_after_it():
    """One amber diamond meant four things (health under 80, off its slot, off its plane, not in the broadcast file).
    It now means the bar's one part, "in service, not counted healthy", and the reasons follow it in words."""
    from views import home
    system = {"name": "NavIC", "sats": _card_sats(), "settling": {}, "total": 6}
    counted = home._counted(system, home._split(system))
    assert counted.count('<i class="warn"></i>') == 1
    assert '<i class="warn"></i>3 in service, not counted healthy: 2 health under 80, 1 set aside' in counted
    assert '<i class="no"></i>1 not usable, by its operator' in counted and '<i class="none"></i>1 no data' in counted
    assert 'class="bad"' not in counted


def test_a_card_foot_sentence_is_shown_whole(monkeypatch):
    """The foot line was cut with "…" ("within 30 days to stay inside the longitude…"): the card takes its text's size."""
    from pathlib import Path
    from views import home
    from ui import three_measures
    monkeypatch.setattr(home, "_heat", lambda system, index: "")
    monkeypatch.setattr(three_measures, "record_line", lambda name, foot_html="": "")
    system = {"name": "NavIC", "sats": _card_sats(), "settling": {}, "parts": [], "score": 70,
              "healthy": 1, "total": 6, "unknown": 1, "burn_record": None, "score_parts": [], "usable": (4, 5)}
    long = "1 of 8 satellites needs an east-west manoeuvre within 30 days to stay inside the longitude deadband"
    html = home._row(system, sentence=long)
    assert long in html and "1 of 6 in service, healthy and in place" in html
    # the face gives that count once; with none healthy there is no such part, so a line of its own says 0 of 6
    face = html[html.index("face-head"):html.index("</summary>")]
    assert len(re.findall(r"\d+ (?:of \d+ )?(?:in service, )?healthy and in place", re.sub(r'aria-label="[^"]*"', "", face))) == 1
    none = {**system, "healthy": 0, "sats": [s for s in _card_sats() if not s["ok"]], "total": 5}
    assert "0 of 5 healthy and in place" in home._row(none)
    teaser = html[html.index("sys-teaser"):]
    assert "clamp" not in teaser[:teaser.index(">")]
    css = Path("ui/theme.css").read_text()
    rule = css[css.index("details.sys.card .sys-teaser {"):]
    assert "ellipsis" not in rule[:rule.index("}")] and "clamp" not in rule[:rule.index("}")]


def test_the_score_share_names_its_set():
    """D1: "4 of 9" beside "In service 4 of 4": the share's count says what it counts."""
    from ui import three_measures
    html = three_measures.score_sum({"name": "NavIC", "score": 70, "usable_part": (4, 4, 1.0),
                                     "score_parts": [("clock", 70.0, 1.0)]})
    assert "In service and not silent" in html and "4 of 4 satellites" in html


def test_the_funnel_counts_every_row_of_the_same_satellites():
    """D1: Overview said "3 of 4" in its headline and "3 of 6" at the foot of its funnel. Every row is out of the
    satellites tracked, so the last row's count is the headline's."""
    import pandas as pd
    from ui import nutshell_health as nh
    from tests.test_nutshell_health import _measured
    result = {"health": pd.DataFrame({"Satellite": ["A", "B", "C"]}), "set_aside": ["D"], "moving": {}}
    html = nh.funnel(_measured(), result)
    assert html.count("</b> of 4") == 3, html
    # Grok, 18 Dec: a new satellite (and one testing, spare or retired) is drawn but is outside the header's count,
    # so it is outside every row's count too: the header says "1 of 4", so does the funnel's last row
    moving = {**result, "moving": {"E": "2026-11-01"}}
    html = nh.funnel(_measured(), moving)
    assert html.count("</b> of 4") == 3 and "of 5" not in html and "<b>E</b><br>new since" in html
    sats = _measured()["sats"] + [{"name": "F", "group": "GEO", "score": 99, "station": True, "ok": False, "placed": False,
                                   "operating_status": "retired"}]
    sats = [{**sat, "operating_status": sat.get("operating_status", "in service")} for sat in sats]
    html = nh.funnel(_measured(sats=sats, total=4), result)
    assert html.count("</b> of 4") == 3 and "<b>F</b>" in html


def test_no_reader_facing_unknown_for_no_data():
    """D7: "unknown" and "no data" for one state; the dashboard says "no data"."""
    from ui import orbit_age
    from pathlib import Path
    assert orbit_age._broadcast_items({"health": None})[0][2] != "unknown"
    assert "or unknown" not in Path("ui/components/world_view.py").read_text()


def test_grok_review_words_say_one_thing_each():
    """Grok's whole-diff review, 18 Dec: a retired set-aside satellite is not "in the total"; a status not read is not
    "no data"; the System design page said "unknown"; the card's score note names the share's set."""
    from pathlib import Path
    from views import home
    from ui.home_settings import HEAT_IN_SERVICE, HOW
    measured = next(items for _, title, items in HOW if title == "What is measured")
    card = dict(next(item[1] for item in measured if isinstance(item, tuple) and item[0] == "In service, not counted healthy"))
    assert "in the total" not in card["Set aside"]
    assert HEAT_IN_SERVICE[1][None][1] != "no data" and HEAT_IN_SERVICE[1]["unknown"][1] == "no data"
    assert " is unknown" not in Path("ui/components/system_design.py").read_text()
    system = {"name": "NavIC", "score_parts": [("clock", 70.0, 1.0)], "usable": (4, 4), "burn_record": None}
    assert "in service and not silent: 4 of 4 satellites" in unescape(home._how_scored(system, 0))



def test_the_opened_cards_heat_map_takes_the_whole_row():
    """Checkpoint B on a phone, 18 Dec: in a calm row's value column (146 px at 375 px) the heat map's squares had no
    room; its label stands above it and the map takes the row's whole width."""
    import re
    from pathlib import Path
    from views import home
    from ui import three_measures
    system = {"name": "NavIC", "sats": _card_sats(), "settling": {}, "parts": [], "score": 70,
              "healthy": 1, "total": 6, "unknown": 1, "burn_record": None, "score_parts": [], "usable": (4, 5)}
    html = home._row(system)
    assert re.search(r'<div class="calm-list-row calm-list-wide"><span class="calm-list-label">Key health attributes', html)
    css = Path("ui/theme.css").read_text()
    assert re.search(r"\.calm-list-row\.calm-list-wide \{[^}]*grid-template-columns: minmax\(0, 1fr\)", css)
    # on a phone the squares wrap at a size to tap (24 Dec: 32 in one line were dots), and the weights give way to them
    # (they stay in "how this is scored")
    phone = re.search(r"@media \(max-width: 640px\) \{\s*(\.sg\.counted > \.sg-row \{.*?\n)\}", css, re.S).group(1)
    assert "repeat(auto-fill, 22px)" in phone and re.search(r"\.sg\.counted\.after \.sg-w \{ display: none; \}", phone)
