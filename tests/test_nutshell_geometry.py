"""Coverage map card: reads the daily file only, colours tiles by PDOP bands, and never computes sky geometry on the page."""
import json
import re
from html import escape, unescape
from pathlib import Path
from datetime import date, datetime, timezone

import pytest

from analysis.dop_calculations import assess_dop_quality
from data import last_good
from ui import nutshell_geometry as ng
from ui import nutshell_settings as ns


@pytest.fixture(autouse=True)
def _pdop_maps(monkeypatch):
    """These tests build PDOP days; the metres tests below switch the measure themselves."""
    monkeypatch.setattr(ns, "GEO_MEASURE", "pdop")


def _utc_today():
    """The card's today: the UTC date (in India the local date runs ahead of it until 05:30)."""
    return datetime.now(timezone.utc).date()


def _alone(pdop_rows, *, best=None, worst=None, best_at=0, worst_at=0, no_fix=0, mean=None):
    nwin = len(pdop_rows[0])
    n = len(pdop_rows)
    if isinstance(no_fix, int):
        no_fix = [no_fix] * n
    return {
        "values": pdop_rows, "per_unit": 100,
        "seen": [[5] * nwin for _ in range(n)],
        "best": [best if best is not None else 1.49 for _ in range(n)],
        "best_at": [best_at for _ in range(n)],
        "worst": [worst if worst is not None else 2.31 for _ in range(n)],
        "worst_at": [worst_at for _ in range(n)],
        "mean": [mean if mean is not None else 1.9 for _ in range(n)],
        "no_fix": list(no_fix),
    }


def _case(alone):
    """A test day (as _alone makes it) in the file's shape: the case the card reads, its seen and its PDOP."""
    return {ns.COVERAGE_CASE: {"seen": alone["seen"], "measures": {"pdop": {k: v for k, v in alone.items() if k != "seen"}}}}


def _doc(day, alone, *, sets=None, regional=False):
    sets = sets or [{"label": "In service: A", "words": "NavIC", "satellites": ["A"], "cases": _case(alone)}]
    return {
        "version": 2,
        "constellation": "NavIC",
        "made": f"{day}T00:41:07Z",
        "day": day,
        "start": f"{day}T00:00:00Z",
        "window_minutes": 15,
        "windows": 96,
        "mask_deg": 5.0,
        "uere_m": 5.0,
        "grid_deg": 5,
        "regional": regional,
        "area": "India and 1,500 km around",
        "elements": {},
        "points": {"lat": [20.0, 35.0], "lon": [80.0, 51.0], "city": [None, "Tehran, Iran"]},
        "sets": sets,
    }


def test_band_colours_match_geometry():
    assert ng.status_tone(1.5) == "ok"
    assert ng.status_tone(3) == "ok"
    assert ng.status_tone(7) == "warn"
    assert ng.status_tone(None) == "bad"
    assert assess_word(1.5) == "excellent"
    assert assess_word(3) == "good"
    assert assess_word(7) == "moderate"


def assess_word(v):
    from analysis.dop_calculations import assess_dop_quality
    return assess_dop_quality("PDOP", v).lower()


def test_encode_and_decode_pdop_and_seen():
    blob = ng.encode_day([150, None, 2540], 100)
    assert blob == "0ffffe"
    assert ng.decode_day(blob) == [1.5, None, 25.4]
    assert ng.decode_day(ng.encode_day([None], 100)) == [None]
    seen = ng.encode_seen([0, 10, 35, 40])
    assert seen == "0azz"  # 10 -> a, 35 and 40 capped to z
    assert ng.decode_seen(seen) == [0, 10, 35, 35]


def test_titles_all_some_and_none():
    today = date(2026, 12, 18)
    points = {"lat": [10.0, 20.0], "lon": [80.0, 90.0], "city": [None, None]}
    alone_ok = {**_alone([[150, 150], [160, 160]], no_fix=0),
                "_start": "2026-12-18T00:00:00Z", "_win": 15, "_windows": 96}
    t = ng.title("NavIC", alone_ok, points, "the area", "2026-12-18", today)
    assert "keeps PDOP between" in t and "today" in t
    alone_some = alone_ok.copy()
    alone_some["no_fix"] = [9, 0]
    t2 = ng.title("NavIC", alone_some, points, "the area", "2026-12-18", today)
    assert "no position over" in t2 and "%" in t2
    alone_none = alone_ok.copy()
    alone_none["best"] = [None, None]
    t3 = ng.title("NavIC", alone_none, points, "the area", "2026-12-18", today)
    assert "no position anywhere" in t3


def test_yesterday_has_no_now(monkeypatch):
    yesterday = (_utc_today() - __import__("datetime").timedelta(days=ns.COVERAGE_OLDEST_DAYS)).isoformat()
    alone = _alone([[150] * 4, [160] * 4])
    doc = _doc(yesterday, alone)
    html = ng.map_html("NavIC", doc, alone, "x", "worst", now_min="")
    assert 'data-now=""' in html
    panel_title, panel = ng._panel("NavIC", doc, doc["sets"][0], _utc_today(), now_min="")
    assert "map has not been worked out yet" in panel


def test_old_and_unreadable_files(monkeypatch):
    alone = _alone([[150] * 2])
    old_day = "2020-01-01"
    doc = _doc(old_day, alone)
    monkeypatch.setattr(ng, "read", lambda f: doc)
    html = ng.card("NavIC", {}, {}, 1)
    assert ns.GEO_NO_MAP_TITLE.format(name="NavIC")[:20] in html
    assert "newest coverage" in html.lower() or "2020" in html
    monkeypatch.setattr(ng, "read", lambda f: None)
    html2 = ng.card("NavIC", {}, {}, 1)
    assert ns.GEO_UNREADABLE in html2


