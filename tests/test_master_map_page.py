"""The Master map page around the map: the signal-ID sections under it, the live orbit-feed names, and how fresh each
source is, said in words (in the Library). No network."""
import json
import re

import requests
from datetime import datetime, timezone

from test_dashboard_shell import (celestrak_answers_with_nothing_new, htmls, run,  # noqa: F401 (fixtures)
                                  segmented_controls_rerun)
from evidence.settings import SCHEME_ORBIT_FEED, SCHEME_SIGNAL_ID
from ui import master_map_page as mm
from ui.components.master_map import master_map_html
from ui.pages_data import load_master_map_data, with_live_feed

PAGE = "views/master_map.py"
NOW = datetime(2026, 11, 15, 9, 0, tzinfo=timezone.utc)


def record(svn, constellation="GPS", signal="ok", disagreement="", sighting="", feed=None):
    identifiers = [{"scheme": SCHEME_SIGNAL_ID, "status": signal, "remark": ""}]
    if feed:
        identifiers.append({"scheme": SCHEME_ORBIT_FEED, "status": feed, "remark": "one signal ID out of date"})
    return {"svn": svn, "name": svn, "constellation": constellation, "disagreement": disagreement,
            "sighting": sighting, "signal_id": "G01", "identifiers": identifiers}


def open_page(setup=lambda at: None):
    def go(at):
        at.switch_page(PAGE)   # conftest opens the dashboard on the Overview
        setup(at)
    return run(go)


def test_the_live_feed_names_every_tracked_satellite_and_wins_over_the_weekly_files():
    tables = {"feed_names": {1: "OLD (C01)", 2: "KEPT"}, "feed_checked": {1: "2026-11-08", 2: "2026-11-08"}}
    live = {"rows": {1: [{"OBJECT_NAME": "NEW (C02)"}], 3: [{"OBJECT_NAME": "GPS BIIF-1  (PRN 25)"}]},
            "copy_at": datetime(2026, 11, 15, 7, 48, tzinfo=timezone.utc), "fetched": None}

    merged = with_live_feed(tables, live)

    assert merged["feed_names"] == {1: "NEW (C02)", 2: "KEPT", 3: "GPS BIIF-1  (PRN 25)"}
    assert merged["feed_checked"] == {1: "2026-11-15", 2: "2026-11-08", 3: "2026-11-15"}
    assert with_live_feed(tables, {"rows": {}, "copy_at": None, "fetched": None}) is tables   # none read: files stand


def test_every_source_says_how_fresh_it_is_in_words_and_colour():
    tables = load_master_map_data()
    live = {"rows": {}, "copy_at": datetime(2026, 11, 15, 7, 48, tzinfo=timezone.utc), "fetched": None}

    facts = mm.freshness(tables, live, NOW)

    assert [f["source"] for f in facts] == ["IGS satellite metadata file", "GCAT, J. McDowell's catalogue of space objects",
                                           "CelesTrak's orbit feed", "this dashboard's list of the satellites it follows",
                                           "CelesTrak's GNSS group"]
    assert all(f["when"] and f["how"] and f["status"] in ("ok", "warn", "bad", "idle") for f in facts)
    igs = facts[0]
    assert igs["when"].startswith("newest signal-ID change in it: ") and "Sundays 01:00 UTC, next about 22 Nov" in igs["how"]
    assert facts[2] == {**facts[2], "when": "copy taken 15 Nov 2026 07:48 UTC", "status": "ok"}
    stale = mm.freshness(tables, {**live, "copy_at": datetime(2026, 11, 11, tzinfo=timezone.utc)}, NOW)[2]
    assert stale["status"] == "bad"
    missing = mm.freshness(tables, {"rows": {}, "copy_at": None, "fetched": None}, NOW)[2]
    assert missing["status"] == "warn" and missing["when"].startswith("weekly copy of ") and "only" in missing["how"]


def test_the_map_comes_first_then_a_section_of_reassigned_signal_ids_per_constellation_then_the_help():
    at = open_page()
    text = "\n".join(body for body in htmls(at) if "<style" not in body)
    assert "Every spacecraft under every name" in text
    for gone in ('class="sys mm-sys"', "navigation spacecraft on record", "Where this comes from", "mm-sources", "sx-card",
                 "Signal IDs that changed spacecraft"):
        assert gone not in text   # no rows per constellation; the sources are in the Library; no cards; the old title
    assert "Signal ID reassignments: one PRN or slot number, several spacecraft over time" in text
    labels = [str(box.label).split("**")[1] for box in at.checkbox]
    # a section per constellation (the map's filters show and hide them), closed, then the help
    assert labels[-1] == "Need help reading this page?" and {"GPS", "GLONASS", "BeiDou"} <= set(labels[:-1])
    assert all(not box.value for box in at.checkbox)
    assert "most holders" in "".join(str(box.label) for box in at.checkbox)
    heads = re.findall(r'<h5 class="sx-th">.*?>(GEO|IGSO|QZO|MEO)<', text)
    assert {"GEO", "MEO"} <= set(heads)   # BeiDou's signal IDs split by orbit type
    assert '<details class="sx-item" open>' in text and 'class="sx-open"' in text   # brought forward: first and open


