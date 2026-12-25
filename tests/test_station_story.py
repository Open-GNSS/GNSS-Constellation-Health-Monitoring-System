"""The Station-keeping page's own parts (ui/station_story.py): each chapter's finding, the picture of how a manoeuvre is
found, the timeline's key and the pattern table. Pure: no browser, no clock."""
import re
from html import escape
from html.parser import HTMLParser

import pandas as pd

from config.config import DEFAULT_PARAMS
from ui import forecast_explainer
from ui import station_settings as W
from ui import station_story as story
from ui.figures import burns as figures

NOW = pd.Timestamp("2026-11-16")


def _burns(*rows):
    """(satellite, kind, days before NOW) -> the burns table."""
    return pd.DataFrame([{"satellite": s, "kind": k, "window_start": NOW - pd.Timedelta(days=d, hours=10),
                          "window_end": NOW - pd.Timedelta(days=d), "d_sma_km": 2.0, "d_inc_deg": 0.1} for s, k, d in rows],
                        columns=figures.COLUMNS)


BURNS = _burns(*[("A", "east-west", d) for d in (130, 100, 70, 40, 10)], ("A", "north-south", 55), ("B", "east-west", 20))


def _classified(*rows):
    """(satellite, days before NOW, class, counted) -> a classified table as class_counts reads it."""
    return pd.DataFrame([{"satellite": s, "when": NOW - pd.Timedelta(days=d), "burn_class": c, "counted": n}
                         for s, d, c, n in rows])


def _forecast(name, pos, box=0.5, status="ok", confirm=False):
    return {"name": name, "status": status, "pos": pos, "box": box, "confirm": confirm, "off": confirm or abs(pos) > box, "v0": -0.012, "orbit_type": "GEO",
            "edge_days": 30.0, "as_of": NOW, "station": 0.0, "station_lon": 83.0, "slot": 83.0}


def test_a_chapter_opens_with_its_number_its_name_and_the_finding_as_its_heading():
    html = story.chapter(W.HISTORY, "NavIC: 3 manoeuvres <found>", first=True)

    assert '<span class="ch-n">1</span>' in html and "Manoeuvre detection and history" in html
    assert "<h2>NavIC: 3 manoeuvres &lt;found&gt;</h2>" in html and 'class="ch first"' in html
    assert [name for _, name in (W.HISTORY, W.PATTERNS, W.AHEAD)] == [
        "Manoeuvre detection and history", "Manoeuvre patterns and safety limits", "Projections, estimates and analysis"]


def _raised(*rows, parked=NOW - pd.Timedelta(days=21)):
    """(satellite, days before NOW, Δa km) -> the manoeuvres that raised and parked a new satellite."""
    return pd.DataFrame([{"satellite": s, "kind": "east-west", "window_start": NOW - pd.Timedelta(days=d, hours=10),
                          "window_end": NOW - pd.Timedelta(days=d), "d_sma_km": km, "d_inc_deg": 0.0, "parked": parked}
                         for s, d, km in rows])


def test_chapter_ones_findings_take_the_time_range_chosen_and_say_it():
    assert story.found_claim(["NavIC"], BURNS, "1 year") == ("NavIC: 7 manoeuvres found in the last 1 year, "
                                                              "6 east-west and 1 north-south")
    assert story.found_claim(["NavIC", "QZSS"], BURNS.iloc[:0], "90 days") == "NavIC and QZSS: no manoeuvre found in the last 90 days"
    assert story.timeline_claim(BURNS, ["A", "B", "C"], "90 days") == ("A manoeuvred most often: 6 times in the last 90 days; "
                                                                       "no manoeuvre found for C")
    assert story.timeline_claim(BURNS.iloc[1:2], ["A"], "30 days").startswith("A manoeuvred most often: 1 time in the last 30 days")
    assert story.timeline_claim(BURNS.iloc[:0], ["A"], "30 days") == "No manoeuvre found for any satellite shown in the last 30 days"


