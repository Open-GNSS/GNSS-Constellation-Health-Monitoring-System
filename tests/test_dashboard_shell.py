"""The new dashboard (dashboard.py): a top bar and the Overview page, with no side panel.

These drive the real script without a browser, with the clock frozen as tests/test_dashboard_notices.py does.
"""
import json
import re
import shutil
import subprocess
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import pandas as pd
import pytest
import requests
import streamlit as st
import time_machine
from streamlit.testing.v1 import AppTest
from streamlit.testing.v1.element_tree import ButtonGroup

from config.config import NAVIK_SATS
from data import celestrak, spacetrack
from test_celestrak import IRNSS_1B
from test_golden_scores import GOLDEN
from test_meo_data import GSAT0101
from ui import data, time_range
import ui.shell as shell
from ui.shell import age_words, copy_words, failing_words, next_words

ROOT = Path(__file__).resolve().parent.parent
FROZEN = datetime.fromisoformat(GOLDEN["frozen_utc"])


@pytest.fixture(autouse=True)
def segmented_controls_rerun(monkeypatch):
    """AppTest (Streamlit 1.54) reads a segmented control's single value (a string or number) as a list of choices and
    fails on the next run. This reads it as one choice."""
    def indices(self):
        chosen = self.value if isinstance(self.value, list) else [] if self.value is None else [self.value]
        return [self.options.index(self.format_func(v)) for v in chosen]
    monkeypatch.setattr(ButtonGroup, "indices", property(indices))


@pytest.fixture(autouse=True)
def celestrak_answers_with_nothing_new(monkeypatch):
    """No network in tests: the archive job's copy has no rows or copy time unless a test says otherwise."""
    monkeypatch.setattr(celestrak, "state", {"rows": {}, "listed": None, "tried": None, "fetched": None, "ok": True,
                                             "failing_since": None, "copy_at": None})
    monkeypatch.setattr(celestrak, "fetch", lambda norads: ({}, set()))
    monkeypatch.setattr(celestrak, "fetch_copy", lambda norads: ({}, set(), None))
    monkeypatch.setattr(spacetrack, "state", {"rows": {}, "tried": None, "fetched": None,
                                              "refused_until": None, "note": "ok"})
    monkeypatch.setattr(spacetrack, "refresh",
                        lambda norads, now, login: {"rows": {}, "tried": now if login else None, "fetched": None,
                                                    "refused_until": None, "note": "ok" if login else "no login"})


def run(setup=lambda at: None, now=FROZEN):
    """Open the dashboard, let `setup` change the state or widgets, and run it again."""
    with time_machine.travel(now, tick=False):
        at = AppTest.from_file(str(ROOT / "dashboard.py"), default_timeout=600).run()
        setup(at)
        at.run()
    assert not at.exception, [e.value for e in at.exception]
    return at


def htmls(at):
    return [part.proto.body for part in at.get("html")]


def wheel(at, key):
    """What a slot reel picker (ui/components/reel.py) was drawn with, or None when it was not drawn."""
    found = [json.loads(e.proto.json_args) for e in at.get("component_instance") if e.proto.component_name.endswith("reel")]
    return next((args for args in found if args["key"] == f"{key}__wheel"), None)


def tiles(at):
    return [h for body in htmls(at) for h in body.split('<div class="tile ')[1:]]


def healthy_in_slot(constellation):
    """The count the header should show, from the scores recorded from app.py."""
    sats = GOLDEN["satellites"][constellation].values()
    return sum(1 for s in sats if (s.get("Overall Score") or 0) >= 80 and s.get("Lon Deviation Score") == 100)


def test_streamlits_own_menu_and_stop_are_off_on_the_dashboard_alone(monkeypatch):
    seen = []
    monkeypatch.setattr(st, "set_option", lambda *option: seen.append(option))
    run()
    assert ("client.toolbarMode", "minimal") in seen
    assert "toolbarMode" not in (ROOT / ".streamlit" / "config.toml").read_text(encoding="utf-8")   # the console reads it too


def test_runs_with_no_side_panel():
    at = run()

    assert len(at.sidebar) == 0


def test_a_footer_names_the_licences_and_whose_data_it_is():
    footers = [body for body in htmls(run()) if 'class="footer' in body]

    assert len(footers) == 1
    for words in ("Apache-2.0", "CC BY 4.0", "CelesTrak", "Space-Track", "IGS", "GCAT", "CODE", "© EU 2011-2026", "Natural Earth"):
        assert words in footers[0]


def test_navic_is_the_default_and_shows_a_tile_per_satellite_with_its_count():
    at = run()

    assert at.session_state["scope"] == "NavIC"
    assert len(tiles(at)) == 8   # 7 scored, and IRNSS-1D set aside
    assert any(f"{healthy_in_slot('NavIC')} of 8</span>" in body and "healthy and in their slot" in body for body in htmls(at))


def test_every_navic_tile_carries_an_orbit_record_age_tag():
    at = run()

    assert len(tiles(at)) == 8
    for tile in tiles(at):
        assert ("orbit " in tile and "days old" in tile) or "no orbit record" in tile


def test_a_satellite_set_aside_is_a_tile_that_says_so():
    set_aside = [t for t in tiles(run()) if "IRNSS-1D" in t]

    assert len(set_aside) == 1
    assert "set aside" in set_aside[0].lower() and "left its slot" in set_aside[0]


def test_switching_to_qzss_shows_its_five():
    at = run(lambda at: at.session_state.__setitem__("scope", "QZSS"))

    assert len(tiles(at)) == 5
    assert any(f"{healthy_in_slot('QZSS')} of 5</span>" in body for body in htmls(at))


def groups(at):
    return [body.split('class="gt">')[1].split("<")[0] for body in htmls(at) if 'class="gt">' in body]


def table_rows(at):
    """The row names of each table on the page, in order."""
    return [[r.split("</th>")[0] for r in body.split('<th scope="row">')[1:]]
            for body in htmls(at) if '<table class="grid">' in body]


def test_the_overview_groups_satellites_by_orbit_type_each_with_its_table():
    at = run()

    assert groups(at) == ["GEO", "IGSO"]
    tables = table_rows(at)   # the evidence, under the satellites: each orbit type against its limits first
    assert tables[0:2] == [["IRNSS-1C", "IRNSS-1F", "IRNSS-1G", "NVS-01"],
                           ["IRNSS-1B", "IRNSS-1E", "IRNSS-1I"]]   # IRNSS-1D is set aside
    assert any(len(t) == len(NAVIK_SATS) and "IRNSS-1D" in t for t in tables)   # orbit record age: every satellite, set-aside and not yet in the data too
    assert not any("How each satellite was classed" in str(box.label) for box in at.checkbox)   # the tiles say the type
    assert len(tiles(at)) == 8


