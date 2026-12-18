"""Home headline: one line, four-part bar, operating-status share in the score."""
from html import unescape

import pytest

from ui import almanac_status, system_summary
def _sat(operating_status, ok=True, broadcast="ok", name="A"):
    return {"name": name, "group": "GEO", "orbit": True, "station": True, "clock_steady": True, "care": True,
            "broadcast": broadcast, "operating_status": operating_status, "ok": ok,
            "score": 90.0, "state": "in", "parts": {}}


def test_measures_usable_from_operating_status_not_broadcast_flags():
    sats = [_sat("in service")] * 3 + [_sat("not usable", ok=False)] + [_sat("unknown", ok=False)] * 2
    for sat in sats:
        sat["broadcast"] = "bad"
    measured = system_summary._measures(sats, "Galileo")
    assert measured["usable"] == (3, 4)


def test_no_snapshot_leaves_usable_none_and_score_unscaled():
    sats = [_sat(None)] * 4
    for sat in sats:
        sat["broadcast"] = "bad"
    measured = system_summary._measures(sats, "Galileo")
    assert measured["usable"] is None
    assert measured["score"] == measured["kept_score"] == 100


def test_count_words_writes_no_data_not_unknown():
    words = almanac_status.count_words({"unknown": 2, "almanac_line": "Operating status as of 06:41 UTC"}, "count")
    assert "no data" in words and "unknown" not in words


def _fixture_wholes():
    return {
        "A": {"name": "A", "healthy": 2, "total": 3, "unknown": 1, "almanac_read": True,
              "almanac_line": "Operating status as of 17 Dec 13:43 UTC",
              "sats": [
                  {"name": "SAT1", "group": "GEO", "ok": True, "operating_status": "in service", "score": 90,
                   "state": "in", "broadcast": "ok", "parts": {}},
                  {"name": "SAT2", "group": "GEO", "ok": False, "operating_status": "in service", "score": 50,
                   "state": "in", "broadcast": "bad", "parts": {}},
                  {"name": "SAT3", "group": "GEO", "ok": False, "operating_status": "not usable", "score": 90,
                   "state": "in", "broadcast": "ok", "parts": {}},
                  {"name": "SAT4", "group": "GEO", "ok": False, "operating_status": "unknown", "score": 90,
                   "state": "in", "broadcast": "ok", "parts": {}},
              ]},
        "B": {"name": "B", "healthy": 1, "total": 2, "unknown": 0, "almanac_read": True,
              "almanac_line": "Operating status as of 17 Dec 13:43 UTC",
              "sats": [
                  {"name": "SAT5", "group": "GEO", "ok": True, "operating_status": "in service", "score": 95,
                   "state": "in", "broadcast": "ok", "parts": {}},
                  {"name": "SAT6", "group": "GEO", "ok": False, "operating_status": "in service", "score": 70,
                   "state": "in", "broadcast": "ok", "parts": {}},
              ]},
    }


def test_headline_renders_four_parts_tooltips_and_one_status_time():
    from views import home
    html = home._headline(_fixture_wholes())
    assert "3 of 5" in html and "in service and in place" in html
    assert html.count("as of") == 1
    assert "no data" in html and "unknown" not in html
    assert 'class="home-bar-seg ok"' in html and 'class="home-bar-seg warn"' in html
    assert 'class="home-bar-seg no"' in html and 'class="home-bar-seg none"' in html
    assert "home-bar-seg no" in html   # one not-usable satellite; no part with count zero is drawn
    plain = unescape(html)
    assert "A 2 · B 1" in plain and "SAT3" in plain and "SAT4" in plain
    assert "not counted healthy" in html


def test_headline_while_counting_uses_ellipsis_and_empty_bar():
    from views import home
    html = home._headline()
    assert "… of …" in html and "across 6 constellations" in html
    assert '<div class="home-bar" role="img"' in html and "home-bar-seg" not in html
    from ui.home_settings import HEADLINE_BAR
    assert html.count("…") >= len(HEADLINE_BAR)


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
    wholes["B"]["sats"].append({"name": "SAT7", "group": "set aside", "ok": False, "operating_status": "not usable",
                                "score": None, "state": "left", "broadcast": None, "parts": {}})
    wholes["B"]["total"] += 1
    html = home._headline(wholes)
    counts = [int(n) for n in re.findall(r'<b class="num">(\d+)</b>', html)]
    total = sum(whole["total"] for whole in wholes.values()) + sum(whole["unknown"] for whole in wholes.values())
    assert sum(counts) == total == 7 and "SAT7" in unescape(html)
    assert "SAT2: flagged unhealthy" in unescape(html)   # each not-counted-healthy one with its reason
    wholes["A"]["sats"] = [sat for sat in wholes["A"]["sats"] if sat["operating_status"] != "unknown"]
    assert "home-bar-seg none" not in home._headline(wholes) and "no data" not in home._headline(wholes)


