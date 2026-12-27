"""Dashboard counts and cards read the same Almanac snapshot. No network."""
from copy import deepcopy
from html import unescape
import json
import re
from unittest.mock import Mock

import pandas as pd
import pytest
import time_machine

from almanac import snapshot
from test_dashboard_shell import (celestrak_answers_with_nothing_new, htmls, run,  # noqa: F401 (fixtures)
                                  segmented_controls_rerun)
from test_meo_pages import celestrak_answers_with_two_galileo_satellites, scope  # noqa: F401 (fixture)
from ui import almanac_status, data, dates, meo_overview, shell, system_summary, three_measures


SOURCE = "Broadcast health flag, IGS daily navigation file via BKG"
WHY = "the operator's own broadcast health flag"
SNAPSHOT = {
    "schema": "almanac-snapshot/1", "version": 42, "published_at": "2026-12-17T09:30:00Z",
    "as_of": {"status": "2026-12-17T06:41:20Z", "decider": "2026-12-17T06:42:00Z", "registry": "2026-12-17T09:00:00Z"},
    # E201 deliberately has a different name: the dashboard registry still maps GSAT0201 to its SVN.
    "satellites": [{"svn": "E201", "name": "operator name"}, {"svn": "E204", "name": "GSAT0204"},
                   {"svn": "E205", "name": "GSAT0205"}],
    "decisions": [
        {"entity": "E201", "kind": "operating_status", "value": "not usable",
         "rule": "rule_3_broadcast_health", "why": WHY, "source": SOURCE, "valid_from": "2026-12-16T00:00:00Z"},
        {"entity": "E201", "kind": "lifecycle_phase", "value": "operational"},
        {"entity": "E205", "kind": "operating_status", "value": "in service",
         "rule": "rule_3_broadcast_health", "why": WHY, "source": SOURCE, "valid_from": "2026-12-10T00:00:00Z"},
    ],
}


@pytest.fixture
def reading(monkeypatch):
    result = {"snapshot": deepcopy(SNAPSHOT), "live": True, "error": None, "age_seconds": 1800}
    read = Mock(return_value=result)
    monkeypatch.setattr(snapshot, "read", read)
    with time_machine.travel("2026-12-17T10:00:00Z", tick=False):
        yield result


@pytest.fixture
def galileo():
    rows = [{"name": name, "signal_id": f"E{index:02}", "plane": "A", "plane_agrees": True,
             "u": index * 120, "node_rate": 0, "score": 100, "status": "Healthy",
             "parts": {"plane": 100, "spacing": 100, "inclination": 100, "height": 100, "eccentricity": 100},
             "checks": [("plane", "", "", 0, 100), ("spacing", "", "", 0, 100)]}
            for index, name in enumerate(("GSAT0201", "GSAT0204", "GSAT0205"), 1)]
    return {"rows": rows, "health": pd.DataFrame([{"Satellite": row["name"]} for row in rows])}


def header(measured):
    return three_measures.header(measured, measured["healthy"], measured["total"], "healthy and in step")


def test_decisions_control_health_denominator_and_card_words(reading, galileo):
    measured = system_summary.summary("Galileo", galileo)
    snapshot.read.assert_called_once()
    sats = {sat["name"]: sat for sat in measured["sats"]}

    assert (measured["healthy"], measured["total"], measured["unknown"]) == (1, 3, 1)   # one denominator, no data in it
    assert sats["GSAT0201"]["placed"] and not sats["GSAT0201"]["ok"]
    assert sats["GSAT0201"]["operating_status"] == "not usable"
    assert sats["GSAT0201"]["operating"] == {"value": "not usable", "why": WHY, "source": SOURCE, "notice": None}
    assert sats["GSAT0201"]["lifecycle_phase"] == "operational"
    assert sats["GSAT0204"]["operating_status"] == sats["GSAT0204"]["lifecycle_phase"] == "unknown"
    assert sats["GSAT0204"]["operating"] == {"value": "unknown", "why": None, "source": None, "notice": None}
    assert not sats["GSAT0204"]["ok"]
    assert sats["GSAT0205"]["ok"]   # snapshot identity works without a dashboard registry row
    body = header(measured)
    assert '1 of 3</span>' in body and '· 1 no data · Operating status as of 06:41 UTC' in body
    tiles = meo_overview.tiles(galileo, calm=True, operating=measured["operating"], as_of=measured["almanac_line"])
    card = unescape(tiles["GSAT0201"][0])
    assert "Operating status" in card and "from the operator's own broadcast health flag" in card
    assert "Its operator marks it not usable." in card
    assert "Almanac" not in card