def test_qzss_has_its_quasi_zenith_satellites_in_their_own_group():
    at = run(lambda at: at.session_state.__setitem__("scope", "QZSS"))

    assert groups(at) == ["GEO", "QZO"]


def test_the_overview_says_the_window_and_the_status_counts():
    bodies = htmls(run())
    body = next(b for b in bodies if 'class="ovh"' in b)

    # the window in a small chip, its dates and the year the scores read in its tooltip
    assert re.search(r"90 d · [\d,]+ records", body) and "90 days" in body and "Scores read" in body
    # no separate bar of satellite scores: the funnel says who is scored, in position and healthy, the tiles each band
    assert 'aria-label="Satellite scores: ' not in "".join(bodies)
    # the funnel, a heat map of satellites, in the health section with the score: each step's count as "x of y"
    assert 'class="sg counted"' in body and "Health ≥ 80, in position" in body
    assert 1 <= len(re.findall(r'<div class="sg-n"><b>\d+</b> of \d+</div>', body)) <= 4   # a step that all pass is not drawn
    # the satellites' tiles come first, the health section after them; the finding is at its foot, not a page heading
    tiles_at = next(i for i, b in enumerate(bodies) if 'class="calm-grid sat-grid"' in b)
    assert tiles_at < bodies.index(body) and "<h2>" not in body
    assert body.index('class="nut-finding"') > body.index('class="sg counted"') > body.index('class="ovh"')


def _compare(picks=None, constellations=None):
    """Turn Compare on with its button, then set the picks and constellation chips (AppTest cannot click pills)."""
    def setup(at):
        at.button(key="compare_toggle").click().run()
        if picks is not None:
            at.session_state["compare_picks"] = picks
        if constellations is not None:
            at.session_state["compare_constellations"] = constellations
        at.session_state["picker_open"] = True
    return setup


def _offered(at):
    return [w.label for w in at.get("button_group") if w.label in ("NavIC", "QZSS", "BeiDou-3")]


def test_compare_is_its_own_button_and_starts_empty_with_one_prompt():
    at = run(_compare())

    assert at.session_state["compare"] is True
    labels = [getattr(w, "label", None) for w in at.get("button_group")]
    assert "Constellations" in labels and "Constellation" not in labels   # the chips now take several
    assert tiles(at) == []
    assert any("Add satellites to compare" in body for body in htmls(at))
    assert _offered(at) == ["NavIC", "QZSS", "BeiDou-3"]                 # none chosen: all offered


def test_the_list_opens_with_add_and_stays_open_while_picking():
    at = run(lambda at: at.button(key="compare_toggle").click())
    assert _offered(at) == []

    at = run(lambda at: (at.button(key="compare_toggle").click().run(), at.button(key="picker_toggle").click()))
    assert _offered(at) == ["NavIC", "QZSS", "BeiDou-3"]


def test_the_picker_offers_only_the_constellations_chosen_and_drops_picks_from_the_others():
    at = run(_compare(picks={"NavIC": ["IRNSS-1B"], "QZSS": ["QZS-3 (Michibiki-3)"]}, constellations=["QZSS"]))

    assert _offered(at) == ["QZSS"]
    assert at.session_state["compare_picks"] == {"QZSS": ["QZS-3 (Michibiki-3)"]}
    assert len(tiles(at)) == 1


def test_compare_two_satellites_from_different_constellations():
    at = run(_compare(picks={"NavIC": ["IRNSS-1B"], "QZSS": ["QZS-3 (Michibiki-3)"]}))

    assert len(tiles(at)) == 2
    matrix = next(body for body in htmls(at) if 'class="matrix"' in body)
    assert matrix.count('class="mrow"') == 5            # the five score parts
    assert matrix.count('class="mc ') == 10             # each for the two satellites


def test_clicking_a_picked_chip_removes_it():
    def setup(at):
        _compare(picks={"NavIC": ["IRNSS-1B", "IRNSS-1C"]})(at)
        at.run()
        at.button(key="drop_IRNSS-1B").click()

    at = run(setup)

    assert at.session_state["compare_picks"] == {"NavIC": ["IRNSS-1C"]}
    assert len(tiles(at)) == 1


def test_a_satellite_set_aside_has_no_scores_in_the_comparison():
    matrix = next(body for body in htmls(run(_compare(picks={"NavIC": ["IRNSS-1B", "IRNSS-1D"]})))
                  if 'class="matrix"' in body)

    assert matrix.count('class="mc idle"') == 5


def test_station_keeping_under_compare_reads_the_same_picks():
    def setup(at):
        _compare(picks={"NavIC": ["IRNSS-1B"], "QZSS": ["QZS-3 (Michibiki-3)"]})(at)
        at.session_state["page"] = "Station-keeping"

    at = run(setup)
    lines = [b for body in htmls(at) for b in body.split('<div class="rh">')[1:]]

    assert len(lines) == 2


def test_the_gear_thresholds_reach_params():
    assert run().session_state["params"] == {}

    at = run(lambda at: at.number_input(key="th_z_threshold_NavIC").set_value(5.0))

    assert at.session_state["params"] == {"z_threshold": 5.0}


def test_the_window_is_kept_for_pages_to_read():
    at = run(lambda at: at.session_state.__setitem__("window_days", 365))

    assert at.session_state["window_days"] == 365
    assert len(tiles(at)) == 8


def test_the_data_chip_turns_warn_then_bad_at_the_orbit_age_limits():
    fresh = " ".join(htmls(run()))
    stale = " ".join(htmls(run(now=FROZEN + timedelta(days=8))))

    assert 'class="chip warn">Orbit data 4<sup>th</sup> Oct, 2 days old' in fresh
    assert 'class="chip bad">Orbit data 4<sup>th</sup> Oct, 10 days old' in stale
    assert "failing" not in fresh