def test_the_card_never_imports_skyfield_or_data_load(monkeypatch):
    def boom(*a, **k):
        raise AssertionError("must not compute on the page")

    monkeypatch.setattr("skyfield.api.load", boom)
    monkeypatch.setattr("ui.data.load", boom)
    alone = _alone([[150, 160], [170, 180]])
    doc = _doc(_utc_today().isoformat(), alone)
    monkeypatch.setattr(ng, "read", lambda f: doc)
    ng.card("NavIC", {}, {}, 1)


def test_file_name_for_beidou():
    assert ng.file_name("BeiDou-3 MEO") == ns.GEO_BEIDOU_NAME
    assert ng.file_name("GPS") == "GPS"


def test_pct_and_short_name():
    assert ng.pct(0.9999) == "99.9%"
    assert ng.short_name("Tokyo, Japan") == "Tokyo"


@pytest.fixture(autouse=True)
def _clear_read_cache():
    last_good.clear()

def _svg_text(html):
    """The drawn svg behind a picture's data-URI images, for checks on what a picture says."""
    import base64
    import re
    return "".join(base64.b64decode(m).decode() for m in re.findall(r'base64,([A-Za-z0-9+/=]+)', html))


def test_tiles_take_geometry_colour_shaded_along_the_pdop():
    from ui import palette
    (c1, o1), (c2, o2) = ng.band_fill(1.1), ng.band_fill(3.6)
    assert c1 == c2 == palette.OK and o1 > o2   # both "ok", yet 1.1 reads deeper than 3.6
    assert ng.band_fill(7)[0] == palette.WARN and ng.band_fill(12)[0] == palette.BAD
    assert ng.band_fill(None) == (palette.BAD, ns.GEO_SHADE["bad"][1])
    assert ng.band_fill(80)[1] == ng.band_fill(ns.GEO_MEASURES["pdop"]["top"])[1] == ns.GEO_SHADE["bad"][1]
    assert all(0 < ng.band_fill(v)[1] <= 1 for v in (0.8, 1, 2, 4.99, 5, 9.99, 10, 19, 25, 100))


def test_each_tile_is_a_sized_span_over_the_picture():
    alone = _alone([[150, 200], [300, 400]], best=1.5, worst=3.0)
    html = ng.map_html("NavIC", _doc("2026-12-18", alone, regional=True), alone, "test", "worst")
    assert "nut-mark" not in html   # not a 0×0 mark: % sizes would resolve to nothing
    spans = [s for s in html.split("<span ")[1:] if s.startswith('class="cov-tile')]   # the tile and the city
    assert len(spans) == 2
    for span in spans:
        assert all(f"{side}:" in span for side in ("left", "top", "width", "height")) and "width:0.000%" not in span


def test_every_city_outside_the_area_is_named_on_the_map():
    alone = _alone([[150], [160], [170]])
    doc = _doc("2026-12-18", alone, regional=True)
    doc["points"] = {"lat": [20.0, 35.0, 24.7], "lon": [80.0, 51.0, 46.7], "city": [None, "Tehran, Iran", "Riyadh, Saudi Arabia"]}
    drawn = _svg_text(ng.map_html("NavIC", doc, alone, "x", "worst"))
    assert ">Tehran<" in drawn and ">Riyadh<" in drawn


def _gaps(drawn):
    """[(stroke width, the lines it draws)] of a picture's gap paths."""
    from ui import palette
    return [(float(w), d.count("M")) for d, w in re.findall(rf'<path d="([^"]*)" fill="none" stroke="{palette.TILE_GAP}" '
                                                          rf'stroke-width="([0-9.]+)"', drawn)]


def test_a_regional_map_draws_the_gap_between_tiles_as_wide_as_along_the_coast():
    alone = _alone([[150], [160]])
    doc = _doc("2026-12-18", alone, regional=True)
    doc["points"] = {"lat": [22.5, 17.5], "lon": [72.5, 72.5], "city": [None, None]}   # both on India's west coast
    html = ng.map_html("NavIC", doc, alone, "x", "worst")
    assert html.count('class="cov-tile"') == 2   # a tile the coast cuts is still one tile to hover and click
    drawn = _svg_text(html)
    assert ng._gap(5, 5.5) == ns.GEO_COAST_GAP   # a regional map's squares: the line as wide as the coast's
    (wide, lines), = _gaps(drawn)   # one path: the line between the tiles meets the coast's cuts in one stroke
    assert wide == ns.GEO_COAST_GAP and lines > 1
    assert f'fill-rule="evenodd" fill-opacity="{ns.GEO_SEA_FADE}"' in drawn
    assert 0 < ns.GEO_SEA_FADE <= 0.2   # more fades a sea tile toward the next step (ui/nutshell_settings.py)


def test_the_world_map_draws_the_gap_between_tiles_and_a_coast_that_never_breaks():
    from ui.figures import coast_tiles
    lats = [lat + 5.0 for lat in range(-90, 90, 10) for _ in range(36)]
    lons = [lon + 5.0 for _ in range(18) for lon in range(-180, 180, 10)]
    alone = _alone([[150]] * len(lats))
    doc = {**_doc("2026-12-18", alone), "grid_deg": 10, "points": {"lat": lats, "lon": lons, "city": [None] * len(lats)}}
    html = ng.map_html("GPS", doc, alone, "x", "worst")
    assert ng._gap(10, ng.WIDTH / 360) == ns.GEO_COAST_GAP   # the founder's pick of 21 Dec: the lines stay
    assert ng._gap(ns.GEO_DRAW_DEG, ng.WIDTH / 360) == 0.31   # a tenth of a 2.5° square: its colour still reads
    land = coast_tiles.coast(-180, 180, -90, 90, ng.WIDTH / 360, 10.0, tuple(zip(lats, lons)))
    assert land["edges"] and land["uncut"]
    # one stroke: the lines between tiles, the cuts and the coast too fine to cut a tile, so the coast never breaks
    assert _gaps(_svg_text(html)) == [(ns.GEO_COAST_GAP, len(land["edges"]) + len(land["cuts"]) + len(land["uncut"]))]


