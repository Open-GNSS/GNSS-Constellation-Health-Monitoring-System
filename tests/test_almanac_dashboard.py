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
from ui import almanac_risk, almanac_status, data, dates, meo_overview, shell, system_summary, three_measures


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
    assert sats["GSAT0201"]["operating"] == {"value": "not usable", "why": WHY, "source": SOURCE}
    assert sats["GSAT0201"]["lifecycle_phase"] == "operational"
    assert sats["GSAT0204"]["operating_status"] == sats["GSAT0204"]["lifecycle_phase"] == "unknown"
    assert sats["GSAT0204"]["operating"] == {"value": "unknown", "why": None, "source": None}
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


def test_no_snapshot_keeps_existing_counts_and_never_invents_status(reading, galileo):
    reading.update(snapshot=None, live=False, error="not reachable", age_seconds=None)
    measured = system_summary.summary("Galileo", galileo)
    assert (measured["healthy"], measured["total"], measured["unknown"]) == (3, 3, 0)
    assert measured["healthy"] == sum(meo_overview.healthy(row) for row in galileo["rows"])
    assert all(sat["operating_status"] is None and sat["lifecycle_phase"] is None for sat in measured["sats"])
    assert all(sat["operating"] == {"value": None, "why": None, "source": None}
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
    headline = next(body for body in bodies if '<div class="head head-home">' in body and "in service and in place" in body)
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
        {"unknown": 1, "almanac_read": True, "almanac_line": "Operating status as of 06:41 UTC"},
        {"unknown": 2, "almanac_read": False, "almanac_line": "Operating status not read"},
    ])
    assert not combined["almanac_read"] and combined["unknown"] == 3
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


def test_operating_shape_and_header_words_do_not_use_almanac(reading, galileo):
    measured = system_summary.summary("Galileo", galileo)
    assert set(measured["operating"]["GSAT0201"]) == {"value", "why", "source"}
    assert "Almanac" not in measured["almanac_line"]
    assert "Almanac" not in header(measured)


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


def test_healthy_count_follows_the_score_with_its_risk(reading, galileo):
    """A satellite counts healthy by the score its tile shows: GSAT0205 scores 100 on orbit, but High risk folds it to
    70, out of the top band, so the header no longer counts it beside a tile that says 70."""
    assert system_summary.summary("Galileo", galileo)["healthy"] == 1
    reading["snapshot"]["decisions"].append({"entity": "E205", "kind": "risk", "value": "high", "evidence": json.dumps(
        {"findings": [{"word": "high", "says": "GSAT0205 has used 126% of its design life.", "rule": "S2"}]})})
    measured = system_summary.summary("Galileo", galileo)
    assert measured["healthy"] == 0 and not {sat["name"]: sat for sat in measured["sats"]}["GSAT0205"]["ok"]


def test_plane_view_colours_each_satellite_by_its_risk(reading, galileo):
    """19 Dec (founder): the plane view shows each satellite's risk, not only "not usable" text. E01 is not usable
    by its operator, so Out of service even with no risk decision; E03 is Moderate; E02 has no risk: No data."""
    from ui import palette
    from ui.figures.plane_strip import plane_strip
    reading["snapshot"]["decisions"].append({"entity": "E205", "kind": "risk", "value": "moderate", "evidence": json.dumps(
        {"findings": [{"word": "moderate", "says": "GSAT0205 has used 88% of its design life.", "rule": "S2"}]})})
    risks = almanac_risk.satellite_risks("Galileo", reading)
    engine = ("OpenGNSS risk rules v1", "https://almanac.opengnss.org/v1/snapshot/latest")
    assert risks["GSAT0201"][:2] == ("Out of service", "not usable, by its operator")
    assert risks["GSAT0201"][2] == (SOURCE, None)   # a broadcast flag: linked by its own name (BKG), not the operator's page
    assert risks["GSAT0204"] == ("No data", "", engine)
    assert risks["GSAT0205"] == ("Moderate risk", "GSAT0205 has used 88% of its design life.", engine)
    for row in galileo["rows"]:
        row.update(slot=row["signal_id"], slot_at=row["u"])
    drift = {"rate": 0.0, "offset": 0.0, "offset_limit": 2, "gap": None, "gap_limit": 2}
    card = unescape(meo_overview._plane_card("A", galileo["rows"], drift, risks))
    assert card.count('class="sbelt-spot"') == 3   # every dot can be hovered
    assert "Out of service: not usable, by its operator" in card and "Moderate risk: GSAT0205 has used 88%" in card
    sats = [{"name": "n", "label": label, "u": u, "slot_at": None, "state": palette.SLOT_IN, "orbit": "", "title": label,
             "risk": word, "why": ""} for label, u, word in (("E01", 0, "Out of service"), ("E02", 90, "No data"),
                                                              ("E03", 180, "Moderate risk"))]
    svg = re.search(r"<svg.*</svg>", plane_strip(sats)).group(0)
    assert f'fill="none" stroke="{palette.BAD}"' in svg   # out of service: hollow, as on the risk card
    assert f'fill="none" stroke="{palette.IDLE}" stroke-width="2" stroke-dasharray' in svg and f'fill="{palette.WARN}"' in svg
    legend = almanac_risk.legend()
    assert all(word in legend for word in ("Low risk", "Moderate risk", "High risk", "Out of service", "No data"))
    assert almanac_risk.satellite_risks("Galileo", {"snapshot": None}) == {}   # not read: geometry colours, no legend
    # the Satellites view (founder, 19 Dec): the risk is in the score, one number and one colour, no badge beside it
    from ui.overview_settings import RISK_LEGEND, RISK_SCORE_FACTORS
    assert set(RISK_SCORE_FACTORS) == set(RISK_LEGEND)   # every risk word has a factor
    measured = {row["name"]: row["score"] for row in galileo["rows"]}
    tiles = meo_overview.tiles(galileo, calm=True, risks=risks)
    e01, e05 = unescape(tiles["GSAT0201"][0]), unescape(tiles["GSAT0205"][0])
    assert 'class="sat-risk"' not in e01   # no separate badge
    assert '<span class="sat-bezel-score bad">' in e01 and ">0.0<" in e01   # out of service: 0, coloured by the score
    assert "var(--ok)" not in e01   # its check arcs take the score's colour: no green around a 0
    assert "Out of service" in e01 and "not usable, by its operator" in e01 and '>BKG</a>' in e01
    moderate = measured["GSAT0205"] * RISK_SCORE_FACTORS["Moderate risk"]
    assert f">{moderate:.1f}<" in e05 and f"{measured['GSAT0205']:.1f} orbit score × 0.9 for Moderate risk" in e05
    gsc = "European GNSS Service Centre: Galileo constellation status page"   # the operator's own word: its page is linked
    next(row for row in reading["snapshot"]["decisions"] if row["entity"] == "E201")["source"] = gsc
    assert almanac_risk.satellite_risks("Galileo", reading)["GSAT0201"][2] == (
        gsc, "https://www.gsc-europa.eu/system-service-status/constellation-information")
    plain = unescape(meo_overview.tiles(galileo, calm=True)["GSAT0201"][0])   # risk not read: the score as measured
    assert f">{measured['GSAT0201']:.1f}<" in plain and "tt-src" not in plain