def test_rows_from_celestrak_make_the_chip_say_today_and_its_time(monkeypatch):
    monkeypatch.setattr(celestrak, "fetch_copy",
                        lambda norads: ({39635: celestrak.as_history_row(IRNSS_1B)}, {39635}, FROZEN))
    at = run()
    chips = " ".join(htmls(at))

    assert 'class="chip ok">Orbit data 6<sup>th</sup> Oct 12:00 UTC' in chips   # the frozen clock's time, in UTC without a browser
    assert len(tiles(at)) == 8


def test_the_bar_says_how_long_to_the_next_automatic_refresh():
    chips = " ".join(htmls(run()))

    assert '>Next check in 20 m</span>' in chips   # tried at the frozen 12:00 UTC, a look every 20 minutes


def test_next_words_say_hours_and_minutes_rounded_up():
    assert next_words(1 * 3600 + 41 * 60 + 5) == "Next check in 1 h 42 m"
    assert next_words(7200) == "Next check in 2 h"
    assert next_words(0) == "Next check due now"
    assert next_words(42 * 60) == "Next check in 42 m"
    assert next_words(20) == "Next check in 1 m"
    assert next_words(0) == "Next check due now"


@pytest.fixture
def checked(monkeypatch):
    """The last check for newer orbits was `minutes` ago; what the bar then does: the page reruns, and what it draws."""
    done = SimpleNamespace(reruns=0, drawn=[], waits=[], later=[])   # `later`: what each timer runs

    def rerun():
        done.reruns += 1
        raise StopIteration

    def fragment(func, run_every):
        done.waits.append(run_every)
        return lambda *args: (done.later.append(lambda: func(*args)), func(*args))

    monkeypatch.setattr(shell.st, "rerun", rerun)
    monkeypatch.setattr(shell.st, "fragment", fragment)
    monkeypatch.setattr(shell.st, "html", done.drawn.append)

    def at(minutes):
        tried = datetime.now(timezone.utc) - timedelta(minutes=minutes)
        monkeypatch.setattr(shell.celestrak, "state", {**shell.celestrak.state, "tried": tried, "ok": True})
        return tried

    done.at = at
    return done


def test_an_open_page_asks_every_few_minutes_and_once_right_after_the_next_check_is_due(checked):
    checked.at(minutes=5)   # a check every 20 minutes
    shell._clock()
    assert checked.reruns == 0 and "Next check in 15 m</span>" in checked.drawn[0]
    left = float(re.search(r'data-left="([0-9.]+)"', checked.drawn[0])[1])
    assert left == pytest.approx(900, abs=5)
    check, newer = checked.waits
    # 15 minutes in three parts, the third just after the check is due: a request lost while a laptop slept is made again
    assert left + 1 <= 3 * check <= left + 1 + shell.CHECK_SPREAD_SECONDS <= newer <= left + 1 + shell.NEWER_SPREAD_SECONDS


def test_the_wait_is_corrected_when_another_visitor_refreshes_before_the_check_is_due(checked):
    checked.at(minutes=10)
    shell._clock()
    checked.at(minutes=0)   # another visitor pressed Refresh
    checked.later[0]()
    assert checked.waits[0] < 310 and checked.reruns == 0 and "Next check in 20 m</span>" in checked.drawn[1]


def test_the_page_reruns_by_itself_when_the_check_is_due(checked):
    checked.at(minutes=5)
    shell._clock()
    checked.at(minutes=20)
    with pytest.raises(StopIteration):
        checked.later[0]()
    assert checked.reruns == 1 and len(checked.drawn) == 1


def test_a_page_whose_check_another_visitor_s_page_made_shows_the_new_wait_and_reruns_a_little_later(checked):
    checked.at(minutes=5)
    shell._clock()
    checked.at(minutes=0)   # made by another page a moment ago
    checked.later[0]()      # all open pages come here together: none of them draws its whole page now
    assert checked.reruns == 0 and "Next check in 20 m</span>" in checked.drawn[1]
    with pytest.raises(StopIteration):
        checked.later[1]()  # each at its own moment
    assert checked.reruns == 1


def test_no_wait_is_shown_before_the_first_check(checked, monkeypatch):
    monkeypatch.setattr(shell.celestrak, "state", {**shell.celestrak.state, "tried": None})
    shell._clock()
    assert checked.reruns == 0 and checked.drawn == ['<span class="next"></span>']


@pytest.mark.skipif(shutil.which("node") is None, reason="needs node to run the page's script")
def test_the_browser_counts_down_in_the_same_words_as_the_page():
    from ui.components.clock import clock_html
    words = re.search(r"function nextWords.*?\n}\n", clock_html(), re.S)[0]
    seconds = [-5, 0, 0.5, 1, 20, 59.9, 59, 60, 61, 1200, 3540, 3541, 3600, 3601, 6065, 7200]
    said = subprocess.run(["node", "-e", f"{words} console.log(JSON.stringify({seconds}.map(nextWords)))"],
                          capture_output=True, text=True, check=True).stdout
    assert json.loads(said) == [next_words(s) for s in seconds]


def test_the_clock_starts_at_utc_and_a_double_click_or_key_switches_to_local_12_hour_time():
    from ui.components.clock import clock_html
    page = clock_html()
    assert "__" not in page and "innerHTML" not in page
    assert '" UTC"' in page and "hour12: true" in page                     # UTC, or local in 12-hour form
    assert '"dblclick"' in page and 'ev.key === "Enter"' in page             # a double-click, or a key for keyboards


def test_the_range_presets_and_custom_dates_are_bounded_by_the_records_held():
    today = date(2026, 10, 20)

    assert time_range.held_days(date(2025, 10, 4), today) == 381 and time_range.held_days(None, today) == 0
    assert all(time_range.too_long(days, 381, ["NavIC"]) is None for days in time_range.PRESETS)
    assert time_range.too_long(90, 28, ["GPS"]) == "Only 28 days of orbit records are held for GPS."
    assert time_range.too_long(30, 0, ["GPS", "Galileo"]) == "No orbit records are yet held for GPS, Galileo."
    assert time_range.from_bounds(date(2025, 10, 4), today) == (date(2025, 10, 4), date(2026, 10, 6))   # 14 days at least
    assert time_range.from_bounds(date(2026, 10, 10), today) is None    # under 14 days held: no custom range
    assert time_range.from_bounds(None, today) is None
    assert time_range.words(182) == "6 months" and time_range.words(47) == "47 days"