@pytest.mark.parametrize("value", ["testing", "spare", "retired", "unknown"])
def test_in_service_not_usable_and_no_data_enter_the_one_denominator(reading, galileo, value):
    """18 Dec (founder): "3 of 4 · 5 no data" for a constellation of 9 was two denominators; no data is in the total,
    testing, spare and retired stay outside it."""
    reading["snapshot"]["decisions"][0]["value"] = value
    measured = system_summary.summary("Galileo", galileo)
    assert (measured["healthy"], measured["total"]) == (1, 3 if value == "unknown" else 2)
    assert measured["unknown"] == (2 if value == "unknown" else 1)


def test_in_service_still_needs_the_other_checks_to_pass(reading, galileo):
    gap = {"day": "2026-12-17", "satellites": [
        {"satellite": "GSAT0205", "signal_id": "E05", "health": 1}]}
    measured = system_summary.summary("Galileo", galileo, gap)
    assert measured["healthy"] == 0 and measured["total"] == 3
    galileo["rows"][2]["score"] = 30
    assert system_summary.summary("Galileo", galileo)["healthy"] == 0


def test_no_snapshot_is_no_data_for_every_satellite_never_a_pass(reading, galileo):
    reading.update(snapshot=None, live=False, error="not reachable", age_seconds=None)
    measured = system_summary.summary("Galileo", galileo)
    assert (measured["healthy"], measured["total"], measured["unknown"], measured["score"]) == (0, 3, 3, None)
    assert all(sat["operating_status"] == sat["lifecycle_phase"] == "unknown" for sat in measured["sats"])
    assert all(sat["operating"] == {"value": "unknown", "why": None, "source": None, "notice": None}
               for sat in measured["sats"])
    assert "Operating status not read" in header(measured)
    assert "Operating status not read" in system_summary.whole("Galileo", [measured])["almanac_line"]


@pytest.mark.parametrize("live,stamp,words", [
    (True, "2026-12-17T06:41:20Z", "Operating status as of 06:41 UTC"),
    (True, "2026-12-16T06:41:20Z", "Operating status as of 16 Dec 06:41 UTC"),
    (False, "2026-12-16T06:41:20Z", "Operating status not refreshed; as of 16 Dec 06:41 UTC"),
    (False, "2026-12-17T06:41:20Z", "Operating status not refreshed; as of 17 Dec 06:41 UTC"),
    (True, None, "Operating status as of 06:42 UTC"),   # the status engine's time unknown: the decider's
])
def test_age_words_use_the_older_of_status_and_decider_even_for_a_live_old_snapshot(reading, galileo, live, stamp, words):
    reading["live"] = live
    reading["snapshot"]["as_of"]["status"] = stamp
    measured = system_summary.summary("Galileo", galileo)
    assert measured["almanac_line"] == words
    assert f'· {words}</span>' in header(measured)
    whole = system_summary.whole("Galileo", [measured])
    assert whole["almanac_line"] == words
    assert "09:30" not in measured["almanac_line"]   # publication is not the status engine's age


def test_whole_adds_unknowns_and_keeps_age_words(reading, galileo):
    measured = system_summary.summary("Galileo", galileo)
    high, low = ({**measured, "name": name} for name in ("BeiDou-3", "BeiDou-3 MEO"))
    whole = system_summary.whole("BeiDou-3", [high, low])
    assert (whole["healthy"], whole["total"], whole["unknown"]) == (2, 6, 2)
    assert whole["almanac_line"] == "Operating status as of 06:41 UTC"


def test_slot_cards_include_status_for_scored_set_aside_and_settling_satellites(reading, monkeypatch):
    load = data.load

    def with_settling(name, *args, **kwargs):
        result = load(name, *args, **kwargs)
        return {**result, "moving": {"NVS-03": pd.Timestamp("2026-10-01")}} if name == "NavIC" else result

    monkeypatch.setattr(data, "load", with_settling)
    at = run(scope("NavIC"))
    cards = [card for body in htmls(at) for card in body.split('<div class="tile ')[1:]]
    missing = [re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", card)) for card in cards
               if not ("Operating status" in card and "no data" in card)]
    assert cards and not missing, missing
    assert any("IRNSS-1D" in card for card in cards) and any("NVS-03" in card for card in cards)