def test_a_new_satellites_manoeuvres_before_it_parked_are_a_second_figure_and_its_row_says_what_is_true():
    raised = _raised(("C", 32, 12120.0), ("C", 31, 4062.0), ("C", 30, 743.0), ("C", 25, -78.0), ("C", 21, -99.0))

    # the heading: the station-keeping count, then how many more raised and parked the new satellite
    assert story.found_claim(["NavIC"], BURNS, "90 days", raised) == (
        "NavIC: 7 station-keeping manoeuvres found in the last 90 days, 6 east-west and 1 north-south, "
        "and 5 while C was raised and parked")
    assert story.found_claim(["NavIC"], BURNS.iloc[:0], "30 days", raised).startswith("NavIC: no station-keeping manoeuvre found")
    # never "no manoeuvre found" for it: its own line says how many, over which days, and since when it has been parked
    assert "no manoeuvre found" not in story.timeline_claim(BURNS, ["A", "B", "C"], "90 days", raised)
    line = story.raised_lines(raised, BURNS, NOW)
    assert ("<b>C</b> 5 manoeuvres on its way to its slot, 15 to 26 Oct; no station-keeping manoeuvre since it parked on "
            "26 Oct (21 days)") in line
    assert "found" not in line.lower()
    since = story.raised_lines(raised.assign(satellite="B"), BURNS, NOW)        # B has one station-keeping manoeuvre
    assert "1 station-keeping manoeuvre since it parked on 26 Oct (21 days)" in since
    assert "it has not parked yet" in story.raised_lines(raised.assign(parked=pd.NaT), BURNS, NOW)
    assert story.raised_lines(None, BURNS, NOW) == story.raised_lines(raised.iloc[:0], BURNS, NOW) == ""
    # its mark is in the timeline's key only when the timeline draws one
    key = story.timeline_key(raised=True)
    assert "orbit raising or drift to its slot: found, not station-keeping, not scored" in key and 'class="tm comm"' in key
    assert "orbit raising" not in story.timeline_key()


def test_a_new_satellites_interval_says_why_it_is_not_known_yet():
    rows = figures.rhythm(BURNS, ["A", "C"], NOW)
    parked = {"C": NOW - pd.Timedelta(days=21)}
    c = story.patterns(rows, {}, {}, {}, NOW, parked).split('<div class="rh">')[2]

    assert ">too few</span>" in c and "C: east-west interval not known yet" in c
    assert "starts on the day it parked, 26 Oct" in c and "from 25 Nov, 30 days after it parked" in c
    on_way = story.patterns(rows, {}, {}, {}, NOW, {"C": pd.NaT}).split('<div class="rh">')[2]
    assert "it is still on its way to its slot" in on_way and "30 days after it parks" in on_way
    assert "not known yet" not in story.patterns(rows, {}, {}, {}, NOW)        # one that is not new: no such card


def test_the_detection_picture_draws_a_step_in_each_quantity_with_the_threshold_in_use():
    html = story.detection({**DEFAULT_PARAMS, "sma_threshold": 2.5})
    spoken = re.findall(r'alt="([^"]+)"', html)

    assert html.count("<img") == 4 and "<svg" not in html           # two panels, each in the dark and the light palette
    assert any("Semi-major axis" in alt and "a step of 2.5 km or more" in alt and "one east-west manoeuvre" in alt for alt in spoken)
    assert any("Inclination" in alt and "a step of 0.1° or more" in alt and "one north-south manoeuvre" in alt for alt in spoken)
    assert "CelesTrak, Space-Track GP history" in html and "the east-west kind" in html
    medium = story.detection(DEFAULT_PARAMS, W.MEDIUM_WORDS)        # a medium orbit holds no longitude: its own words
    assert "one along-track manoeuvre" in medium and "one out-of-plane manoeuvre" in medium and "the along-track kind" in medium


def test_the_picture_of_how_a_manoeuvre_is_found_is_in_the_pages_help_over_its_rule():

    help_ = forecast_explainer.body(slot=True, thresholds=DEFAULT_PARAMS)
    card = help_.split('<div class="how well">')[1]                 # the first card
    assert "How a manoeuvre is found" in card and card.index('class="dt-row"') < card.index("how-groups")
    assert card.count("<img") == 4 and "|Δa| ≥ 1.5 km" in card
    medium = forecast_explainer.body(slot=False, medium=True, thresholds=DEFAULT_PARAMS, words=W.MEDIUM_WORDS)
    assert "one along-track manoeuvre" in medium
    assert "dt-row" not in forecast_explainer.body()                # no thresholds given: no such card