def test_the_range_offers_every_preset_for_navics_year_and_a_custom_start_inside_it():
    at = run(_on("Station-keeping"))

    assert wheel(at, "window_shown")["labels"] == ["30 days", "90 days", "6 months", "1 year"]
    assert not any(wheel(at, "window_shown")["disabled"]) and wheel(at, "window_shown")["index"] == 1   # 90 days
    start = at.date_input(key="_window_from")
    assert (start.min, start.max) == (date(2025, 10, 4), date(2026, 9, 22))   # oldest record held; 14 days before today
    assert start.value == date(2026, 7, 8)                                     # the 90 days chosen


def test_a_constellation_with_no_records_held_offers_no_preset_and_says_why():
    at = run(lambda at: (at.session_state.__setitem__("scope", "GPS"), _on("Station-keeping")(at)))

    assert wheel(at, "window_shown") is None
    assert not at.get("date_input")
    assert any("No orbit records are held yet." in body for body in htmls(at))


def test_a_custom_start_sets_the_range_to_now_on_every_page_that_offers_one():
    def pick(at):
        at.switch_page("views/station_keeping.py").run()
        at.date_input(key="_window_from").set_value(date(2026, 8, 20))

    at = run(pick)
    assert at.session_state["window_days"] == at.session_state["window_shown"] == 47
    for page, days in (("overview", time_range.DEFAULT_DAYS), ("geometry", 47)):   # Overview offers no range: the default one
        with time_machine.travel(FROZEN, tick=False):   # the same frozen now as run(): the range ends at now
            at.switch_page(f"views/{page}.py").run()
        assert not at.exception and at.session_state["window_shown"] == days
        assert at.session_state["window_days"] == 47   # the reader's own range is kept


def test_a_preset_picked_on_the_wheel_sets_the_range():
    # as the wheel's pick does (tests/test_reel.py)
    at = run(lambda at: (at.session_state.__setitem__("window_days", 182), _on("Station-keeping")(at)))

    assert wheel(at, "window_shown")["index"] == 2
    assert any("6 months" in body for body in htmls(at))


def test_the_constellations_are_set_apart_from_the_pages_across_all_of_them_by_one_word():
    labels = [body for body in htmls(run()) if 'class="nav-label"' in body]

    assert len(labels) == 1 and ">Constellations<" in labels[0]


def test_a_failed_copy_read_keeps_the_archive_and_says_so(monkeypatch):
    def down(norads):
        raise requests.ConnectionError("no route")
    monkeypatch.setattr(celestrak, "fetch_copy", down)
    at = run(lambda at: at.button(key="refresh_button").click())
    chips = " ".join(htmls(at))

    assert 'class="chip warn">Orbit data 4<sup>th</sup> Oct, 2 days old' in chips
    assert 'class="chip warn">Orbit fetch failing since 12:00 UTC' in chips   # the frozen clock's time, in UTC
    assert len(tiles(at)) == 8


def test_while_the_archive_jobs_copy_stands_in_the_chip_says_so_not_failing(monkeypatch):
    monkeypatch.setattr(celestrak, "fetch_copy", lambda norads: ({}, set(), FROZEN - timedelta(hours=1)))
    chips = " ".join(htmls(run(lambda at: at.button(key="refresh_button").click())))

    assert '<b>Source</b> <span class="tt-v">Orbits from ' in chips   # in the data chip's tip, so the bar keeps one chip
    assert "CelesTrak failing" not in chips
    assert 'class="chip ok">Orbit data 6<sup>th</sup> Oct 11:00 UTC' in chips   # the copy's own age, not the orbit history's


def test_the_copy_chip_says_which_copy_and_when_the_next_orbital_run_is_due(monkeypatch):
    monkeypatch.setattr(celestrak, "fetch_copy", lambda norads: ({}, set(), FROZEN - timedelta(hours=1)))
    chips = " ".join(htmls(run(lambda at: at.button(key="refresh_button").click())))

    assert '<b>Source</b> <span class="tt-v">Orbits from ' in chips and ", newest copy from 11:00 UTC · next fetch about 12:15 UTC" in chips   # the chip's tip


def test_when_the_copy_read_fails_the_chip_says_the_archive_copy_is_failing(monkeypatch):
    celestrak.state.update(tried=FROZEN, ok=False, failing_since=FROZEN, fetched=FROZEN - timedelta(hours=1))
    chips = " ".join(htmls(run()))

    assert 'class="chip warn">Orbit fetch failing since 12:00 UTC' in chips
    assert "<b>Source</b>" not in chips and "CelesTrak failing" not in chips


def test_a_state_saved_by_the_old_code_with_a_copy_in_use_is_not_shown_as_failing(monkeypatch):
    celestrak.state.update(tried=FROZEN, ok=False, failing_since=FROZEN - timedelta(hours=5),
                           copy_at=FROZEN - timedelta(hours=1), fetched=FROZEN - timedelta(hours=1))
    chips = " ".join(htmls(run()))

    assert '<b>Source</b> <span class="tt-v">Orbits from ' in chips
    assert "failing since" not in chips


def test_a_failing_copy_read_since_yesterday_says_since_when(monkeypatch):
    def down(norads):
        raise requests.HTTPError(403)
    monkeypatch.setattr(celestrak, "fetch_copy", down)
    celestrak.state.update(tried=FROZEN, ok=False, failing_since=FROZEN)
    chips = " ".join(htmls(run(now=FROZEN + timedelta(days=1))))   # due again: tried, and refused again

    assert 'class="chip warn">Orbit fetch failing since 6<sup>th</sup> Oct 12:00 UTC' in chips
    assert 'class="chip bad">Orbit data 4<sup>th</sup> Oct, 3 days old' in chips   # the saved copies stay in use


def test_age_words():
    taken = "2026-10-04T04:19:57.724789+00:00"
    now = datetime.fromisoformat("2026-10-14T10:00:00+00:00")

    assert age_words(taken, now) == ("Orbit data 4 Oct, 10 days old", "bad")
    assert age_words(taken, now.replace(day=11)) == ("Orbit data 4 Oct, 7 days old", "bad")
    assert age_words(taken, now.replace(day=5)) == ("Orbit data 4 Oct, 1 day old", "ok")
    assert age_words(taken, now.replace(day=4)) == ("Orbit data 4 Oct 04:19 UTC", "ok")
    assert age_words("Unknown", now)[1] == "idle"
    # 24 Dec: data under an hour old read "1 day old" just after midnight; the age is the time passed
    assert age_words("2026-12-23T23:28:00+00:00", datetime.fromisoformat("2026-12-24T00:12:00+00:00")) == (
        "Orbit data 23 Dec 23:28 UTC", "ok")
    # 18 Dec: "Orbit data 18 Dec 07:45" sat beside a "05:26 UTC" clock with no zone of its own; each time says its zone
    from zoneinfo import ZoneInfo
    assert age_words("2026-12-18T02:15:00+00:00", datetime.fromisoformat("2026-12-18T05:26:00+00:00"),
                     ZoneInfo("Asia/Kolkata")) == ("Orbit data 18 Dec 07:45 IST", "ok")


