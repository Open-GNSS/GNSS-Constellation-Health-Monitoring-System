"""The burn ledger pictures (ui/burn_ledger.py) and the timeline's marks coloured by what each burn was."""
import re

import pandas as pd

from ui import burn_groups, burn_ledger, burn_record, palette
from ui.figures import burns as figures

NOW = pd.Timestamp("2026-11-16")


def _table():
    def row(satellite, kind, days, burn_class, counted, confidence="high", tests="T1 interval: pass, 30 d; T2 size: pass"):
        end = NOW - pd.Timedelta(days=days)
        return {"satellite": satellite, "kind": kind, "window_start": end - pd.Timedelta(hours=10), "window_end": end,
                "when": end, "d_sma_km": 2.0, "d_inc_deg": 0.0, "burn_class": burn_class, "counted": counted,
                "confidence": confidence, "tests": tests, "note": ""}
    return pd.DataFrame([row("A", "east-west", 100, "routine east-west", True), row("A", "north-south", 80, "routine north-south", True),
                         row("A", "east-west", 60, "response", True, "medium"), row("A", "east-west", 40, "unexplained", False, "low"),
                         row("A", "east-west", 20, "relocation", False)])


def test_the_bar_is_one_100_percent_row_with_counts_and_words_and_nothing_for_no_burns():
    record = burn_record.record_of(_table(), NOW)
    bar = burn_ledger.bar(record)

    assert [int(n) for n in re.findall(r'class="lb-seg [a-z]+" style="flex:(\d+)"', bar)] == [2, 1, 1, 1]   # one share each, in order
    for words in ("routine", "relocation or end of life", "correction", "class uncertain"):
        assert words in bar
    assert "not judged" not in bar and "planned moves" not in bar
    assert "1 of 3 classified manoeuvres irregular" in bar and "too few to rate" in bar   # 3 judged burns: under 8
    assert ('role="img" aria-label="Manoeuvre record, last 365 days: 2 routine, 1 relocation or end of life, 1 correction, '
            '1 class uncertain"') in bar
    # each word of the key opens what it means in a line or two; the limits are in the page's help
    assert "Correction: it was already off before the manoeuvre" in bar and "Class uncertain: found, but counted neither way" in bar
    # no bare number in the key: each count says what it counts; the bar's total is said once, at the key's end, and no
    # share of another base is given
    assert '<b class="num">2</b> manoeuvres' in bar and bar.count('<b class="num">1</b> manoeuvre<') == 3
    assert "5 found in all" in bar and "of 5 found" not in bar and "40%" not in bar
    assert burn_ledger.bar(None) == ""


def test_the_timeline_fills_each_mark_by_what_the_burn_was_and_its_card_says_why():
    table = _table()
    table.loc[2, "note"] = "drift -0.082 degrees/day before the burn"   # what the correction answered
    burns = table[figures.COLUMNS]
    figure = figures.burn_timeline(burns, ["A"], NOW - pd.Timedelta(days=200), NOW, table[figures.KIND_COLUMNS])

    east_west = next(trace for trace in figure.data if trace.name == "East-west")
    assert list(east_west.marker.color) == [palette.OK, palette.BAD, palette.INK, palette.IDLE]   # routine, correction, uncertain, planned
    # shape says it too: filled, crossed, open with a dot (class uncertain), open (planned)
    assert list(east_west.marker.symbol) == ["circle", "circle-x-open", "circle-open-dot", "circle-open"]
    # no legend in the chart: the page draws the key, where it wraps on a phone (ui/station_story.py timeline_key)
    assert figure.layout.showlegend is False and [trace.name for trace in figure.data] == ["East-west", "North-south"]
    correction, uncertain = (east_west.hovertext[i].replace("<br>", " ") for i in (1, 2))
    assert "manoeuvre: correction" in correction and correction.count("color:") == 4 and "Test" not in correction
    assert "drift -0.082° a day before the manoeuvre" in correction          # "response to what?": what it answered
    tested = dict(figures.tests_of(figures.with_classes(burns, table[figures.KIND_COLUMNS]).to_dict("records")[2]))
    assert {"What", "Why", "Sure"} <= set(tested) and "degrees/day" not in tested["Why"]   # the rest, on its row of the list
    assert "class uncertain" in uncertain and "no test decides" in uncertain
    assert "not judged" not in str(figure.to_dict())
    # without the classes the marks are drawn as before: ink, a dot and an open diamond
    plain = figures.burn_timeline(burns, ["A"], NOW - pd.Timedelta(days=200), NOW)
    assert [trace.marker.symbol for trace in plain.data] == ["circle", "diamond-open"]
    assert burn_groups.group_of("artefact", False) == "artefact"


def test_why_says_what_was_missing_for_a_burn_whose_class_is_uncertain():
    early = burn_groups.why("routine east-west", False)          # decided against its peers only: low confidence
    assert "fewer than 3 earlier manoeuvres of its own in the record" in early and "looks like routine east-west" in early
    assert "only the interval" in burn_groups.why("off-cycle timing", False, "only the interval is off")
    assert "too few from other satellites" in burn_groups.why("unexplained", False, "too little history and no peers")
    assert burn_groups.why("response", True, "3 or more burns within 7 days") == "3 or more manoeuvres within 7 days"
    assert "reverses the drift" in burn_groups.why("routine east-west", True)


def test_a_constellation_with_only_neutral_burns_has_nothing_judged_and_is_too_few_to_rate():
    rows = _table()[_table()["burn_class"].isin(["relocation", "unexplained"])]
    record = burn_record.record_of(rows, NOW)

    assert record["decided"] == 0 and record["low"] == 0.0 and record["high"] == 0.0   # no interval, no NaN
    assert burn_record.words(record) == "too few to rate (no judged manoeuvres)"
    assert not burn_record.rated(record)
