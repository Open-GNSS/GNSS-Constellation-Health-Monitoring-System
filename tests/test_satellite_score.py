"""A satellite's score is the lower of Orbit and Dependability (ui/satellite_score.py), and the share of the service
that goes with each satellite (ui/coverage_loss.py)."""
import json
import re
from datetime import datetime, timedelta, timezone
from html import unescape

import numpy as np
import pytest

from ui import coverage_loss, meo_overview, satellite_score, surfaces
from ui.overview_settings import RISK_CHANCE

READ_PUBLISHED = satellite_score.published_loss   # the real one: conftest replaces it in every test


def _snapshot(value="in service", word="high", used=1.27, years=10, finding="past"):
    return {"snapshot": {"version": 1, "satellites": [{"svn": "E201", "name": "GSAT0201"}], "decisions": [
        {"entity": "E201", "kind": "operating_status", "value": value, "source": "the operator's page"},
        {"entity": "E201", "kind": "risk", "value": word, "evidence": json.dumps({
            "findings": [{"word": word, "says": finding, "rule": "S3" if word == "no data" else "S4"}],
            "inputs": {"used_fraction": used, "design_life": {"years": years}}})}]}}


def _loss(share):
    return {"made": "2026-12-20T07:20:00Z", "day": "20 Dec", "base": 0.95, "by_satellite": {"GSAT0201": share}}


def _read(orbit=95.0, loss=_loss(1.0), **snapshot):
    return satellite_score.readings("Galileo", {"GSAT0201": orbit}, _snapshot(**snapshot), loss)["GSAT0201"]


def test_the_lower_of_the_two_sets_the_score_and_is_named():
    assert (_read(95.0)["score"], _read(95.0)["by"]) == (70.0, "dependability")
    assert (_read(46.0)["score"], _read(46.0)["by"]) == (46.0, "orbit")
    tie = _read(100.0, _loss(0.0))
    assert (tie["score"], tie["by"], tie["dependability"]) == (100.0, "orbit", 100.0)


@pytest.mark.parametrize("word", ["low", "moderate", "high"])
def test_no_loss_gives_100_whatever_the_age(word):
    assert _read(word=word, loss=_loss(0.0))["dependability"] == 100.0


def test_chance_times_loss():
    assert _read(word="high")["dependability"] == 70.0
    assert _read(word="moderate", used=0.86)["dependability"] == 90.0
    assert _read(word="low", used=0.2)["dependability"] == 100.0
    assert _read(word="high", loss=_loss(0.25))["dependability"] == pytest.approx(92.5)


@pytest.mark.parametrize("value", ["not usable", "retired"])
def test_not_usable_or_retired_is_zero(value):
    read = _read(100.0, _loss(0.0), value=value, word="out of service")
    assert (read["score"], read["by"]) == (0.0, "out of service")
    assert _read(None, value=value)["score"] is None   # set aside: it has no score to lower


@pytest.mark.parametrize("says, kwargs", [
    ("operating status is unknown", {"value": "unknown"}),
    ("No design life is held", {"word": "no data", "used": None, "years": None, "finding": "No design life is held for it."}),
    ("not been published", {"loss": None}),
    ("not among the satellites counted", {"loss": {**_loss(1.0), "by_satellite": {}}}),
    ("risk has not been worked out", {"word": "out of service"}),   # in service again, the risk not yet read again
])
def test_each_missing_input_leaves_the_orbit_score_and_says_so(says, kwargs):
    read = _read(95.0, **kwargs)
    assert (read["score"], read["by"], read["dependability"]) == (95.0, "orbit", None)
    assert says in read["missing"]


def test_without_the_almanac_the_score_is_the_orbit_score():
    read = satellite_score.readings("Galileo", {"GSAT0201": 88.0}, {"snapshot": None}, _loss(1.0))["GSAT0201"]
    assert (read["score"], read["by"], read["dependability"]) == (88.0, "orbit", None) and "not read" in read["missing"]


def test_the_reason_is_one_plain_line():
    assert _read()["why"] == "Past its 10-year design life, and no other satellite can cover for it"
    assert _read(100.0, _loss(0.0))["why"] == "Past its 10-year design life, but losing it changes nothing: others cover"
    assert _read(word="low", used=0.2, loss=_loss(0.2549))["why"] == \
        "20% through its 10-year design life, but losing it takes 25% of the service"


def test_every_risk_word_with_an_age_has_a_chance():
    assert set(RISK_CHANCE) == {"Low risk", "Moderate risk", "High risk"}


def test_a_tile_shows_one_number_its_name_and_both_scores_in_the_detail():
    html = unescape(surfaces.calm_tile("GSAT0201", score=95.0, slot="in step", style="bezel", checks=[], scored=_read(95.0)))
    assert '<span class="sat-bezel-score warn">' in html and ">70.0<" in html
    assert 'class="sat-score-of">dependability<' in html
    assert "95.0" in html and "Past its 10-year design life, and no other satellite can cover for it" in html
    assert "High risk" not in html and "orbit × risk" not in html
    tip = re.search(r'role="tooltip".*?</span></span></span>', html).group(0)
    assert "title=" not in tip
    assert "Coverage file, 20 Dec" in html
    missing = unescape(surfaces.calm_tile("GSAT0201", score=95.0, slot="in step", style="bezel", checks=[],
                                          scored=_read(95.0, loss=None)))
    assert ">95.0<" in missing and "no data" in missing and "not been published" in missing


