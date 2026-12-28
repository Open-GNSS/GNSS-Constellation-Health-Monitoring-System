"""The public scores on one saved real day (tests/real_day.py), when every file is read and when one is refused."""
import json
import os
import re
import subprocess
import sys
import threading
from datetime import timedelta

import pytest
import streamlit as st
from streamlit.testing.v1 import AppTest

from real_day import OWN_REGISTRY, SOURCES
from test_dashboard_shell import ROOT, segmented_controls_rerun  # noqa: F401 (fixture)
from ui import almanac_status, data, next_step, nutshell_health, satellite_score, scores, shell, system_summary
from ui.contact_settings import TOKEN_ENV, URL_ENV
from ui.systems import SYSTEMS

# {constellation: (score, healthy, of, silent, no data)}. A change here changes what the public reads: say why in the
# pull request. The scores rest on made-up slot positions (tests/real_day.py), so they are not the ones the site showed.
# 25 Dec, health × dependability: NavIC 45 to 28 (45.0 × 63%), with IRNSS-1I no longer healthy (80.0 × 90% = 72.0), and
# GLONASS 82 to 81 (82.4 × 98.7%).
# 26 Dec, a loss counts the accuracy that goes, not only the positions: GPS 94 to 82, GLONASS 81 to 73, BeiDou-3 88 to 83,
# Galileo 84 to 80. NavIC and QZSS stay: NavIC's four are each needed for any position, and no QZSS one is ageing.
# 26 Dec, the chance that a satellite stops comes from its constellation's own record (registry/stops.csv), not from its
# risk word: GPS 82 to 92, BeiDou-3 83 to 86, GLONASS 73 to 77, Galileo 80 to 82 and NavIC 28 to 29, where 0.1 and 0.3 were
# too high for the ageing; QZSS 63 to 59, as its younger satellites no longer have a chance of 0. A satellite counts healthy on its
# health today alone (the founder, 26 Dec), so NavIC's count goes 0 to 2: IRNSS-1B and IRNSS-1I work, and may leave within a year.
SCORES = {"NavIC": (29, 2, 9, 3, 2), "QZSS": (59, 2, 6, 0, 0), "BeiDou-3": (86, 24, 40, 0, 3), "GPS": (92, 19, 32, 0, 0),
          "GLONASS": (77, 20, 29, 0, 2), "Galileo": (82, 27, 32, 0, 0)}
# The same day in full, under the name of the rule that made it (ui/satellite_score.py RULE): {constellation or part: (score,
# health, dependability, its satellites' own scores added up)}. A new rule gets a new name and a new entry here. The figures
# under a name that visitors have had stay as they are: a score stored under it is read as one by that same rule.
BY_RULE = {"health-x-dependability-3": {
    "NavIC": (29, 44.980, 64.279, 363.3), "QZSS": (59, 62.917, 94.362, 398.4),
    "BeiDou-3": (84, 84.550, 99.648, 661.8), "BeiDou-3 MEO": (92, 93.750, 98.575, 2791.6), "BeiDou-3, whole": (86, 87.667, 98.228, 3453.4),
    "GPS": (92, 93.698, 98.494, 3167.0), "GLONASS": (77, 82.280, 93.421, 2386.2), "Galileo": (82, 84.375, 97.473, 2698.0)}}
MOVED_SAYS = ("With the same input, the scores are not those written down for the rule {rule}: {moved}. Either this move is not wanted, or RULE "
              "in ui/satellite_score.py needs a new name, with its scores in BY_RULE here.")
SLOTTED = ("NavIC", "QZSS", "BeiDou-3")   # each satellite holds a longitude slot, so each has a next east-west manoeuvre


def plain(value):
    """`value` as JSON holds it: a tuple is a list; a key that is not a word, or a value that is no plain one, stays and differs."""
    if isinstance(value, dict):
        return {key: plain(each) for key, each in value.items()}
    return [plain(each) for each in value] if isinstance(value, (list, tuple)) else value