def test_the_timelines_key_names_every_mark_in_technical_words_and_each_word_opens_what_it_means():
    key = story.timeline_key()

    for words in ("east-west", "north-south", "routine", "relocation or end of life", "correction",
                  "atypical size or direction", "class uncertain", "current cycle, since the last east-west manoeuvre",
                  "longer than its usual interval", "now", "expected manoeuvre", "latest date to manoeuvre"):
        assert f">{words}</span>" in key, words
    assert key.count('class="tt-trigger"') == sum(len(entries) for _, entries in W.KEY)   # every word opens a card
    lower = key.lower()
    assert "not judged" not in lower and "last chance" not in lower and "response" not in re.sub(r"<[^>]*>", "", lower)
    # each word's rule, with every limit, is in the page's help, not in its tooltip
    assert "within 7 days" not in key
    told = forecast_explainer.body()
    # "response to what?": the limits the classifier tests, in the correction's card
    assert "more than ±0.5° (geostationary) or ±5° (inclined) from where it is kept" in told
    assert "3 or more east-west manoeuvres within 7 days" in told and "an opposite east-west manoeuvre within 3 days" in told
    # "expected last chance for what?": the full name and what it is the last day for
    assert "the last day an east-west manoeuvre still keeps the satellite inside its longitude deadband" in told
    assert "the day its drift reaches the deadband edge, less 2 days to plan" in told
    # "if it's not judged why add it?": it is a manoeuvre found; what was missing is said
    assert "fewer than 3 earlier manoeuvres of its own in the record" in told and "It is a manoeuvre found in the records, so it is drawn" in told
    assert "Right of now: expected, east-west" in key


def test_every_terms_tooltip_is_its_name_a_picture_and_two_short_lines_with_its_rule_in_the_help():
    told = forecast_explainer.body()
    for key, (lead, items, note) in W.TERMS.items():
        assert len(items) <= 2 and len(lead) + len(note) + sum(len(a) + len(b) for a, b in items) <= 170, key
        assert key in story.PICTURES, key
    for key, (lead, items, note) in W.RULES.items():      # nothing cut from a tooltip is lost
        for words in (lead, note, *(word for item in items for word in item)):
            assert escape(words) in told, (key, words)


class _Cards(HTMLParser):
    """Every tag found inside a tooltip's card, and how many cards there were."""
    def __init__(self):
        super().__init__()
        self.depth, self.cards, self.inside = 0, 0, set()

    def handle_starttag(self, tag, attrs):
        if self.depth:
            self.inside.add(tag)
            self.depth += tag == "span"
        elif ("class", "tt-card") in attrs:
            self.depth, self.cards = 1, self.cards + 1

    def handle_endtag(self, tag):
        if self.depth and tag == "span":
            self.depth -= 1


def test_every_tooltip_on_the_page_is_spans_only_with_a_bold_lead_and_its_own_id():
    rows = figures.rhythm(BURNS, ["A", "B"], NOW)
    counts = story.class_counts([_classified(("A", 10, "routine east-west", True))], NOW)
    html = story.timeline_key() + story.patterns(rows, {"A": _forecast("A", 0.1)}, counts, {"A": True}, NOW)
    found = _Cards()
    found.feed(html)

    assert found.cards > 20 and found.inside <= {"span", "b", "i", "em", "u", "s", "a"}   # nothing that would end a paragraph
    assert html.count('class="tt-lead"') == found.cards                              # each opens with its bold lead
    ids = re.findall(r'role="tooltip" id="([^"]+)"', html)
    assert len(ids) == len(set(ids))                                                 # each card's id is its own
    assert html.count('class="tt-pic"') >= 6                                         # a small picture where one helps