def test_the_headline_number_is_the_worst_pdop_or_the_share_without_a_position():
    today = date(2026, 12, 18)
    points = {"lat": [0.0, 60.0], "lon": [80.0, 90.0], "city": [None, None]}
    alone = {**_alone([[150], [160]]), "best": [1.2, 1.4], "worst": [2.5, 3.6], "best_at": [4, 8], "worst_at": [9, 40],
             "_start": "2026-12-18T00:00:00Z", "_win": 15}
    title, top, tone = ng.headline(alone, points, "the world", "GPS", "2026-12-18", today)
    assert title == "GPS alone keeps PDOP between 1.2 and 3.6 over the world today"
    assert ">3.60<" in top and "60° N, 90° E at 10:00 UTC" in top and tone == "ok"
    assert "best 1.20 · 0° N, 80° E at 01:00 UTC" in top
    gap = {**alone, "worst": [2.5, None], "no_fix": [0, 3]}
    title, top, tone = ng.headline(gap, points, "the world", "GPS", "2026-12-18", today)
    assert ">33%<" in top and tone == "bad"   # cos 60° = 0.5: the tile at 60° counts a third of the weight
    assert title == "GPS alone gives no position over 33% of the world at some moment today"
    _, top, _ = ng.headline(gap, points, "the world", "GPS", "2026-12-17", today)
    assert "on 17 Dec" in top


def test_the_detail_script_runs_in_the_page_it_is_put_in():
    body = ng._COV_SCRIPT.split("script.textContent = `", 1)[1].split("`;", 1)[0]
    assert "page." not in body and "const doc = document" in body   # `page` exists only in the frame that installs it
    assert "pointerleave" not in body   # it does not bubble, so a listener on the document never hears it


def test_strings_from_the_file_are_escaped_in_the_method(monkeypatch):
    alone = _alone([[150, 160], [170, 180]])
    doc = _doc(_utc_today().isoformat(), alone)
    doc["area"] = "<img src=x onerror=alert(1)>"
    monkeypatch.setattr(ng, "read", lambda f: doc)
    html = ng.card("NavIC", {}, {}, 1)
    assert "<img src=x" not in html and "&lt;img src=x" in html


def test_a_file_from_another_year_says_its_year():
    assert ng._day_words("2020-01-01") == "1 Jan 2020"
    assert ng._day_words(datetime.now(timezone.utc).date().isoformat()).count(" ") == 1


def test_the_detail_counts_moments_without_a_position_not_one_stretch():
    assert "no position for" not in ng._COV_SCRIPT and " moments (" in ng._COV_SCRIPT


def test_a_tile_takes_no_focus_so_a_tap_never_scrolls_the_page():
    alone = _alone([[150, 200], [300, 400]])
    html = ng.map_html("NavIC", _doc("2026-12-18", alone, regional=True), alone, "x", "best")
    assert "tabindex" not in html and "focusin" not in ng._COV_SCRIPT


def test_the_card_is_two_maps_on_one_scale_with_no_what_if_buttons(monkeypatch):
    alone = _alone([[150, 200], [300, 400]], best=1.5, worst=3.0)
    doc = {**_doc(_utc_today().isoformat(), alone, regional=True), "windows": 2}
    doc["sets"] = [*doc["sets"], {**doc["sets"][0], "label": "What if B were counted"}]   # an older file's extra set
    monkeypatch.setattr(ng, "read", lambda f: doc)
    html = ng.card("NavIC", {}, {}, 1)
    assert html.count('class="cov-map"') == 2 and html.count("data-p=") == 2   # the day is carried once, on the first map
    assert ">Best PDOP of the day<" in html and ">Worst PDOP of the day<" in html
    assert 'type="radio"' not in html and "What if" not in html
    assert '<div class="cov-detail"' in html and " hidden>" in html   # filled by a click, in the maps' grid cell


def test_the_method_names_the_satellites_counted(monkeypatch):
    alone = _alone([[150, 160], [170, 180]])
    doc = _doc(_utc_today().isoformat(), alone)
    monkeypatch.setattr(ng, "read", lambda f: doc)
    assert "<dt>Counted</dt><dd>In service: A</dd>" in ng.card("NavIC", {}, {}, 1)
    assert f"<dt>Counted</dt><dd>{ns.GEO_NO_DATA}</dd>" in "".join(ng._method_table(None, "NavIC"))


def test_navic_s_card_says_its_two_orbit_and_clock_errors_only_for_a_file_made_with_them(monkeypatch):
    monkeypatch.setattr(ns, "GEO_MEASURE", "metres")
    alone, said = _alone([[150, 160], [170, 180]]), "2 m inside the service area, 5 m outside it"
    doc = {**_doc("2026-12-27", alone, regional=True), "uere": {"sis_source": "published", "sis_area_m": [2.0, 5.0]}}
    doc["points"]["city"][-1] = "Tehran, Iran"
    assert f"(measured, published: {said})" in "".join(ng._method_table(doc, "NavIC"))
    html = ng.map_html("NavIC", doc, alone, "x", "best")
    assert html.count(f'data-near="{ns.GEO_BEYOND.format(errors=said)}"') == 1   # under the city past the edge
    for older in ({"sis_source": "published"}, {"sis_source": "published", "sis_area_m": None}):
        doc["uere"] = older
        assert "(measured, published)" in "".join(ng._method_table(doc, "NavIC"))
        assert "orbit and clock error" not in ng.map_html("NavIC", doc, alone, "x", "best")