def counted():
    data.refresh()
    wholes = {system: system_summary.whole(system, [scores.summary(part) for part in parts])
              for system, parts in SYSTEMS.items()}
    return {system: tuple(whole[key] for key in ("score", "healthy", "total", "silent", "unknown"))
            for system, whole in wholes.items()}


def in_full():
    """BY_RULE's figures as the code works them out now."""
    out = {}
    for system, parts in SYSTEMS.items():
        each = {part: scores.work_out(part) for part in parts}
        named = {**each, f"{system}, whole": system_summary.whole(system, list(each.values()))} if len(parts) > 1 else each
        own = {part: sum(reading["score"] or 0 for reading in measured["readings"].values()) for part, measured in each.items()}
        for name, measured in named.items():
            out[name] = (measured["score"], *(round(figure, 3) for figure in (
                measured["health"], measured["dependability"][0], own.get(name, sum(own.values())))))
    return out


def test_the_six_scores_of_the_day():
    """In a Python of its own, on that day's registry: a weekly registry proposal must not be stopped by a fixed answer
    (13 and 20 Dec), and the app reads some tables as it starts."""
    done = subprocess.run([sys.executable, "-m", "pytest", "-q", "--tb=short", "--show-capture=no", "-p", "no:cacheprovider",
                           f"{__file__}::test_on_that_days_registry"],
                          cwd=ROOT, env={**os.environ, OWN_REGISTRY: "1"}, capture_output=True, text=True)
    assert done.returncode == 0 and "1 passed" in done.stdout, done.stdout[-3000:]


@pytest.mark.skipif(not os.environ.get(OWN_REGISTRY), reason="run by test_the_six_scores_of_the_day")
def test_on_that_days_registry(real_day):
    with real_day.at():
        data.refresh()
        now, held = in_full(), BY_RULE.get(satellite_score.RULE, {})
        moved = {name: f"{held.get(name)} to {figures}" for name, figures in now.items() if figures != pytest.approx(held.get(name), abs=0.002)}
        assert not moved, MOVED_SAYS.format(rule=satellite_score.RULE, moved=moved)
        assert counted() == SCORES
        for system, parts in SYSTEMS.items():
            each = [scores.summary(part) for part in parts]
            for summary in (*each, system_summary.whole(system, each)):   # plain values: they can be stored and read back
                assert json.loads(json.dumps(summary, allow_nan=False)) == plain(summary)
    assert not real_day.unknown


@pytest.mark.parametrize("source", ["orbits", "daily check", "fitted orbits", "coverage", "operating status"])
def test_a_file_refused_after_it_was_read_moves_no_score(real_day, source):
    """25 Dec: one refused download of the daily check moved five of the six scores (NavIC 45 to 61 on this day)."""
    with real_day.at():
        read = counted()
    before, running = real_day.asked[source], set(threading.enumerate())
    real_day.refused = {source}
    st.cache_data.clear()                 # with the clock, past the time every copy is kept without asking again
    with real_day.at(minutes=70):
        assert counted() == read
        for thread in set(threading.enumerate()) - running:   # a copy asked for again behind the page
            thread.join(10)
        assert counted() == read              # and now that the refusal has arrived
    assert real_day.asked[source] > before, "not asked for again, so nothing was refused"


def test_a_restart_while_the_almanac_is_down_keeps_every_score_and_says_from_when(real_day):
    with real_day.at():
        read = counted()
        opened("Geometry", scope="GPS")
        real_day.restart(disk=True)
        real_day.refused = set(SOURCES)
        assert counted() == read
        home, geometry = (" ".join(words(opened(page, scope="GPS"))) for page in (shell.HOME, "Geometry"))
    assert "Operating status not refreshed; as of 25 th Dec 08:44 UTC" in home
    assert "file could not be read" not in geometry   # the position-error file too large for memory comes from disk


def opened(page, **state):
    """`page` opened with `state` in the session."""
    at = AppTest.from_file(str(ROOT / "dashboard.py"), default_timeout=120)
    for key, value in state.items():
        at.session_state[key] = value
    if page != shell.HOME:
        at.switch_page(dict(shell.PAGES)[page])
    at.run()
    assert not at.exception, [error.value for error in at.exception]
    return at