def test_the_healthy_part_lists_how_many_in_each_constellation_not_every_name():
    """18 Dec: 106 names in one tooltip is a text dump; the healthy part says how many in each constellation."""
    from views import home
    html = unescape(home._headline(_fixture_wholes()))
    assert "A 2 · B 1" in html and "SAT1" not in html and "SAT5" not in html
    assert "SAT3" in html and "SAT4" in html   # the other parts still name each satellite


def test_a_part_lists_its_satellites_with_numbers_in_number_order():
    from views import home
    sats = [{"name": f"BeiDou-3 M{n}"} for n in (10, 9, 2)]
    assert [sat["name"] for sat in sorted(sats, key=home._by_name)] == ["BeiDou-3 M2", "BeiDou-3 M9", "BeiDou-3 M10"]


def _unread(wholes):
    for whole in wholes.values():
        whole.update(almanac_read=False, almanac_line="Operating status not read", unknown=0)
        for sat in whole["sats"]:
            sat["operating_status"] = None
    return wholes


def test_with_no_status_read_the_line_does_not_say_in_service():
    """DeepSeek review, 18 Dec: with no operating status read, "in service" would be a claim we have no data for."""
    from views import home
    html = home._headline(_unread(_fixture_wholes()))
    assert "in service" not in html and "healthy and in place, across 2 constellations" in html
    assert "Operating status not read" in html and "home-bar-seg no" not in html and "home-bar-seg none" not in html


def test_a_status_other_than_in_service_not_usable_or_unknown_stays_outside_the_bar_as_it_stays_outside_the_count():
    """DeepSeek review, 18 Dec: a testing, spare or retired satellite is in neither "x of y" nor "no data"."""
    from views import home
    wholes = _fixture_wholes()
    wholes["A"]["sats"].append({"name": "SAT8", "group": "GEO", "ok": False, "operating_status": "testing",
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
    wholes["B"]["sats"].append({"name": "SAT9", "group": "set aside", "ok": False, "operating_status": "in service",
                                "score": None, "state": "left", "broadcast": None, "parts": {}})
    html = unescape(home._headline(wholes))
    assert "SAT9: set aside" in html and "SAT9: no score" not in html


def test_the_in_service_row_shows_a_set_aside_satellites_status_so_its_squares_match_its_count():
    """Grok review, 18 Dec: the row's count (usable) includes set-aside satellites, so its squares show their status."""
    from views import home
    whole = dict(_fixture_wholes()["A"])
    whole["sats"] = [dict(sat, group="set aside" if at == 0 else "GEO", operating_status="in service", state=palette_in(),
                          orbit=True, station=True, clock_steady=True, care=None, score=90.0)
                     for at, sat in enumerate(whole["sats"])]
    whole.update(burn_record=None, score_parts=[("orbit", 100.0, 1.0)], usable=(4, 4), usable_part=(4, 4, 1.0),
                 name="Galileo")
    html = home._heat(whole, 0)
    row = html.split(">in service<", 1)[1].split("says healthy", 1)[0]
    assert row.count("sg-sq ok") == 4 and "4 of 4" in row


def test_the_counting_line_is_the_loaded_line_with_its_figures_still_to_come():
    """Grok review, 18 Dec: while counting, the same words and time slot, so the cards below do not move."""
    from views import home
    html = home._headline()
    assert "in service and in place, across 6 constellations" in html and "Operating status as of …" in html


def test_a_status_with_no_time_never_says_unknown():
    """Grok review, 18 Dec: a snapshot whose as_of cannot be read said "Operating status as of unknown"."""
    line = almanac_status._age_line({"snapshot": {"as_of": {}}, "live": True})
    assert "unknown" not in line and line.startswith("Operating status as of")


def test_one_mark_means_one_thing_across_the_bar_and_the_cards():
    """Founder's rule via the master session, 18 Dec: on 17 Dec's build a red square meant "set aside" on the cards and
    "not usable" on the bar. Every mark on the bar's legend means on the cards what it means on the bar."""
    import re
    from pathlib import Path
    from views import home
    from ui.home_settings import HEADLINE_BAR, HEADLINE_BAR_NO_READ
    card = {kind: meaning for kind, meaning in home.STATES} | {"no": "not usable"}
    for kind, label in HEADLINE_BAR + HEADLINE_BAR_NO_READ:
        assert kind not in card or card[kind] in label, (kind, label)
    assert len({kind for kind, _ in HEADLINE_BAR}) == len(HEADLINE_BAR)
    # a satellite its operator marks not usable has that same mark on its card's face
    whole = {"sats": [{"name": "E09", "ok": False, "state": "in slot", "score": 100.0, "operating_status": "not usable",
                       "broadcast": "bad", "parts": {}}]}
    whole["sats"][0]["broadcast"] = "ok"
    assert '<i class="no"></i>1 not usable' in home._counted(whole, [("warn", "not counted healthy", 1)])
    # each mark has its own shape in the theme (round, diamond, square, ring, cross, dash)
    css = Path("ui/theme.css").read_text()
    assert re.search(r"\.dots i\.no \{", css) and re.search(r"\.dots i\.none \{", css)