def test_the_method_names_the_broadcast_ionosphere_model_of_the_file(monkeypatch):
    monkeypatch.setattr(ns, "GEO_MEASURE", "metres")
    doc = _doc("2026-12-27", _alone([[150, 160], [170, 180]]))
    doc["uere"] = {"iono_words": "Galileo's own NeQuick-G"}
    assert "less the broadcast model (Galileo&#x27;s own NeQuick-G)" in "".join(ng._method_table(doc, "Galileo"))
    doc["uere"] = {}   # a file made before 27 Dec 2026
    assert "less the broadcast model; " in "".join(ng._method_table(doc, "Galileo"))


def test_a_tile_names_its_nearest_named_place():
    assert ng.nearest_place("NavIC", 28.6, 77.2) == "nearest named place: Delhi, 0 km away"
    assert ng.nearest_place("GPS", 0.0, -160.0).startswith("nearest named place: Ka Lae, ")   # a GPS place of interest


def test_a_click_opens_the_tile_s_day_in_the_card_and_hover_only_outlines():
    body = ng._COV_SCRIPT.split("script.textContent = `", 1)[1].split("`;", 1)[0]
    hover = body[body.index('addEventListener("pointerover"'):body.index('addEventListener("pointerout"')]
    assert "outline(" in hover and "open(" not in hover
    click = body[body.index('addEventListener("click"'):]
    assert "open(t, " in click and "shut(" in click and "Escape" in body
    assert "no position: \" + fewest + \" in view, 4 needed" in body or "in view, 4 needed" in body
    assert "wordsOf(map)" in ng._COV_SCRIPT and "cov-detail-float" not in ng._COV_SCRIPT



def test_a_file_without_what_the_card_reads_says_so_rather_than_vanish(monkeypatch):
    for broken in ({}, {"day": _utc_today().isoformat()}, {**_doc(_utc_today().isoformat(), _alone([[150]])), "sets": []}):
        monkeypatch.setattr(ng, "read", lambda f, b=broken: b)
        html = ng.card("NavIC", {}, {}, 1)
        assert ns.GEO_UNREADABLE in html


def test_the_detail_judges_the_band_on_the_stored_value_not_its_print():
    alone = _alone([[499, 500], [300, 300]], best=1.5, worst=4.9962)
    html = ng.map_html("NavIC", _doc("2026-12-18", alone), alone, "x", "best")
    assert 'data-w="4.9962"' in html   # good, as on the Geometry page; "5.00" would be judged moderate
    assert "(+value).toFixed(W.places)" in ng._COV_SCRIPT and "band(W, +value)" in ng._COV_SCRIPT


def test_another_measure_is_a_settings_and_data_change(monkeypatch):
    """Metres stand in for uere-model's position error: the card draws whatever measure settings name, from the case
    the file holds; only that measure's bands are code (here a stand-in for Geometry's metres_status)."""
    alone = {**_alone([[600, 900], [1200, 3000]]), "per_unit": 100, "best": [6.0, 12.0], "worst": [9.0, 30.0]}
    doc = {**_doc(_utc_today().isoformat(), alone), "windows": 2}
    case = doc["sets"][0]["cases"][ns.COVERAGE_CASE]
    case["measures"] = {"metres": case["measures"].pop("pdop")}
    monkeypatch.setattr(ns, "GEO_MEASURES", {**ns.GEO_MEASURES, "metres": {"name": "position error", "unit": " m",
                                                                             "places": 0, "step": 1, "bottom": 1, "top": 150,
                                                                             "chart_floor": 30, "chart_edges": 3}})
    monkeypatch.setattr(ns, "GEO_MEASURE_METHOD", {**ns.GEO_MEASURE_METHOD, "metres": ("Position error{q}.", "pdop")})
    monkeypatch.setattr(ns, "GEO_MEASURE", "metres")
    monkeypatch.setattr(ng, "bands", lambda: [("good", 0, 25, "ok"), ("moderate", 25, 50, "warn"), ("poor", 50, 1e9, "bad")])
    monkeypatch.setattr(ng, "read", lambda f: doc)
    html = ng.card("NavIC", {}, {}, 1)
    assert ">Best position error of the day<" in html and "PDOP of the day" not in html
    assert "NavIC alone keeps position error between 6 m and 9 m" in html   # the second point is a city, not a tile
    assert 'data-p="0609"' in html   # 6 m and 9 m in whole-metre steps
    assert "&quot;unit&quot;: &quot; m&quot;" in html


def test_a_file_without_the_measure_the_maps_show_says_so(monkeypatch):
    doc = _doc(_utc_today().isoformat(), _alone([[150, 160], [170, 180]]))   # PDOP only
    monkeypatch.setattr(ns, "GEO_MEASURES", {**ns.GEO_MEASURES, "metres": {**ns.GEO_MEASURES["pdop"], "name": "position error"}})
    monkeypatch.setattr(ns, "GEO_MEASURE_METHOD", {**ns.GEO_MEASURE_METHOD, "metres": ("Position error{q}.", "pdop")})
    monkeypatch.setattr(ns, "GEO_MEASURE", "metres")
    monkeypatch.setattr(ng, "read", lambda f: doc)
    assert ns.GEO_UNREADABLE in ng.card("NavIC", {}, {}, 1)