def test_failing_words():
    now = datetime.fromisoformat("2026-10-19T10:00:00+00:00")

    assert failing_words(now.replace(hour=8, minute=2), now) == "CelesTrak failing since 08:02 UTC"
    assert failing_words(now.replace(day=18, hour=23), now) == "CelesTrak failing since 18 Oct 23:00 UTC"
    assert failing_words(now.replace(hour=8, minute=2), now, what="Orbit fetch") == "Orbit fetch failing since 08:02 UTC"


def test_copy_words_say_the_copy_time_and_the_next_orbital_run():
    now = FROZEN.replace(hour=9, minute=0)

    assert copy_words(now.replace(hour=5, minute=6), now) == \
        "Orbits from CelesTrak, newest copy from 05:06 UTC · next fetch about 10:15 UTC"
    assert copy_words(now.replace(hour=5, minute=6), FROZEN.replace(hour=21, minute=0)) == \
        "Orbits from CelesTrak, newest copy from 05:06 UTC · next fetch about 22:15 UTC"


def test_copy_words_leaves_out_the_next_time_without_a_readable_schedule(monkeypatch, tmp_path):
    monkeypatch.setattr(shell.jobs, "schedules", lambda workflow: {})

    assert copy_words(FROZEN - timedelta(hours=1), FROZEN) == "Orbits from CelesTrak, newest copy from 11:00 UTC"


def _on(page):
    return lambda at: at.session_state.__setitem__("page", page)


def test_station_keeping_shows_a_rhythm_line_per_satellite_and_the_timeline():
    at = run(_on("Station-keeping"))
    lines = [b for body in htmls(at) for b in body.split('<div class="rh">')[1:]]

    assert len(lines) == 8
    assert len(at.get("plotly_chart")) == 1
    counts = table_rows(at)[0]
    assert len(counts) == 8 and "IRNSS-1D" in counts   # burns in the window, the set-aside one included


def test_station_keeping_reads_as_three_chapters_each_opening_with_a_finding_from_the_data():
    at = run(_on("Station-keeping"))
    bodies = htmls(at)
    chapters = [body for body in bodies if '<span class="ch-n">' in body]
    page = " ".join(body for body in bodies if "<style" not in body)

    assert [body.split('class="ch-name">')[1].split("<")[0] for body in chapters] == [
        "Manoeuvre detection and history", "Manoeuvre patterns and safety limits", "Projections, estimates and analysis"]
    findings = [body.split("<h2>")[1].split("</h2>")[0] for body in chapters]
    assert re.fullmatch(r"NavIC: \d+ manoeuvres found in the last 90 days, \d+ east-west and \d+ north-south", findings[0])
    assert findings[1].startswith("NavIC, over the last 365 days: ") and "east-west rhythm" in findings[1]
    assert findings[2] and "last chance" not in findings[2].lower()
    # in order down the page: the timeline's key (chapter 1 opens straight on the timeline), each satellite's pattern,
    # the burn record, the look ahead, the Δv table; how a manoeuvre is found is in the help at the foot
    marks = ['class="tk"', 'class="rhythm"', 'class="lb"', 'class="ol"', 'class="fu"', 'class="dt-row"']
    places = [page.index(mark) for mark in marks if mark in page]
    assert places == sorted(places) and len(places) >= 4 and 'class="dt-row"' in page
    help_ = next(body for body in bodies if "How a manoeuvre is found" in body)
    assert 'class="dt-row"' in help_ and "how-p" in help_
    assert "One row per satellite" not in page and "Every orbit record held is drawn" not in page   # the two lines he cut
    spec = json.loads(at.get("plotly_chart")[0].proto.spec)["layout"]
    assert pd.Timestamp(spec["xaxis"]["range"][0]) == pd.Timestamp(FROZEN.date()) - pd.Timedelta(days=90)   # the range chosen
    lines = [s for s in spec["shapes"] if s.get("xref") == "paper"]
    assert len(lines) == 8 and {(s["x0"], s["x1"], s["line"]["width"]) for s in lines} == {(0, 1, 1)}   # a full line per satellite
    assert "since last<br>east-west" in [a["text"] for a in spec["annotations"]]
    # the words the owner asked not to see again, and the help's three methods
    lower = re.sub(r'(class|id|aria-describedby|data-l|href)="[^"]*"', "", page.lower())
    assert "not judged" not in lower and "last chance" not in lower and "response" not in lower
    assert any("How a manoeuvre is found" in body and "how-p" in body for body in bodies)
    assert not any("Pick satellites" in body for body in bodies)


def test_the_time_range_chosen_at_the_top_governs_all_of_chapter_one_and_chapter_two_keeps_the_year():
    at = run(lambda at: (_on("Station-keeping")(at), at.session_state.__setitem__("window_days", 30)))
    bodies = htmls(at)
    findings = [body.split("<h2>")[1].split("</h2>")[0] for body in bodies if '<span class="ch-n">' in body]
    spec = json.loads(at.get("plotly_chart")[0].proto.spec)

    assert "found in the last 30 days" in findings[0] and findings[1].startswith("NavIC, over the last 365 days: ")
    start = pd.Timestamp(FROZEN.date()) - pd.Timedelta(days=30)
    assert pd.Timestamp(spec["layout"]["xaxis"]["range"][0]) == start
    drawn = [pd.Timestamp(x) for trace in spec["data"] if trace["name"] in ("East-west", "North-south") for x in trace["x"]]
    assert drawn and min(drawn) >= start                                            # nothing is drawn before the range
    assert int(findings[0].split(": ")[1].split(" ")[0]) == len(drawn)             # the heading counts what the timeline draws
    assert any("in the last 30 days" in body and 'class="ch-claim"' in body for body in bodies)
    quiet = [a["text"] for a in spec["layout"]["annotations"] if a.get("name") == "no burn"]
    assert quiet and all(re.fullmatch(r"no manoeuvre found in the last \d+ days", text) for text in quiet)
    assert any("Every station-keeping manoeuvre found in the last 30 days" in str(e.label).replace("\\", "") for e in at.checkbox)