def test_the_pattern_table_has_a_row_per_satellite_on_one_scale_of_days_with_its_deadband_and_classes():
    rows = figures.rhythm(BURNS, ["A", "B", "C"], NOW)
    counts = story.class_counts([_classified(("A", 10, "routine east-west", True), ("A", 40, "response", True),
                                             ("A", 70, "routine east-west", False), ("A", 400, "response", True),
                                             ("B", 20, "artefact", False))], NOW)
    forecasts = {"A": _forecast("A", 0.12), "B": _forecast("B", -0.7), "C": _forecast("C", 0.0, status="settling")}
    html = story.patterns(rows, forecasts, counts, {"A": False}, NOW)
    a, b, c = html.split('<div class="rh">')[1:]

    assert [name for name in re.findall(r'<div class="rh"><b>([^<]+)</b>', html)] == ["A", "B", "C"]   # the timeline's order
    assert "<span>0</span><span>20 d</span><span>40 d</span>" in html     # one scale for every row: A's 30 d interval fits
    said = re.sub(r"</?span[^>]*>", "", a)                                # the words, as read
    # A: every 30 days, steady; 10 days into this cycle; inside its deadband; 1 of 2 counted routine, 1 class uncertain
    assert ">30 d</span>" in a and ">steady</span>" in a and 'class="cycle"' in a
    assert '<i style="width:25.5%"></i><u style="left:25.5%"></u>' in a   # 10.2 of 40 days, and now at its end
    assert "0.12° east of its slot" in said and "±0.5° (GEO): inside it" in a and ">+0.12°</span>" in a
    # one base across the page (founder, 18 Dec): the classified burns, as the burn card's "61 of 68 classified";
    # A's class uncertain burn is drawn in its bar but left out of the count
    assert "1 of 2 classified" in a and "1 of 3 routine" not in a and "does not pass" in a
    assert a.count('class="lb-seg') == 3                                  # the burn of 400 days ago is outside the year
    # its classes bar: the constellation bar's own parts, each with its count inside (shown when the bar opens), and a
    # card that gives every count its unit and its share: never a bare number
    assert ('<span class="lb-seg routine" style="flex:1"><b class="num">1</b></span><span class="lb-seg response" style="flex:1">'
            '<b class="num">1</b></span><span class="lb-seg open" style="flex:1"><b class="num">1</b></span>') in a
    assert 'aria-label="A: 1 routine, 1 correction, 1 class uncertain"' in a
    assert "A: 3 manoeuvres in the last 365 days" in a
    assert "<b>Correction</b> 1 manoeuvre<" in said and "<b>Class uncertain</b> 1 manoeuvre" in said and "33%" not in a
    assert "Manoeuvre record: does not pass" in a
    # one key for the column, in its head and once over the rows for a narrow screen: only the classes some bar has
    head = html.split('<div class="rh hd">')[1].split('<div class="rh">')[0]
    for part in (head, html.split('<div class="rh-key">')[1].split("</div>")[0]):
        assert [g for g in re.findall(r'class="lb-sw (\w+)"', part)] == ["routine", "response", "open"]
    # B: one east-west burn, so no interval yet; outside its deadband; its record error is not a manoeuvre
    assert ">too few</span>" in b and "outside it" in b and "gg warn out" in b and 'class="lb-seg' not in b
    # C: nothing found, and why its longitude is not read
    assert "its drift is not yet readable" in c and 'class="cycle' not in c
    assert "not judged" not in html