@pytest.mark.parametrize("live", [True, False])
def test_home_and_overview_show_the_same_counts_and_age(reading, monkeypatch, live):
    reading["live"] = live
    load = data.load
    names = {"GSAT0101": "GSAT0201", "GSAT0102": "GSAT0204"}

    def renamed(name, *args, **kwargs):
        result = load(name, *args, **kwargs)
        if name == "Galileo":
            result = deepcopy(result)
            result["health"]["Satellite"] = result["health"]["Satellite"].replace(names)
            for row in result["rows"]:
                row["name"] = names.get(row["name"], row["name"])
        return result

    monkeypatch.setattr(data, "load", renamed)

    def satellites(at):
        scope("Galileo")(at)
        at.session_state["meo_view"] = "Satellites"

    bodies = htmls(run(satellites))
    assert any('0 of 2</span>' in body and '· 1 no data' in body for body in bodies if 'class="ovh"' in body)
    assert any("not usable" in unescape(body) for body in bodies)
    bodies = htmls(run(scope("Galileo", shell.HOME)))
    card = next(body for body in bodies if body.startswith('<details class="sys ') and 'Galileo</b>' in body)
    assert '0 of 2 healthy and in place' in card and '<i class="none"></i>1 no data' in card   # one count, no data beside its dash
    expected_age = ("Operating status not refreshed; as of 17 Dec 06:41 UTC"
                    if not live else "Operating status as of 17 Dec 06:41 UTC")
    assert dates.html(expected_age) not in card.split("face-head")[1].split("</div>")[0]
    headline = next(body for body in bodies if '<div class="head head-home">' in body and "in service, healthy and in place" in body)
    no_data = sum(int(found[1]) for body in bodies if body.startswith('<details class="sys ')
                  for found in re.finditer(r'<i class="none"></i>(\d+) no data', body))
    # the bar's legend says how many have no data, and the line says the status time once; neither repeats it
    assert f'<b class="num">{no_data}</b> no data' in headline and headline.count(dates.html(expected_age)) == 1
    assert "· no data" not in headline and "home-bar" in headline and "unknown" not in headline


def test_status_words_are_escaped_on_the_card(reading, galileo):
    reading["snapshot"]["decisions"][0]["source"] = "<operator & archive>"
    measured = system_summary.summary("Galileo", galileo)
    card = meo_overview.tiles(galileo, calm=True, operating=measured["operating"],
                              as_of=measured["almanac_line"])["GSAT0201"][0]
    assert "&lt;operator &amp; archive&gt;" in card and "<operator & archive>" not in card


def test_combined_counts_retain_read_failures_beside_other_parts_ages():
    combined = almanac_status.combine([
        {"unknown": 1, "almanac_line": "Operating status as of 06:41 UTC"},
        {"unknown": 2, "almanac_line": "Operating status not read"},
    ])
    assert combined["unknown"] == 3
    assert combined["almanac_line"] == "Operating status as of 06:41 UTC · Operating status not read"



def test_the_age_is_the_older_of_the_status_engine_and_the_decider(reading, galileo):
    """The page shows the decider's output: if it failed after the status engine ran, the status is as old as the
    decisions, not as new as the engine's run."""
    reading["snapshot"]["as_of"].update(status="2026-12-17T06:41:20Z", decider="2026-12-16T06:42:00Z")
    assert system_summary.summary("Galileo", galileo)["almanac_line"] == "Operating status as of 16 Dec 06:42 UTC"


@pytest.mark.parametrize("as_of,words", [(None, "Operating status as of a time not given"),
                                         ({"status": "2026-12-17T06:41:20.123Z", "decider": "2026-12-17T06:42:00Z"},
                                          "Operating status as of 06:42 UTC")])
def test_an_unexpected_as_of_never_breaks_a_page(reading, galileo, as_of, words):
    reading["snapshot"]["as_of"] = as_of
    assert system_summary.summary("Galileo", galileo)["almanac_line"] == words



def test_the_dashboard_reads_through_the_page_reader_that_never_waits(monkeypatch, galileo):
    calls = []
    monkeypatch.setattr(snapshot, "read_for_page", lambda now=None: calls.append(1) or {"snapshot": None, "live": True,
                                                                                     "error": None, "empty": True, "age_seconds": None})
    monkeypatch.setattr(snapshot, "read", lambda *a, **k: pytest.fail("a page called the blocking reader"))
    system_summary.summary("Galileo", galileo)
    assert calls == [1]