def test_a_new_satellites_manoeuvres_before_it_parked_are_drawn_and_it_never_says_no_manoeuvre_found(monkeypatch):
    from ui import data

    load, parked = data.load, pd.Timestamp(FROZEN.date()) - pd.Timedelta(days=21)

    def with_a_new_satellite(name, *args, **kwargs):
        """The same result with IRNSS-1D (no station-keeping manoeuvre found) raised and parked three weeks ago."""
        result = load(name, *args, **kwargs)
        rows = [{"satellite": "IRNSS-1D", "kind": "east-west", "window_start": parked - pd.Timedelta(days=d, hours=6),
                 "window_end": parked - pd.Timedelta(days=d), "d_sma_km": km, "d_inc_deg": 0.0, "parked": parked}
                for d, km in ((11, 12120.0), (10, 4062.0), (9, 743.0), (4, -78.0), (0, -99.0))]
        return {**result, "commissioning_burns": pd.DataFrame(rows)}

    monkeypatch.setattr(data, "load", with_a_new_satellite)
    at = run(_on("Station-keeping"))
    bodies = htmls(at)
    page = " ".join(body for body in bodies if "<style" not in body)
    spec = json.loads(at.get("plotly_chart")[0].proto.spec)

    new = next(trace for trace in spec["data"] if trace["name"] == "orbit raising or drift to its slot")
    assert len(new["x"]) == 5 and new["marker"]["symbol"] == "triangle-up-open"
    row = spec["layout"]["yaxis"]["tickvals"][spec["layout"]["yaxis"]["ticktext"].index("IRNSS-1D")]
    assert set(new["y"]) == {row}
    assert "found, not station-keeping, not scored" in new["hovertext"][0].replace("<br>", " ") and "+12,120.0 km" in new["hovertext"][0]
    quiet = [a["y"] for a in spec["layout"]["annotations"] if a.get("name") == "no burn"]
    assert row not in quiet                                                         # never "no manoeuvre found" on its row
    assert [a["y"] for a in spec["layout"]["annotations"] if a.get("name") == "parked"] == [row]
    heading = next(body for body in bodies if '<span class="ch-n">1</span>' in body)
    assert re.search(r"station-keeping manoeuvres found in the last 90 days, .* and 5 while IRNSS-1D was raised and parked", heading)
    assert re.search(r"<b>IRNSS-1D</b> 5 manoeuvres on its way to its slot, [^;]+; no station-keeping manoeuvre since it "
                     r"parked on \d+(<sup>\w\w</sup>)? \w+ \(21 days\)", page)
    assert "orbit raising or drift to its slot: found, not station-keeping, not scored" in page      # its mark, in the key
    assert "no manoeuvre found for IRNSS-1D" not in page and "IRNSS-1D: east-west interval not known yet" in page


def test_every_burn_is_grouped_under_its_satellite_in_the_timelines_order():
    at = run(_on("Station-keeping"))
    burn_list = next(body for body in htmls(at) if '<div class="bl">' in body)
    names = [g.split("</b>")[0] for g in burn_list.split('<div class="bl-sat"><b>')[1:]]
    rows = json.loads(at.get("plotly_chart")[0].proto.spec)["layout"]["yaxis"]["ticktext"]

    assert names and names == [name for name in rows if name in names]
    for group in burn_list.split('<div class="bl-sat">')[1:]:   # each header's count is the burns under it
        said = int(group.split('class="muted">')[1].split(" manoeuvre")[0])
        assert group.count('class="bl-row"') == said


@pytest.mark.parametrize("page, scope, comparing", [("Station-keeping", "NavIC", True), ("Geometry", "NavIC", True),
                                                    ("Overview", "NavIC", True), ("Station-keeping", "GPS", False)])
def test_a_page_with_nothing_more_to_draw_ends_with_its_foot_and_no_loading_blocks(page, scope, comparing):
    """24 Dec: Compare on and nothing picked left the grey loading blocks under "Pick satellites on the Overview to
    compare.", without the foot or the bell; so did Station-keeping for every constellation judged by plane."""
    def setup(at):
        at.session_state["scope"] = scope
        if comparing:
            at.button(key="compare_toggle").click().run()
        at.session_state["page"] = page
    bodies = htmls(run(setup))

    assert not [body for body in bodies if 'class="skel"' in body]
    assert len([body for body in bodies if 'class="footer' in body]) == 1
    assert len([body for body in bodies if 'class="nt-head"' in body]) == 1   # the bell's list
    if comparing and page != "Overview":
        assert any("Pick satellites on the Overview to compare." in body for body in bodies)


def test_no_page_ends_with_st_stop():
    """It ends the whole run, foot and all: a page raises shell.PageEnd."""
    assert not [page.name for page in (ROOT / "views").glob("*.py") if "st.stop(" in page.read_text(encoding="utf-8")]


def test_the_master_map_draws_its_canvas_and_shows_nothing_that_filters_one_systems_page():
    with time_machine.travel(FROZEN, tick=False):
        at = AppTest.from_file(str(ROOT / "dashboard.py"), default_timeout=600).run()
        at.switch_page("views/master_map.py").run()
    assert not at.exception, [e.value for e in at.exception]

    labels = [getattr(w, "label", None) for w in at.get("button_group")]
    assert "Across all constellations" in labels and "Choose a constellation" in labels   # the first row is always there
    assert not [b for b in at.button if b.key == "compare_toggle"] and "Constellations" not in labels


def test_under_compare_the_range_fits_the_constellation_with_least_history(monkeypatch):
    from datetime import date
    from ui import time_range
    monkeypatch.setattr(time_range, "firsts", lambda names, p: {"NavIC": date(2025, 10, 4), "GPS": date(2026, 9, 22)})
    assert time_range.oldest(["NavIC", "GPS"], {}) == date(2026, 9, 22)


# --- the bar on a repeat visit: 23 Dec, 50 page views used up the server's processor allowance ---

def galileo_row(epoch):
    return celestrak.as_history_row({**GSAT0101, "EPOCH": epoch})