def test_the_day_line_packs_halves_as_before():
    assert ng.encode_day([115, 15, 2545], 100) == "0c02fe"   # 1.15 -> 1.2, 0.15 -> 0.2 (round half to even), capped


def test_the_key_marks_every_band_edge_on_its_scale():
    drawn = _svg_text(ng.key_svg())   # each picture comes twice, dark and light
    assert drawn.count("<line") == 2 * 5 and all(f">{v}<" in drawn for v in (1, 2, 5, 10, 20))


def test_a_measure_missing_what_the_card_reads_is_unreadable(monkeypatch):
    doc = _doc(_utc_today().isoformat(), _alone([[150, 160], [170, 180]]))
    del doc["sets"][0]["cases"][ns.COVERAGE_CASE]["measures"]["pdop"]["worst_at"]
    monkeypatch.setattr(ng, "read", lambda f: doc)
    assert ns.GEO_UNREADABLE in ng.card("NavIC", {}, {}, 1)


def test_the_tile_chart_draws_the_geometry_graph_s_edges_from_the_map_s_data(monkeypatch):
    assert ng.chart_edges() == {"floor": 6, "edges": [[2, "excellent", "ok"], [5, "good", "warn"], [10, "moderate", "bad"]]}
    body = ng._COV_SCRIPT.split("script.textContent = `", 1)[1]
    assert "for (const [edge, word, status] of W.chart.edges)" in body and "BANDS[k" not in body
    monkeypatch.setattr(ns, "GEO_MEASURES", {**ns.GEO_MEASURES, "metres": {**ns.GEO_MEASURES["pdop"], "bottom": 1,
                                                                             "chart_floor": 30, "chart_edges": 3}})
    monkeypatch.setattr(ns, "GEO_MEASURE", "metres")
    monkeypatch.setattr(ng, "bands", lambda: [("good", 0, 25, "ok"), ("moderate", 25, 50, "warn"), ("poor", 50, 1e9, "bad")])
    assert ng.chart_edges() == {"floor": 30, "edges": [[25, "", "warn"], [50, "", "bad"]]}   # a step: its number alone


def test_the_method_explains_the_measure_the_maps_show(monkeypatch):
    assert "<b>PDOP</b>" in "".join(ng._method_table(None, "NavIC"))
    monkeypatch.setattr(ns, "GEO_MEASURES", {**ns.GEO_MEASURES, "metres": ns.GEO_MEASURES["pdop"]})
    monkeypatch.setattr(ns, "GEO_MEASURE_METHOD", {**ns.GEO_MEASURE_METHOD, "metres": ("Position error{q}.", "pdop")})
    monkeypatch.setattr(ns, "GEO_MEASURE", "metres")
    method = "".join(ng._method_table(None, "NavIC"))
    assert "Position error" in method and "<b>PDOP</b>" not in method


def test_the_script_escapes_band_words_and_takes_only_known_statuses():
    body = ng._COV_SCRIPT.split("script.textContent = `", 1)[1]
    assert 'esc((word ? word + " below " : "") + edge + W.unit)' in body and "ink(status, \"\")" in body
    assert "num ' + tone(b[2])" in body and "/^#[0-9a-f]{6}$/i.test(s)" in body   # only a colour as a colour


def test_each_tile_carries_its_stored_average_and_a_file_without_it_is_unreadable(monkeypatch):
    alone = _alone([[150, 200], [300, 400]], mean=1.8457)
    html = ng.map_html("NavIC", _doc("2026-12-18", alone), alone, "x", "best")
    assert html.count('data-m="1.8457"') == 2   # as stored, never worked out on the page
    assert "average PDOP 1.85" in html   # the tile's spoken label
    words = html.split('data-words="', 1)[1].split('"', 1)[0]
    assert "Average PDOP of the day" in unescape(words)
    second = ng.map_html("NavIC", _doc("2026-12-18", alone), alone, "x", "worst", carry=False)
    assert "data-m=" not in second
    doc = _doc(_utc_today().isoformat(), _alone([[150, 160], [170, 180]]))
    del doc["sets"][0]["cases"][ns.COVERAGE_CASE]["measures"]["pdop"]["mean"]
    monkeypatch.setattr(ng, "read", lambda f: doc)
    assert ns.GEO_UNREADABLE in ng.card("NavIC", {}, {}, 1)


def test_the_detail_shows_the_average_beside_best_and_worst_and_draws_it_on_the_chart():
    body = ng._COV_SCRIPT.split("script.textContent = `", 1)[1].split("`;", 1)[0]
    opened = body[body.index("function open("):body.index("function shut(")]
    assert opened.index("W.captions.best") < opened.index("mean(W, d.m, over)") < opened.index("W.captions.worst")
    assert "without a position" in opened   # the average counts only moments with one, and says how many had none
    assert "d.m" in body[body.index("function chart("):body.index("function why(")]   # the average's line on the day


def test_hover_floats_best_average_and_worst_without_moving_the_page():
    body = ng._COV_SCRIPT.split("script.textContent = `", 1)[1].split("`;", 1)[0]
    hover = body[body.index('addEventListener("pointerover"'):body.index('addEventListener("pointerout"')]
    assert "float(" in hover and "open(" not in hover
    label = body[body.index("function float("):body.index("function sink(")]
    assert 'row("best", d.b) + row("mean", d.m) + row("worst", d.w)' in label and "no position at " in label
    css = (Path(ng.__file__).parent / "nutshell.css").read_text()
    rule = css[css.index(".cov-hover {"):].split("}", 1)[0]
    assert "position: absolute" in rule and "pointer-events: none" in rule