def test_the_face_says_why_when_dependability_sets_a_low_score():
    face = lambda read: surfaces.calm_tile("GSAT0201", score=95.0, slot="in slot", slot_status="ok", checks=[], scored=read)
    said = '<div class="sat-sentence calm-clamp-2">Past its 10-year design life, and no other satellite can cover for it.'
    assert said in face(_read()) and "sat-sentence" not in face(_read(loss=_loss(0.25)))


def _row(name, score, part=100):
    return {"name": name, "signal_id": name[-3:], "plane": "A", "plane_agrees": True, "u": 10 * score, "slot": "A1",
            "slot_at": 0, "node_rate": 0, "score": score, "status": "Healthy", "parts": {"plane": part, "spacing": 100},
            "checks": [("plane", "", "", 0, part), ("spacing", "", "", 0, 100)]}


def test_planes_and_satellites_give_every_satellite_the_same_colour(monkeypatch):
    """Each score from each rule, and one marginal part under a high score: the dot is the tile's colour."""
    import pandas as pd
    def read(score, by="orbit"):
        return {"score": score, "by": by, "orbit": 100.0, "dependability": None, "missing": "", "why": "", "sources": []}
    cases = {"S01": (100, 100, read(100.0)), "S02": (100, 100, read(70.0, "dependability")),
             "S03": (100, 100, read(0.0, "out of service")), "S04": (95, 75, read(95.0)), "S05": (50, 50, read(50.0))}
    rows = [_row(name, orbit, part) for name, (orbit, part, _) in cases.items()]
    reads = {name: case[2] for name, case in cases.items()}
    drawn = []
    monkeypatch.setattr(meo_overview, "plane_strip", lambda sats: drawn.extend(sats) or "")
    meo_overview._strip(rows, reads)
    tiles = meo_overview.tiles({"rows": rows, "health": pd.DataFrame([{"Satellite": r["name"]} for r in rows])},
                               calm=True, scored=reads)
    for sat in drawn:
        assert f'<span class="sat-bezel-score {sat["tone"]}">' in tiles[sat["name"]][0], sat["name"]
    assert [sat["tone"] for sat in drawn] == ["ok", "warn", "bad", "warn", "bad"]


def test_the_loss_is_the_share_of_the_position_giving_place_and_time(monkeypatch):
    """Four of four needed: each takes it all. A fifth that only one of two places sees takes only what it alone gives."""
    def grid(satellites, lats, lons, times, mask):
        fix = np.full((2, 1), np.nan)
        if {"a", "b", "c", "d"} <= set(satellites):
            fix[0] = 2.0
            if "e" in satellites:
                fix[1] = 2.0
        return fix, None
    out = coverage_loss.figures({k: k for k in "abcde"}, np.array([0.0, 60.0]), np.zeros(2), [0], 5.0, grid)
    assert out["base"] == 1.0
    assert out["by_satellite"]["a"] == 1.0
    assert out["by_satellite"]["e"] == pytest.approx(1 / 3, abs=1e-4)   # the place at 60° weighs half the one at the equator


def test_no_position_anywhere_gives_no_figures():
    none = lambda *args: (np.full((1, 1), np.nan), None)
    assert coverage_loss.figures({"a": 1}, np.zeros(1), np.zeros(1), [0], 5.0, none) is None


def _published(monkeypatch, doc, name="NavIC"):
    from ui import nutshell_geometry
    satellite_score._loss.clear()
    asked = []
    monkeypatch.setattr(nutshell_geometry, "read", lambda file: asked.append(file) or (doc if "-" not in file else None))
    return READ_PUBLISHED(name), asked


def _file(days_ago=0, **more):
    day = datetime.now(timezone.utc).date() - timedelta(days=days_ago)
    return {"made": "m", "day": day.isoformat(), "loss": {"base": 0.9, "by_satellite": {"a": 1.0}}, **more}


@pytest.mark.parametrize("doc", [None, _file(loss=None), _file(loss={"by_satellite": "broken"}),
                                 _file(loss={"by_satellite": {"a": 2}}), _file(day="soon"), _file(days_ago=2)])
def test_a_coverage_file_without_usable_figures_gives_none(monkeypatch, doc):
    """No file, a file from before the key, a broken one, or one as old as the coverage map refuses."""
    assert _published(monkeypatch, doc)[0] is None


def test_the_figures_are_read_once_for_both_beidou_parts(monkeypatch):
    read, asked = _published(monkeypatch, _file(days_ago=1), "BeiDou-3 MEO")
    assert read["by_satellite"] == {"a": 1.0} and asked == ["BeiDou"]
    assert READ_PUBLISHED("BeiDou-3") == read and asked == ["BeiDou"]   # kept, not asked again
    _, asked = _published(monkeypatch, None)
    READ_PUBLISHED("NavIC")
    assert len(asked) == 6   # a failed read is not kept: the next page asks again