def bar(name="Galileo", params=None, own=None):
    """What the bar shows of the orbit data: the chip, and the date its records are held from. `own`: this visitor's rows."""
    st.session_state[data.OWN_ROWS] = own or {}
    try:
        live = {"fetched": None, "ok": True, "copy_at": None}
        return (shell._data_chip([name], params or {}, live, FROZEN),
                time_range.firsts([name], params or {})[name])
    finally:
        st.session_state.pop(data.OWN_ROWS)


def test_a_repeat_visits_bar_takes_no_tables_and_does_not_read_the_rows_one_by_one(monkeypatch):
    from streamlit.runtime.caching.hashing import _CacheFuncHasher

    # 200 live rows of one satellite: the server gains a row a satellite with every new copy
    celestrak.state["rows"][37846] = [galileo_row(f"2026-10-{1 + n // 48:02d}T{n % 48 // 2:02d}:{n % 2 * 30:02d}:00.000000")
                                      for n in range(200)]
    with time_machine.travel(FROZEN, tick=False):
        first, reads, real = bar(), [], _CacheFuncHasher.to_bytes
        monkeypatch.setattr(_CacheFuncHasher, "to_bytes", lambda self, value: reads.append(1) or real(self, value))
        data.load("Galileo")   # the page's own
        monkeypatch.setattr(data, "_assess", lambda *asked: pytest.fail("the bar loaded the full tables again"))
        assert bar() == first
    assert len(reads) < 200   # value by value it was over 10,000


def test_the_bar_is_as_fresh_as_the_tables_and_one_visitors_rows_stay_theirs(monkeypatch):
    def as_the_tables(shown):
        tables = data.load("Galileo")
        assert data.dates("Galileo") == (tables["data_time"], tables["history"]["EPOCH"].min().date())
        return shown

    with time_machine.travel(FROZEN, tick=False):
        celestrak.state["rows"][37846] = [galileo_row("2026-10-03T08:00:00.000000")]
        before = as_the_tables(bar())
        assert "Orbit data 3 Oct" in before[0] and before[1] == date(2026, 10, 3)

        own = bar(own={37846: [galileo_row("2026-10-01T08:00:00.000000"), galileo_row("2026-10-05T08:00:00.000000")]})
        assert "Orbit data 5 Oct" in own[0] and own[1] == date(2026, 10, 1)
        assert bar() == before   # the next visitor, without that login

        fitted = {"satellites": [{"norad": 37846, "row": galileo_row("2026-10-06T08:00:00.000000"), "fit_km": 0.5}]}
        with monkeypatch.context() as published:
            published.setattr(data, "fitted_orbits", lambda: fitted)
            assert "Orbit data 6 Oct 08:00" in as_the_tables(bar())[0]

        celestrak.state["rows"][37846].append(galileo_row("2026-10-04T08:00:00.000000"))   # a new orbit copy
        assert "Orbit data 4 Oct" in as_the_tables(bar())[0]
        spacetrack.state["rows"][37846] = [galileo_row("2026-10-02T08:00:00.000000")]
        assert as_the_tables(bar())[1] == date(2026, 10, 2)

        worked_out, real = [], data._assess   # a changed setting is worked out for itself, and so are other elements
        monkeypatch.setattr(data, "_assess", lambda *asked: worked_out.append(asked[1]) or real(*asked))
        bar(), bar(params={"persist_window": 3})
        assert worked_out == [{"persist_window": 3}]
        celestrak.state["rows"][37846][0] = {**celestrak.state["rows"][37846][0], "INCLINATION": "55.0"}
        assert 55.0 in data.load("Galileo")["history"]["INCLINATION"].astype(float).tolist()


# --- the gear's settings: what to know before moving one ---

def test_every_setting_says_what_it_does_what_raising_and_lowering_does_and_when_to_change_it():
    from config.config import DEFAULT_PARAMS
    from ui import threshold_settings

    for setting in threshold_settings.SETTINGS:
        assert setting["key"] in DEFAULT_PARAMS and setting["group"] in threshold_settings.GROUPS
        assert setting["low"] <= DEFAULT_PARAMS[setting["key"]] <= setting["high"]
        for part in ("label", "also", "what", "raise", "lower", "when"):
            assert setting[part].strip(), (setting["key"], part)

    panel = [body for body in htmls(run()) if 'class="th-what"' in body]
    assert len(panel) == len(threshold_settings.SETTINGS)   # NavIC, judged by slot, shows every setting
    assert all("Raise it" in body and "Lower it" in body and "Change it when" in body and "Default " in body
               for body in panel)


def test_a_constellation_judged_by_plane_shows_only_the_settings_that_find_burns():
    from ui import threshold_settings

    at = run(lambda at: at.session_state.__setitem__("scope", "GPS"))

    burns = [s["key"] for s in threshold_settings.SETTINGS if s["group"] == threshold_settings.BURNS]
    assert [w.key for w in at.number_input if w.key.startswith("th_")] == [f"th_{key}_GPS" for key in burns]
    assert any("GPS is judged by orbital plane" in body for body in htmls(at))


def test_back_to_the_defaults_undoes_every_setting_moved():
    def move_then_reset(at):
        at.number_input(key="th_z_threshold_NavIC").set_value(5.0).run()
        assert at.session_state["params"] == {"z_threshold": 5.0} and not at.button(key="th_reset_NavIC").disabled
        at.button(key="th_reset_NavIC").click()

    at = run(move_then_reset)

    assert at.session_state["params"] == {} and at.number_input(key="th_z_threshold_NavIC").value == 3.5
    assert at.button(key="th_reset_NavIC").disabled   # nothing left to undo


def test_the_tab_icon_is_the_logo_on_the_dashboards_surface():
    icon = ROOT / "ui" / "opengnss_tab_icon.png"
    assert icon.read_bytes()[:8] == b"\x89PNG\r\n\x1a\n"
    assert 'page_icon=str(Path(__file__).parent / "ui" / "opengnss_tab_icon.png")' in (ROOT / "dashboard.py").read_text()