def test_before_the_decider_has_ever_written_the_age_is_the_status_engines(reading, galileo):
    reading["snapshot"]["as_of"] = {"status": "2026-12-17T06:41:20Z", "decider": None}
    assert system_summary.summary("Galileo", galileo)["almanac_line"] == "Operating status as of 06:41 UTC"



def test_a_copy_from_disk_not_yet_checked_is_never_called_not_reached(reading, galileo):
    reading.update(live=False, error=snapshot.NOT_READ_YET)
    reading["snapshot"]["as_of"]["status"] = "2026-12-16T06:41:20Z"
    assert system_summary.summary("Galileo", galileo)["almanac_line"] == "Operating status as of 16 Dec 06:41 UTC"


def test_one_status_time_is_said_once_on_home_whether_read_live_or_from_the_cache(monkeypatch):
    snapshot = {"as_of": {"status": "2026-12-17T13:43:41Z", "decider": "2026-12-17T13:43:51Z"}}
    import ui.almanac_status as status
    from datetime import datetime as real, timezone as tz

    class Today(real):
        @classmethod
        def now(cls, tzinfo=None):
            return real(2026, 12, 17, 15, 0, tzinfo=tz.utc)
    monkeypatch.setattr(status, "datetime", Today)
    live = status._age_line({"snapshot": snapshot, "live": True})
    cached = status._age_line({"snapshot": snapshot, "live": False, "error": status.almanac_snapshot.NOT_READ_YET})
    assert live == cached == "Operating status as of 13:43 UTC"
    assert status.combine([{"almanac_line": live}, {"almanac_line": cached}])["almanac_line"] == live


def _old(reading):
    reading["snapshot"]["decisions"].append({"entity": "E205", "kind": "risk", "value": "high", "evidence": json.dumps(
        {"findings": [{"word": "high", "says": "GSAT0205 has used 126% of its design life.", "rule": "S4"}],
         "inputs": {"used_fraction": 1.26, "design_life": {"years": 12}}})})


@pytest.mark.parametrize("share, score", [(1.0, 70.0), (0.0, 100.0)])
def test_the_healthy_count_is_of_what_works_today(reading, galileo, monkeypatch, share, score):
    """The founder, 26 Dec: "It should count only what works today". GSAT0205 works in full and is past its design life:
    what may leave service within 12 months lowers its score, never the count, the step chart or Home's reasons."""
    from ui import nutshell_health, satellite_score
    _old(reading)
    monkeypatch.setattr(satellite_score.stop_chance, "chance", lambda *_: 0.3)   # enough to take it below 80
    monkeypatch.setattr(satellite_score, "published_loss", lambda name: {
        "day": "2026-12-17", "base": 1.0, "by_satellite": {"GSAT0205": share}})
    measured = system_summary.summary("Galileo", galileo)
    sat = {sat["name"]: sat for sat in measured["sats"]}["GSAT0205"]
    assert (measured["healthy"], sat["score"], sat["orbit_score"], sat["ok"]) == (1, score, 100, True)
    chart = nutshell_health.funnel(measured, {"set_aside": {}, "moving": {}})
    assert "<b>GSAT0205</b><br>health 100.0: healthy" in chart and "below 80" not in chart


def test_a_satellite_whose_health_is_low_today_is_named_by_its_health(reading, galileo):
    """Its score is lower still, so the reason gives the number that was judged, on Home and in the step chart alike."""
    from ui import nutshell_health
    from views import home
    for row in galileo["rows"]:
        if row["name"] == "GSAT0205":
            row["score"] = 72.0
    measured = system_summary.summary("Galileo", galileo)
    sat = {sat["name"]: sat for sat in measured["sats"]}["GSAT0205"]
    assert not sat["ok"] and home._reason(sat)[1] == "health under 80"
    assert "<b>GSAT0205</b><br>health 72.0: below 80" in nutshell_health.funnel(measured, {"set_aside": {}, "moving": {}})


def test_the_odd_one_out_is_judged_on_the_orbit_not_on_its_dependability():
    from ui import findings
    sats = [{"name": f"S{i}", "score": 0.0 if i == 0 else 100.0, "orbit_score": 100.0} for i in range(8)]
    assert findings.odd({"name": "Galileo", "sats": sats}) == []