def test_metres_take_the_shared_step_scale(monkeypatch):
    """Metres are drawn in the steps Geometry's numbers use (gs.METRE_SCALE): one solid colour per step, grey for no
    position, every step a different colour, and the key names every step."""
    from ui import geometry_settings as gs
    monkeypatch.setattr(ns, "GEO_MEASURE", "metres")
    assert [b[3] for b in ng.bands()] == [colour for _, colour in gs.METRE_SCALE]
    assert [b[0] for b in ng.bands()][:2] == ["under 1 m", "1–2 m"] and ng.bands()[-1][0] == "25 m and over"
    assert ng.band_fill(1.5) == (gs.METRE_SCALE[1][1], 1.0) and ng.band_fill(2.0) == (gs.METRE_SCALE[2][1], 1.0)
    assert ng.band_fill(None) == (gs.METRE_NONE, 1.0) and ng.band_css(40.0) == gs.METRE_SCALE[-1][1]
    assert len({colour for _, colour in gs.METRE_SCALE} | {gs.METRE_NONE}) == len(gs.METRE_SCALE) + 1
    import base64
    key = base64.b64decode(re.search(r"base64,([^\"]+)", ng.key_svg()).group(1)).decode()
    assert all(b[0] in unescape(key) for b in ng.bands()) and ns.GEO_KEY_NONE in key


def test_metres_tile_carries_its_pdop_quietly(monkeypatch):
    """Under metres, each tile carries its PDOP of the day from the same file for the hover and the detail."""
    alone = _alone([[150, 160], [None, 170]], no_fix=[0, 1])
    doc = _doc(_utc_today().isoformat(), alone)
    case = doc["sets"][0]["cases"][ns.COVERAGE_CASE]
    case["measures"]["metres"] = {**case["measures"]["pdop"], "best": [3.1, None], "worst": [4.2, None],
                                  "mean": [3.6, None]}
    case["measures"]["pdop"] = {**case["measures"]["pdop"], "worst": [2.31, None]}
    monkeypatch.setattr(ns, "GEO_MEASURE", "metres")
    assert ng.pdop_line(doc, 0) == "PDOP: best 1.49 · average 1.90 · worst 2.31"
    assert ng.pdop_line(doc, 1) == "PDOP: best 1.49 · average 1.90 · worst no position"
    monkeypatch.setattr(ns, "GEO_MEASURE", "pdop")
    assert ng.pdop_line(doc, 0) == ""


def test_the_newest_of_the_three_days_kept_is_read(monkeypatch):
    """Files are named by day (tomorrow's, made at 23:35 UTC, never replaces today's), and coverage-data
    keeps three days."""
    from datetime import timedelta
    today = date(2026, 12, 19)
    asked = []
    store = {"GPS-2026-12-20": "tomorrow", "GPS-2026-12-18": "yesterday"}
    monkeypatch.setattr(ng, "read", lambda f: asked.append(f) or ({"day": store[f]} if f in store else None))
    assert ng.newest("GPS", today) == {"day": "yesterday"}
    assert asked == ["GPS-2026-12-19", "GPS-2026-12-18"]
    store["GPS-2026-12-19"] = "today"
    assert ng.newest("GPS", today) == {"day": "today"}
    assert ng.newest("BeiDou-3 MEO", today + timedelta(days=5)) is None
    store.clear(); store["NavIC-2026-12-17"] = "the day before"
    assert ng.newest("NavIC", today) == {"day": "the day before"}


def _fine_for(doc, alone, step=10.0):
    from ui.coverage_data import drawn_centres
    n = ng._tile_count(doc["points"])
    lats, lons = drawn_centres(doc["points"]["lat"][:n], doc["points"]["lon"][:n], step, ns.GEO_DRAW_DEG)
    return {"draw_deg": ns.GEO_DRAW_DEG, "best": [1.5] * len(lats), "worst": [30.0] * len(lats)}, lats, lons


def test_the_page_script_finds_the_drawn_square_under_the_pointer_in_its_tile():
    """_COV_SCRIPT's smallSquare, run in node: at any point of a tile, the drawn square under it is the one
    coverage_data.drawn_centres puts there, at the date line, the poles and a regional tile too; at the tile's very
    edges it stays inside the tile."""
    import json
    import shutil
    import subprocess
    from ui.coverage_data import drawn_centres
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed")
    script = ng._COV_SCRIPT.split("script.textContent = `", 1)[1]
    function = re.search(r"function smallSquare[\s\S]*?\n  }", script).group(0)
    cases = []
    for lat, lon, step in ((85.0, -175.0, 10), (-85.0, 175.0, 10), (5.0, 5.0, 10), (22.5, 72.5, 5)):
        k = round(step / ns.GEO_DRAW_DEG)
        lats, lons = drawn_centres([lat], [lon], step, ns.GEO_DRAW_DEG)
        for la, lo in zip(lats, lons):   # the pointer at each drawn square's centre and near its corners
            for dx, dy in ((0, 0), (-0.49, -0.49), (0.49, 0.49)):
                x = (lo + dx * ns.GEO_DRAW_DEG - (lon - step / 2)) / step
                y = ((lat + step / 2) - (la + dy * ns.GEO_DRAW_DEG)) / step
                cases.append([lat, lon, k, ns.GEO_DRAW_DEG, x, y, la, lo])
        cases += [[lat, lon, k, ns.GEO_DRAW_DEG, 0, 0, lat + step / 2 - ns.GEO_DRAW_DEG / 2, lon - step / 2 + ns.GEO_DRAW_DEG / 2],
                  [lat, lon, k, ns.GEO_DRAW_DEG, 1, 1, lat - step / 2 + ns.GEO_DRAW_DEG / 2, lon + step / 2 - ns.GEO_DRAW_DEG / 2]]
    run = (function + "; const cases = " + json.dumps(cases) + ";"
           "console.log(JSON.stringify(cases.map(([la, lo, k, d, x, y]) => smallSquare(la, lo, k, d, x, y))));")
    found = json.loads(subprocess.run([node, "-e", run], capture_output=True, text=True, check=True).stdout)
    for (*_, want_lat, want_lon), got in zip(cases, found):
        assert (round(got["lat"], 6), round(got["lon"], 6)) == (round(want_lat, 6), round(want_lon, 6))
        assert -180 < got["lon"] < 180 and -90 < got["lat"] < 90