def test_a_day_of_the_month_is_written_with_its_ordinal_raised_and_plain_in_a_label():
    from ui import dates

    assert dates.html('<b title="3 Dec">by 3 Dec</b>, 4–5 Dec, 21 January, 22 Mar, 11 Nov 2026') == (
        '<b title="3 Dec">by 3<sup>rd</sup> Dec</b>, 4<sup>th</sup>–5<sup>th</sup> Dec, 21<sup>st</sup> January, '
        '22<sup>nd</sup> Mar, 11<sup>th</sup> Nov 2026')
    assert dates.html("2026-11-29, 1.5 Dec, 12:30 May") == "2026-11-29, 1.5 Dec, 12:30 May"   # not days of a month
    assert dates.html("<style>a::after { content: '3 Dec' }</style>") == "<style>a::after { content: '3 Dec' }</style>"
    assert dates.html(dates.html("on 3 Dec")) == "on 3<sup>rd</sup> Dec"   # said once, however often it passes
    assert dates.plain("newest 29 Nov 2026") == "newest 29th Nov 2026"


def test_every_link_to_another_site_opens_in_a_new_tab():
    """A reader following a source or a licence keeps the dashboard open behind it."""
    import re

    files = [*ROOT.glob("ui/**/*.py"), *ROOT.glob("ui/**/*.html"), *ROOT.glob("views/*.py"), ROOT / "dashboard.py"]
    same_tab = [f"{path.relative_to(ROOT)}: {tag}" for path in files
                for tag in re.findall(r"<a\s[^>]*href=\\?[\"']?(?:https?:|\{)[^>]*>", path.read_text())
                if "_blank" not in tag]
    assert same_tab == []


def test_a_constellation_with_less_history_never_shrinks_the_range_the_reader_chose(monkeypatch):
    # 21 Dec: after GPS (65 days held) NavIC showed "Last 65 days" though it holds a year; the reader never chose 65
    real = time_range.firsts
    gps_first = FROZEN.date() - timedelta(days=65)
    monkeypatch.setattr(time_range, "firsts", lambda names, params: {
        name: gps_first if name == "GPS" else first for name, first in real(names, params).items()})

    at = run(lambda at: (at.session_state.__setitem__("scope", "GPS"), at.switch_page("views/station_keeping.py")))
    assert at.session_state["window_days"] == 90 and at.session_state["window_shown"] == 65
    assert any("GPS history covers 65 days, so this shows 65 of the 90 days you chose." in body for body in htmls(at))
    assert wheel(at, "window_shown")["labels"][wheel(at, "window_shown")["index"]] == "65 days"

    at.session_state["scope"] = "NavIC"
    with time_machine.travel(FROZEN, tick=False):
        at.run()
    assert not at.exception
    assert at.session_state["window_days"] == 90 and at.session_state["window_shown"] == 90
    assert wheel(at, "window_shown")["labels"][wheel(at, "window_shown")["index"]] == "90 days"
    assert any("in the last 90 days" in body for body in htmls(at)) and not any("history covers" in body for body in htmls(at))

    # under Compare the range fits the shortest history, and the line names only the constellation that holds it
    at.session_state["compare"], at.session_state["compare_constellations"] = True, ["NavIC", "GPS"]
    with time_machine.travel(FROZEN, tick=False):
        at.run()
    assert not at.exception and at.session_state["window_days"] == 90
    lines = [body for body in htmls(at) if "history covers" in body]
    assert lines and all("GPS history covers 65 days" in body and "NavIC" not in body for body in lines)


def test_the_date_box_reporting_the_date_the_range_put_in_it_is_not_the_reader_s_pick(monkeypatch):
    # 23 Dec, live preview: on Galileo (77 days held) the date box sent back 7 Oct, the date the range had put in it
    # when its earliest date moved, and the reader's 90 days became 77 on every constellation after
    from types import SimpleNamespace
    today, shown = date(2026, 12, 23), date(2026, 10, 7)
    state = {"window_days": 90, "_window_from": shown, "_window_from_shown": shown}
    monkeypatch.setattr(time_range, "st", SimpleNamespace(session_state=state))
    time_range._from_date(today)
    assert state["window_days"] == 90
    state["_window_from"] = date(2026, 11, 1)   # a date the reader picked
    time_range._from_date(today)
    assert state["window_days"] == 52


def _tooltip_links(at):
    """[(the link's address, the section it opens or "")] of every link that ends a tooltip on the page."""
    page = " ".join(htmls(at))
    return page, [(href, section) for href, section in
                  re.findall(r'<span class="tt-foot"><a class="tt-src" href="([^"]*)"(?: data-open="([^"]*)")?', page)]


@pytest.mark.parametrize("page, scope", [("home", "NavIC"), ("overview", "NavIC"), ("overview", "QZSS"), ("overview", "GPS"),
                                         ("station_keeping", "NavIC"), ("station_keeping", "GPS"), ("geometry", "NavIC"),
                                         ("geometry", "GPS"), ("news", "NavIC"), ("master_map", "NavIC"), ("library", "NavIC")])
def test_every_link_that_ends_a_tooltip_leads_to_an_entry_or_a_term_that_exists(page, scope):
    from ui import glossary

    at = run(lambda at: (at.session_state.__setitem__("scope", scope), at.switch_page(f"views/{page}.py")))
    html, links = _tooltip_links(at)
    if page in ("overview", "station_keeping", "geometry") and scope != "GPS":   # GPS has no orbit records in the tests' data
        assert links
    for href, section in links:
        if not section:
            assert glossary.jump(href.removeprefix("/library?term=")), href
            continue
        entry = href.removeprefix("#")
        assert html.count(f'id="{entry}"') == 1, href                      # the entry is on this page, once
        body = next(body for body in htmls(at) if f'id="{entry}"' in body)
        assert body.startswith('<div class="rv-body">'), href               # inside a section that opens
        assert any(box.key == f"rvx_{section}" for box in at.checkbox), section
    cards = re.findall(r'role="tooltip" id="[^"]+">(.*?)(?=<span class="tt-card"|$)', html, re.S)
    assert all(card.count('class="tt-foot"') <= 1 for card in cards)        # one link per tooltip


def test_compare_ends_in_help_that_says_what_each_score_shown_weighs():
    at = run(_compare(picks={"NavIC": ["IRNSS-1B"], "QZSS": ["QZS-3 (Michibiki-3)"]}, constellations=["NavIC", "QZSS"]))

    assert any("Need help reading this page?" in body for body in htmls(at))
    help_, = [body for body in htmls(at) if '<h4>NavIC</h4>' in body]
    assert "<h4>QZSS</h4>" in help_
    page, links = _tooltip_links(at)
    ids = [href.removeprefix("#") for href, section in links if section]
    assert all(page.count(f'id="{entry}"') == 1 for entry in ids)