def test_the_plane_strip_marks_each_satellite_as_its_tile(reading, galileo):
    """Filled in the tile's colour, hollow red for silent or not usable, and the key says each mark."""
    from ui import palette
    from ui.figures.plane_strip import plane_strip
    for row in galileo["rows"]:
        row.update(slot=row["signal_id"], slot_at=row["u"])
    scored = system_summary.summary("Galileo", galileo)["readings"]
    assert (scored["GSAT0201"]["score"], scored["GSAT0201"]["status"]) == (0.0, "not usable")
    drift = {"rate": 0.0, "offset": 0.0, "offset_limit": 2, "gap": None, "gap_limit": 2}
    card = unescape(meo_overview._plane_card("A", galileo["rows"], drift, scored))
    assert card.count('class="sbelt-spot"') == 3   # every dot can be hovered
    card = re.sub(r'<span class="tt-v">([^<]*)</span>', r"\1", card)   # its rows, as read
    assert "<b>Status</b> not usable" in card and card.count("<b>Status</b>") == 1 and card.count("<b>Score</b> 0.0") == 1
    sats = [{"name": label, "label": label, "u": u, "slot_at": None, "tone": tone, "filled": filled, "dashed": dashed,
             "status": "", "score": "", "orbit": "", "title": label}
            for label, u, tone, filled, dashed in (("E01", 0, "bad", False, False), ("E02", 90, "idle", False, True),
                                                   ("E03", 180, "warn", True, False))]
    svg = re.search(r"<svg.*</svg>", plane_strip(sats)).group(0)
    assert f'fill="none" stroke="{palette.BAD}" stroke-width="2"><' in svg   # silent or not usable: the red ring
    assert f'stroke="{palette.IDLE}" stroke-width="2" stroke-dasharray' in svg and f'fill="{palette.WARN}"' in svg
    legend = meo_overview._legend()
    assert all(word in legend for word in ("80 or more", "60 to 79", "Under 60", "Silent, or not usable", "No score"))
    e01 = unescape(meo_overview.tiles(galileo, calm=True, scored=scored)["GSAT0201"][0])
    assert '<span class="sat-bezel-score bad">' in e01 and ">0.0<" in e01 and "var(--ok)" not in e01   # no green round it
    assert '>BKG</a>' in e01 and "www.gsc-europa.eu" not in e01   # a broadcast flag's source, not the operator's page
    decision = next(row for row in reading["snapshot"]["decisions"] if row["entity"] == "E201")
    decision.update(source="European GNSS Service Centre", rule="rule_2_operator_status")
    assert system_summary.summary("Galileo", galileo)["readings"]["GSAT0201"]["status_sources"] == [
        ("European GNSS Service Centre", "https://www.gsc-europa.eu/system-service-status/constellation-information")]


def test_a_decision_resting_on_a_nanu_carries_its_notice_to_the_card(reading, galileo):
    from test_ui_surfaces import NANU_EVIDENCE

    reading["snapshot"]["decisions"][0]["evidence"] = NANU_EVIDENCE   # E201's decision, read as GPS's would be
    measured = system_summary.summary("Galileo", galileo)
    assert measured["operating"]["GSAT0201"]["notice"]["number"] == "NANU 2026105"
    assert measured["operating"]["GSAT0205"]["notice"] is None   # the broadcast flag's evidence names no notice
    html = meo_overview.tiles(galileo, calm=True, operating=measured["operating"])["GSAT0201"][0]
    assert 'class="notice-src"' in html and "NANU 2026105" in html


def test_the_decisions_own_notice_comes_before_the_news_engines(reading, galileo):
    """DeepSeek review: the card quotes the notice the decision rests on, not a news-engine copy."""
    from test_ui_surfaces import NANU_EVIDENCE, NOTICE_2026048

    reading["snapshot"]["decisions"][0]["evidence"] = NANU_EVIDENCE
    measured = system_summary.summary("Galileo", galileo)
    html = meo_overview.tiles(galileo, calm=True, operating=measured["operating"],
                              notices={"GSAT0201": NOTICE_2026048, "GSAT0205": NOTICE_2026048})
    assert "NANU 2026105" in html["GSAT0201"][0] and "NAGU 2026048" not in html["GSAT0201"][0]
    assert "NAGU 2026048" in html["GSAT0205"][0]   # no notice behind its decision: the news engine's still shows