def test_the_chapter_two_findings_count_steady_rhythms_deadbands_and_routine_burns():
    rows = figures.rhythm(BURNS, ["A", "B"], NOW)
    forecasts = [_forecast("A", 0.1), _forecast("B", -0.7), _forecast("C", 0.0, confirm=True), _forecast("D", 0.0, status="stale")]

    # it reads the year the score reads, whatever time range is chosen at the top, and says so once
    assert story.rhythm_claim(["NavIC"], rows, forecasts) == (
        "NavIC, over the last 365 days: 1 of 2 satellites on a steady east-west rhythm, every 30 days; "
        "1 of 2 inside the longitude deadband today")
    assert story.rhythm_claim(["NavIC"], rows[1:], []) == "NavIC, over the last 365 days: no satellite has a steady east-west rhythm"
    counts = {"A": {"routine": 5, "planned": 0, "response": 2, "off": 1, "open": 1}, "B": {"routine": 4, "planned": 0, "response": 0, "off": 0, "open": 0}}
    record = {"routine": 9, "planned": 0, "response": 2, "off": 1, "open": 0, "decided": 12, "irregular": 3}
    # the heading is one fact over one base (founder, 18 Dec): the classified burns, the base of the irregular rate
    assert story.record_claim(record, counts) == "9 of 12 classified manoeuvres in the last 365 days were routine"
    assert story.record_detail(record, counts) == "Irregular manoeuvres: A (3)."
    # 18 Dec live NavIC: no semicolons in the heading; who was irregular and the 18 not classified go on the line below
    live = {"routine": 61, "planned": 0, "response": 7, "off": 0, "open": 18, "decided": 68, "irregular": 7}
    g = {"IRNSS-1G": {"routine": 6, "planned": 0, "response": 7, "off": 0, "open": 3}}
    assert story.record_claim(live, g) == "61 of 68 classified manoeuvres in the last 365 days were routine"
    assert ";" not in story.record_claim(live, g)
    assert story.record_detail(live, g) == "Irregular manoeuvres: IRNSS-1G (7). Not classified: 18 class uncertain."
    # more than three satellites: the ones not named are counted, so the names add up to the irregular count
    four = {f"S{i}": {"routine": 0, "planned": 0, "response": 1, "off": 0, "open": 0} for i in range(1, 5)}
    assert story.record_detail({"routine": 5, "planned": 0, "response": 4, "off": 0, "open": 0, "decided": 9, "irregular": 4},
                               four) == "Irregular manoeuvres: S4 (1), S3 (1), S2 (1) and 1 more."
    assert story.record_claim({"routine": 0, "decided": 0, "irregular": 0}, {}) == W.RECORD_NONE


def test_the_fuel_finding_names_the_satellite_with_the_least_left_and_says_it_is_an_estimate():
    fuel = {"A": {"rate": 3.0, "years": (12.2, 18.7)}, "B": {"rate": 60.0, "years": (0.0, 8.6)}, "C": None, "D": {"rate": 0.0, "years": None}}

    assert story.fuel_claim(fuel) == "B has the least station-keeping propellant left by this estimate: 0 to 9 years"
    assert story.fuel_claim({"A": {"rate": 0.5, "years": (900.0, 1900.0)}}) == (
        "Every satellite with an estimate has more than 30 years of station-keeping propellant left by this estimate")
    assert story.fuel_claim({"C": None}) == W.FUEL_RATE


def test_the_tables_classified_counts_add_up_to_the_burn_cards_base():
    # 18 Dec live NavIC: the burn card said "61 of 68 classified"; the table above it must count the same 68
    from ui import burn_record
    rows = [("A", 5, "routine east-west", True), ("A", 15, "response", True), ("A", 25, "routine east-west", False),
            ("B", 30, "routine north-south", True), ("B", 50, "off pattern", True), ("C", 60, "artefact", False),
            ("C", 90, "relocation", True), ("C", 120, "routine east-west", True)]
    table = _classified(*rows)
    counts = story.class_counts([table], NOW)
    record = burn_record.record_of(table, NOW)
    classified = sum(c["routine"] + c["response"] + c["off"] for c in counts.values())
    assert classified == record["decided"] and sum(c["routine"] for c in counts.values()) == record["routine"]
    # and what the table shows: the "N of M classified" of each satellite's cell add up to the card's own numbers
    shown = [re.search(r"(\d+) of (\d+) classified<", story._classes(name, c, {})) for name, c in counts.items()]
    assert sum(int(m.group(2)) for m in shown if m) == record["decided"]
    assert sum(int(m.group(1)) for m in shown if m) == record["routine"]


def test_the_classes_cell_takes_its_counts_width_with_no_fixed_width():
    # 18 Dec: "12 of 12 classified" ran past the column's edge: the count had a fixed 10.5em column and the table's
    # last column could shrink below its content. The count now takes its own width and the column never goes under it.
    from pathlib import Path
    css = Path("ui/theme.css").read_text()
    cell = re.search(r"\.rh :is\(\.fu-cell\.cl, \.fu-h:last-child\) \{ grid-template-columns: ([^;]+);", css).group(1)
    assert cell.split()[-1] == "auto" and "em" not in cell
    row = re.search(r"^\.rh \{ display: grid; grid-template-columns: ([^;]+);", css, re.M).group(1)
    assert row.rstrip().endswith("minmax(min-content, 1.7fr)")