def test_drawn_finer_a_hover_or_click_on_any_small_square_reads_its_detail_square():
    alone = _alone([[150], [160]], best=1.2, worst=7.5)
    doc = {**_doc("2026-12-18", alone), "grid_deg": 10,
           "points": {"lat": [25.0, -85.0], "lon": [-145.0, 175.0], "city": [None, None]}}
    fine, lats, lons = _fine_for(doc, alone)
    html = ng.map_html("GPS", doc, alone, "x", "worst", fine=fine)
    spans = re.findall(r'<span class="cov-tile" ([^>]*)>', html)
    assert len(spans) == 2   # one tile per detail square: its outline, its numbers, its day
    style = [dict(re.findall(r'(left|top|width|height):([0-9.]+)%', s)) for s in spans]
    assert all("background" not in s for s in spans)   # the picture carries the colours
    k2 = 16
    for f, (la, lo) in enumerate(zip(lats, lons)):   # every small square sits inside its detail square's tile
        x, y = 100 * (lo + 180) / 360, 100 * (90 - la) / 180
        box = {key: float(v) for key, v in style[f // k2].items()}
        assert box["left"] < x < box["left"] + box["width"] and box["top"] < y < box["top"] + box["height"]
    first = unescape(spans[0])
    # the tile carries its detail square's day and centre; the page script names and outlines the drawn square in it
    assert 'data-ll="25,-145"' in first and 'data-w="7.5"' in first and 'data-p="' in first
    assert '<div class="cov-map fine" data-k="4" data-draw="2.5" ' in html and '<span class="cov-sub" hidden></span>' in html
    words = json.loads(unescape(re.search(r'data-words="([^"]+)"', html).group(1)))
    assert words["foot"] == ns.GEO_FINE_FOOT.format(deg="10") == "Figures for the 10° square around it"
    assert "foot" not in json.loads(unescape(re.search(r'data-words="([^"]+)"', ng.map_html("GPS", doc, alone, "x", "worst")).group(1)))
    drawn = _svg_text(html)
    assert "image/png" in drawn and 'image-rendering:pixelated' in drawn


def test_the_card_draws_the_detail_squares_and_says_so_when_the_fine_file_is_missing_or_another_day(monkeypatch):
    alone = _alone([[150], [160]])
    doc = {**_doc("2026-12-18", alone), "grid_deg": 10,
           "points": {"lat": [25.0, -85.0], "lon": [-145.0, 175.0], "city": [None, None]}}
    fine, _, _ = _fine_for(doc, alone)
    stored = {**fine, "day": "2026-12-18", "grid_deg": 10, "measure": ns.GEO_MEASURE, "detail_points": 2}
    monkeypatch.setattr(ng, "read", lambda file: None)
    assert ng.fine_of("GPS", doc) is None
    monkeypatch.setattr(ng, "read", lambda file: {**stored, "day": "2026-12-17"})
    assert ng.fine_of("GPS", doc) is None   # older than the detail file
    monkeypatch.setattr(ng, "read", lambda file: {**stored, "best": stored["best"][:-1]})
    assert ng.fine_of("GPS", doc) is None   # not every square
    monkeypatch.setattr(ng, "read", lambda file: stored)
    assert ng.fine_of("GPS", doc)["worst"] == fine["worst"]
    # NavIC's colours made with one orbit and clock error everywhere never pair with figures made with two, or back
    two = {**doc, "uere": {"sis_area_m": [2.0, 5.0]}}
    assert ng.fine_of("GPS", two) is None
    monkeypatch.setattr(ng, "read", lambda file: {**stored, "sis_area_m": [2.0, 5.0]})
    assert ng.fine_of("GPS", two)["worst"] == fine["worst"] and ng.fine_of("GPS", doc) is None
    # nor Galileo's colours made with GPS's ionosphere model with figures made with its own
    assert ng.fine_of("GPS", {**doc, "uere": {"sis_area_m": [2.0, 5.0], "iono_words": "Galileo's own NeQuick-G"}}) is None
    _, coarse = ng._panel("GPS", doc, doc["sets"][0], date(2026, 12, 18), fine=None)
    assert escape(ns.GEO_DRAWN_COARSE.format(grid="10", draw=f"{ns.GEO_DRAW_DEG:g}")) in coarse
    assert "background:" in coarse and "image/png" not in _svg_text(coarse)
    _, drawn = ng._panel("GPS", doc, doc["sets"][0], date(2026, 12, 18), fine=fine)
    assert "not ready" not in drawn and "image/png" in _svg_text(drawn)


def test_the_card_says_how_often_the_map_is_worked_out():
    jobs = json.loads((Path(__file__).parent.parent / "evidence/schedule.json").read_text(encoding="utf-8"))["jobs"]
    runs = sum(job["workflow"] == "coverage-map.yml" and job["cron"].endswith(" * * *") for job in jobs)
    assert ns.GEO_HOW["Worked out"].startswith({1: "once", 2: "twice"}[runs] + " a day; this file {made} UTC")


def test_the_card_needs_no_assumed_range_error_and_never_says_pdop_times_5_m(monkeypatch):
    # 21 Dec: the metres come from each satellite's own range error (Geometry), never PDOP × an assumed 5 m
    doc = _doc(_utc_today().isoformat(), _alone([[150, 160], [170, 180]]))
    del doc["uere_m"]
    monkeypatch.setattr(ng, "read", lambda f: doc)
    card = ng.card("NavIC", {}, {}, 1)
    assert ns.GEO_UNREADABLE not in card
    for method in (card, "".join(ng._method_table(None, "NavIC"))):
        assert not re.search(r"× \d|(?<![\d.])5 m\b", unescape(method))   # "every 15 min" is fine
    lead, items, note, _, _ = ns.TIPS["pdop"]
    assert not any(word.split()[-1] == "m" for _, word in items) and not re.search(r"× \d", note)


def _page_script():
    return ng._COV_SCRIPT.split("script.textContent = `", 1)[1].split("`;\n  page.head", 1)[0]


def test_the_page_script_holds_no_backtick_that_would_end_it_early():
    assert "`" not in _page_script() and "${" not in _page_script()


def test_the_graph_s_moment_is_the_nearest_of_the_day_s_and_never_outside_it():
    import shutil
    import subprocess
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed")
    function = re.search(r"function momentAt.*\n", _page_script()).group(0)
    asks = [0, 34, 34 + 954 * 62 / 96, 34 + 954 * 62.4 / 96, 988, 1000]   # 34 px left of the day, 12 px right, 96 moments
    run = f"{function} console.log(JSON.stringify({json.dumps(asks)}.map((x) => momentAt(x, 34, 12, 1000, 96))))"
    assert json.loads(subprocess.run([node, "-e", run], capture_output=True, text=True, check=True).stdout) == [0, 0, 62, 62, 95, 95]


def test_each_tile_carries_the_point_its_day_is_worked_out_at_and_the_button_s_words():
    alone = _alone([[150], [160]])
    html = ng.map_html("NavIC", _doc("2026-12-18", alone), alone, "x", "best")
    words = json.loads(unescape(re.search(r'data-words="([^"]+)"', html).group(1)))
    assert 'data-at="20,80"' in html and 'data-at="35,51"' in html   # a tile, and the city outside the area
    assert words["sky"].replace("{time}", "15:15") == "See the sky at 15:15 UTC"


def test_hover_says_the_time_and_only_a_click_brings_the_button():
    body = _page_script()
    moment = body.split("function moment(", 1)[1].split("\n  }\n", 1)[0]
    before, after = moment.split("if (!pin) return;")
    assert '" UTC</b> "' in before and "sky.hidden = false" not in before and "sky.hidden = false" in after
    assert "moment(c, e, false)" in body and "moment(c, e, true)" in body


def test_the_clicked_line_is_solid_in_the_text_colour_and_the_hovered_one_dotted():
    css = (Path(ng.__file__).parent / "nutshell.css").read_text()
    assert re.search(r"\.cov-line \{[^}]*2px dotted var\(--ink\)", css)
    assert re.search(r"\.cov-line\.pin \{ border-left-style: solid; \}", css)   # the accent's solid line is "now"


def test_hovering_elsewhere_moves_only_the_dotted_line_and_leaving_keeps_the_clicked_one():
    body = _page_script()
    assert "for (const l of pin ? [line, pinned] : [line])" in body
    out = body.split('addEventListener("pointerout"', 1)[1].split("addEventListener", 1)[0]
    assert '[".cov-line:not(.pin)", ".cov-at"]' in out and ".cov-sky" not in out


def test_a_click_off_the_graph_clears_both_lines_the_time_and_the_button_and_one_on_it_does_not():
    import shutil
    import subprocess
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed")
    listener = re.search(r'doc\.addEventListener\("pointerup".*?\}, true\);', _page_script(), re.S).group(0)
    run = """let heard; const marks = {".cov-line, .cov-at, .cov-sky": [{hidden: false}, {hidden: false}]};
    const doc = {addEventListener: (_, f) => { heard = f; }, querySelectorAll: (s) => marks[s]};
    """ + listener + """
    const after = (inside) => { heard({target: {closest: (s) => inside && s === ".cov-chart"}});
      return Object.values(marks)[0].map((m) => m.hidden); };
    console.log(JSON.stringify([after(true), after(false)]));"""   # the button is inside the graph, so it keeps its moment
    said = subprocess.run([node, "-e", run], capture_output=True, text=True, check=True).stdout
    assert json.loads(said) == [[False, False], [True, True]]


@pytest.mark.parametrize("answer", [None, {}, {"lat": 91, "lon": 0, "at": "2026-12-26T15:15:00.000Z"},
                                    {"lat": "nan", "lon": 0, "at": "2026-12-26T15:15:00.000Z"}, {"lat": 1, "lon": 2, "at": "soon"},
                                    {"lat": 1, "lon": 2, "at": 5}, {"lat": 1, "lon": 2, "at": "2026-12-20T15:15:00.000Z"}])
def test_a_moment_from_the_browser_is_checked(answer):
    from ui.components import sky_pick
    now = datetime(2026, 12, 26, 8, 0, tzinfo=timezone.utc)
    assert sky_pick.read(answer, now) is None
    good = {"lat": 22.5, "lon": 77.5, "at": "2026-12-26T15:15:00.000Z", "n": 1}
    assert sky_pick.read(good, now) == (22.5, 77.5, datetime(2026, 12, 26, 15, 15, tzinfo=timezone.utc))