def test_a_design_names_its_orbit_type():
    from ui.signal_id_history import orbit_type
    assert [orbit_type(b) for b in ("BDS-3G", "BDS-3SI-CAST", "BDS-3M-SECM-A", "IRS-1I", "IRS-2G", "QZS-2A", "QZS-3G",
                                     "GPS-IIF", "", None)] == ["GEO", "IGSO", "MEO", "IGSO", "GEO", "QZO", "GEO", "MEO",
                                                               "MEO", "MEO"]


def test_a_card_says_what_was_compared_with_what_and_never_judges_what_no_one_checked():
    from ui.components.master_map import compared
    agree = [{"scheme": "US catalogue number (NORAD)", "value": "1", "remark": "", "status": "ok",
              "sources": [{"source": "IGS satellite metadata file", "status": "ok", "note": ""},
                          {"source": "CelesTrak's orbit feed", "status": "ok", "note": ""}]}]
    differ = [{**agree[0], "sources": [agree[0]["sources"][0], {"source": "GCAT", "status": "warn", "note": "says 2"}]}]
    alone = [{**agree[0], "sources": [agree[0]["sources"][0], {"source": "GCAT", "status": "idle", "note": "x"}]}]

    assert compared(agree) == ["catalogue number (NORAD): IGS satellite metadata file and CelesTrak's orbit feed agree"]
    assert compared(differ) == ["catalogue number (NORAD): IGS satellite metadata file says 1; GCAT says 2"]
    assert compared(alone) == []
    page = master_map_html(load_master_map_data())
    assert "need a look" not in page and "nothing: each of its names comes from one source only" in page


def test_no_source_is_named_vaguely_on_the_page_or_in_the_maps_words():
    """'the catalogue', 'the file', 'our sources' and the like leave a reader asking which one (owner, 15 Nov)."""
    bodies = [body for body in htmls(open_page()) if "<style" not in body]
    tables = load_master_map_data()
    records = [str(record) for record in __import__("ui.components.master_map", fromlist=["x"]).master_map_records(tables)]
    vague = re.compile(r"\b(the catalogue|the file|the registry|the archive|the feed|our sources|sources (dis)?agree)(?![-\w])",
                       re.I)
    for text in [re.sub(r"<[^>]+>", " ", body) for body in bodies] + records + [mm.how()]:
        assert not vague.search(text), vague.search(text).group(0)


def test_the_map_opens_filtered_to_the_chosen_constellation_and_fits_its_frame():
    page = master_map_html(load_master_map_data(), focus="QZSS")
    payload = json.loads(re.search(r'id="map-data">(.*?)</script>', page, re.S).group(1))

    assert payload["focus"] == "QZSS"
    # the canvas's height follows the width within bounds, and the frame then takes its content's height
    assert "function fitFrame" in page and "html, body { margin: 0; }" in page and "height: clamp(" in page


def test_a_plain_wheel_scrolls_the_page_and_never_zooms_the_map():
    """The map sits inside a page: a reader scrolling past it must not zoom it out to a speck (it did, 15 Nov)."""
    page = master_map_html(load_master_map_data())
    wheel = page[page.index('canvas.addEventListener("wheel"'):]
    wheel = wheel[:wheel.index("}, { passive: false });")]

    plain = wheel.index("if (!(e.ctrlKey || e.metaKey))")
    assert plain < wheel.index("preventDefault") and "return;" in wheel[plain:wheel.index("preventDefault")]
    assert 'id="hint"' in page and "scroll to zoom" in page   # and it says how to zoom


def test_a_failed_celestrak_read_is_not_cached_so_the_next_view_tries_again(monkeypatch):
    """A network failure on the first view leaves the feed empty once, never until the app restarts."""
    from data import celestrak
    from ui import pages_data
    pages_data._feed_rows.clear()
    calls = []

    def copy_rows():
        calls.append(1)
        if len(calls) == 1:
            raise requests.ConnectionError("down")
        return [{"NORAD_CAT_ID": 41469, "OBJECT_NAME": "IRNSS-1G"}], [], datetime(2026, 12, 16, tzinfo=timezone.utc)

    monkeypatch.setattr(celestrak, "copy_rows", copy_rows)
    assert pages_data.load_master_map_data()["feed_names"] == {}
    assert pages_data.load_master_map_data()["feed_names"] == {41469: "IRNSS-1G"}
    pages_data._feed_rows.clear()