def words(at):
    """What each piece of the page says, without the markup."""
    return [re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", part.proto.body)).strip() for part in at.get("html")]


def test_home_and_overview_show_the_scores_that_were_counted(real_day):
    with real_day.at():
        home, scored = words(opened(shell.HOME)), counted()
        for system, (score, healthy, total, *_) in scored.items():
            card = next(text for text in home if text.startswith(f"{system} ") and " / 100 " in text)
            assert f" {score} / 100 " in card and f" {healthy} of {total} " in card, card[:200]
            overview = " | ".join(words(opened("Overview", scope=SYSTEMS[system][0])))
            assert re.search(rf"\b{score} ?/100 score {healthy} of {total} |score {score} of 100 {healthy} of {total} ",
                             overview), system


def test_home_counts_with_the_limits_moved_on_a_constellations_page(real_day, monkeypatch):
    asked, summary = {}, scores.summary

    def note(part, params=None):
        asked.setdefault(page, {})[part] = params
        return summary(part, params)

    monkeypatch.setattr(scores, "summary", note)
    with real_day.at():
        page = "Overview"
        left = opened(page, scope="NavIC", th_drift_tolerance_gso_NavIC=0.2).session_state
        page = shell.HOME
        opened(page, scope="NavIC", params=left["params"])
    assert asked[shell.HOME]["NavIC"] == asked["Overview"]["NavIC"] == {"drift_tolerance_gso": 0.2}


def worked_out(name, now, edge, last, off=False, confirm=False):
    """A look ahead (ui/next_step.py satellite_forecast): the saved day's history is too short to work one out."""
    row = lambda days: {"date": now + timedelta(days=days), "delta_lambda_dot_deg_per_day": -0.01, "delta_a_km": 1.0,  # noqa: E731
                        "delta_v_m_s": 0.1}
    return {"name": name, "status": "ok", "as_of": now, "off": off, "confirm": confirm, "station": 0.0, "pos": 0.7 if off else 0.1,
            "box": 0.5, "own_known": True, "own_half": 0.4, "v0": 0.01, "edge_days": edge, "orbit_type": "GEO", "slot": 135.0,
            "station_lon": 121.6, "rows": {"ideal": row(9), "last_chance": row(last)}}


def test_home_and_overview_name_the_same_next_manoeuvre(real_day, monkeypatch):
    """25 Dec, NavIC: Home still said "IRNSS-1F by 4 Jan" from a file counted at 12:17, while Overview, on newer orbits,
    had it manoeuvred and named IRNSS-1C. And on the same orbits Home picked by the latest date to manoeuvre, Overview by
    the deadband edge: here the first satellite reaches its edge first, and the second must manoeuvre first."""
    first, second = {}, {}
    for part in SLOTTED:
        first[part], second[part] = list(data.SATELLITES[part])[:2]

    def forecast(name, history, classes, now, tolerance=1.0, constellation="", off=False):
        if name not in (first[constellation], second[constellation]):
            return {"name": name, "status": "settling", "off": False, "confirm": False}
        return worked_out(name, now, *((20, 18) if name == first[constellation] else (24, 12)))

    monkeypatch.setattr(next_step, "satellite_forecast", forecast)
    said = lambda at: [re.sub(r"(\d) (?:st|nd|rd|th) ", r"\1 ", text) for text in words(at)]   # "6 th Jan": 6 Jan  # noqa: E731
    with real_day.at():
        home = said(opened(shell.HOME))
        for part in SLOTTED:   # 12 days from the saved 25 Dec
            card = next(text for text in home if text.startswith(f"{part} ") and " / 100 " in text)
            assert f"deadband: {second[part]} by 6 Jan, {first[part]} by 12 Jan." in card, card
            assert f"6 Jan latest date to manoeuvre · {second[part]}" in card, card
            overview = " ".join(said(opened("Overview", scope=part)))
            assert f"{second[part]} leaves its longitude deadband about 18 January unless it manoeuvres by 6 January" in overview
            station = " ".join(said(opened("Station-keeping", scope=part)))
            assert f"{second[part]} leaves its longitude deadband about 18 January unless it manoeuvres by 6 January" in station


def test_overviews_health_finding_and_station_keeping_card_count_the_same_satellites_outside(real_day, monkeypatch):
    """25 Dec, QZSS: one title said 3 of 6 satellites are outside their longitude deadband, another named two."""
    away = []

    def forecast(name, history, classes, now, tolerance=1.0, constellation="", off=False):
        if off:
            away.append(name)
        return worked_out(name, now, 60, 58, off, off and name == away[0])

    monkeypatch.setattr(next_step, "satellite_forecast", forecast)
    monkeypatch.setattr(nutshell_health, "losses", lambda measured: [("station", 40.0)])   # the finding this is about
    with real_day.at():
        page = " ".join(words(opened("Overview", scope="QZSS")))
    away = list(dict.fromkeys(away))
    assert len(away) > 1, away   # the saved day has some off the slot in our table
    n = len(away) - 1
    assert f"{n} of 6 satellites are outside their longitude deadband, and 1 more has a slot to confirm" in page
    assert f"It does not pass {away[0]}: slot to confirm" in page
    named = " and ".join([", ".join(away[1:-1]), away[-1]]) if n > 1 else away[1]
    assert f"{named} {'are' if n > 1 else 'is'} outside {'their longitude deadbands' if n > 1 else 'its longitude deadband'}" in page


def test_each_note_on_missing_data_is_on_its_page_and_goes_once_the_data_is_there(real_day, monkeypatch):
    """ui/contact_settings.py DATA_WANTED: the note on a status shows while a status is unknown, and the one on propellant
    while a satellite in its table has no budget of its own."""
    monkeypatch.setenv(URL_ENV, "http://localhost:8787/contact")
    monkeypatch.setenv(TOKEN_ENV, "test-write-token")
    notes = lambda page, part: [b.key.removeprefix("data_wanted_") for b in opened(page, scope=part).button  # noqa: E731
                                if str(b.key).startswith("data_wanted_")]
    first, second, settling = list(data.SATELLITES["NavIC"])[:3]
    monkeypatch.setattr(next_step, "satellite_forecast", lambda name, history, classes, now, *_, **__: (
        worked_out(name, now, 60, 58) if name in (first, second) else {"name": name, "status": "settling", "off": False, "confirm": False}))
    monkeypatch.setattr(next_step, "fuel_forecast", lambda *_, **__: None)   # too little history for a rate
    budgets = {first: {"budget_m_s": "400"}}
    monkeypatch.setattr(next_step, "_budgets", lambda: budgets)
    with real_day.at():
        assert notes("Overview", "NavIC") == ["health_NavIC", "signals_NavIC"]
        assert notes("Overview", "GLONASS") == ["health_GLONASS"]
        assert notes("Overview", "Galileo") == []
        assert notes("Geometry", "NavIC") == ["position_NavIC"] and notes("Geometry", "QZSS") == ["position_QZSS"]
        assert notes("Station-keeping", "NavIC") == ["propellant_"]

        monkeypatch.setattr(almanac_status, "any_unknown", lambda measured: False)
        assert notes("Overview", "NavIC") == ["signals_NavIC"] and notes("Overview", "GLONASS") == []
        budgets[second] = {"budget_m_s": "400"}   # each satellite in the table has one: those not in it do not count
        assert not next_step.has_budget(settling) and notes("Station-keeping", "NavIC") == []


def test_a_status_is_unknown_while_any_satellite_has_none():
    assert almanac_status.any_unknown({"operating": {"A": {"value": "in service"}, "B": {"value": "unknown"}}})
    assert not almanac_status.any_unknown({"operating": {"A": {"value": "in service"}, "B": {"value": "not usable"}}})
    assert not almanac_status.any_unknown({})   # no status read for the constellation at all
