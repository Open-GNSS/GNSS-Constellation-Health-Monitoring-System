"""A satellite's score is the lower of Orbit and Dependability (ui/satellite_score.py), and the share of the service
that goes with each satellite (ui/coverage_loss.py)."""
import json
import re
from datetime import date, datetime, timedelta, timezone
from html import unescape

import numpy as np
import pytest

from ui import coverage_loss, meo_overview, nutshell_geometry, satellite_score, surfaces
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


def test_a_reading_carries_the_loss_half_of_its_reason_for_the_risk_card():
    assert _read()["lost"] == "no other satellite can cover for it"
    assert _read(100.0, _loss(0.0))["lost"] == "losing it changes nothing: others cover"
    assert _read(loss=None)["lost"] == ""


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


def test_the_face_gives_the_reason_when_dependability_sets_the_score():
    """IRNSS-1I, 20 Dec: 90 from dependability, while its next manoeuvre was the sentence. The reason is on the face; the
    manoeuvre stays in the card."""
    step = {"text": "Next east-west manoeuvre 20-21 Dec", "tone": "ok"}
    html = surfaces.calm_tile("GSAT0201", score=95.0, slot="in slot", slot_status="ok", checks=[], next_step=step,
                              scored=_read(word="moderate", used=0.86))
    face, card = html.split('<div class="sat-detail')
    assert ">86% through its 10-year design life, and no other satellite can cover for it.</div>" in face
    assert "Next east-west" not in face and "Next east-west" in card
    by_orbit = surfaces.calm_tile("GSAT0201", score=60.0, slot="in slot", slot_status="ok", checks=[], next_step=step, scored=_read(60.0))
    assert "Next east-west" in by_orbit.split('<div class="sat-detail')[0]


def _row(name, score, part=100):
    return {"name": name, "signal_id": name[-3:], "plane": "A", "plane_agrees": True, "u": 10 * score, "slot": "A1",
            "slot_at": 0, "node_rate": 0, "score": score, "status": "Healthy", "parts": {"plane": part, "spacing": 100},
            "checks": [("plane", "", "", 0, part), ("spacing", "", "", 0, 100)]}


def _reading(score, by="orbit"):
    return {"score": score, "by": by, "orbit": 100.0, "dependability": None, "missing": "", "why": "", "sources": []}


@pytest.mark.parametrize("part", [100, 75, 10])
def test_every_score_s_tile_and_dot_take_the_band_of_the_number_they_show(monkeypatch, part):
    """Every score a tile can print, 0.0 to 100.0, whatever its weakest orbit part: number, tile and dot agree."""
    import pandas as pd
    scores = [n / 10 for n in range(0, 1001)] + [79.96, 59.96]   # those two print as 80.0 and 60.0
    rows = [_row(f"S{i:04}", score, part) for i, score in enumerate(scores)]
    reads = {row["name"]: _read(row["score"], loss=None) for row in rows}
    drawn = []
    monkeypatch.setattr(meo_overview, "plane_strip", lambda sats: drawn.extend(sats) or "")
    meo_overview._strip(rows, reads)
    tiles = meo_overview.tiles({"rows": rows, "health": pd.DataFrame([{"Satellite": r["name"]} for r in rows])},
                               calm=True, scored=reads)
    for sat in drawn:
        html = tiles[sat["name"]][0]
        said, shown = re.search(r'sat-bezel-score (\w+)"><span><span class="tt"><span[^>]*>([\d.]+)<', html).groups()
        assert said == sat["tone"] == surfaces.band(float(shown)), (sat["name"], shown, part)
        assert f'sat-bezel {said}"' in html and sat["score"].startswith(shown)


def _colours(ring):
    return re.findall(r"var\(--(ok|warn|bad)\)", ring)


def test_the_ring_takes_the_number_s_colour_and_a_failed_check_keeps_its_own():
    checks = [{"key": key, "label": key, "status": "ok", "square": square, "now": "", "tip": ""}
              for key, square in (("orbit", "ok"), ("station", "drop"), ("clock", "ok"))]
    tile = lambda read: surfaces.calm_tile("S", score=100.0, slot="in step", style="bezel", checks=checks, scored=read)
    ring = lambda read: _colours(re.search(r'sat-bezel-ring" style="([^"]*)"', tile(read)).group(1))
    assert ring(_reading(95.0)) == ["ok", "warn", "ok"]
    assert ring(_reading(50.0)) == ["bad", "warn", "bad"]
    assert ring(_reading(70.0, "dependability")) == ["warn", "warn", "warn"]
    assert ring(_reading(0.0, "out of service")) == ["bad", "bad", "bad"]


def test_a_slot_satellite_s_check_line_keeps_each_check_s_own_colour():
    """Its line is under the picture, not round the number. Out of service alone takes it over: no green under a 0."""
    checks = [{"key": key, "label": key, "status": "ok", "square": square, "now": "", "tip": ""}
              for key, square in (("orbit", "ok"), ("station", "drop"))]
    line = lambda read: re.findall(r'sat-check-seg (\w+)"', surfaces.calm_tile(
        "S", score=100.0, slot="in slot", slot_status="ok", checks=checks, scored=read))
    assert line(_reading(70.0, "dependability")) == ["ok", "warn"]
    assert line(_reading(0.0, "out of service")) == ["bad", "bad"]


def test_the_3d_view_s_card_gives_the_tile_s_score():
    import pandas as pd
    from ui.components.orbit_view import hover_cards
    health = pd.DataFrame([{"Satellite": "GSAT0210", "Type": "MEO", "Overall Score": 100.0}])
    row = {"name": "GSAT0210", "note": "", "state": "in slot", "deviation_deg": 0.0}
    card = hover_cards([row], satellite_score.in_table(health, {"GSAT0210": _reading(0.0, "out of service")}))[0]
    assert (card["score"], card["band"]) == (0.0, "bad")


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


def test_the_loss_is_a_share_of_what_there_was_not_of_everything():
    """Half the places have a position; the satellite that gives it to all of them takes all of it, not half."""
    def grid(satellites, *_):
        return np.array([[2.0 if "a" in satellites else np.nan], [np.nan]]), None
    out = coverage_loss.figures({"a": 1, "b": 2}, np.zeros(2), np.zeros(2), [0], 5.0, grid)
    assert (out["base"], out["by_satellite"]) == (0.5, {"a": 1.0, "b": 0.0})


def test_no_position_anywhere_gives_no_figures():
    none = lambda *args: (np.full((1, 1), np.nan), None)
    assert coverage_loss.figures({"a": 1}, np.zeros(1), np.zeros(1), [0], 5.0, none) is None


def _published(monkeypatch, doc, name="NavIC"):
    from ui import nutshell_geometry
    satellite_score._loss.clear()
    asked = []
    monkeypatch.setattr(nutshell_geometry, "read",
                        lambda file: asked.append(file) or (doc if doc and file.endswith(str(doc.get("day"))) else None))
    return READ_PUBLISHED(name), asked


def _file(days_ago=0, **more):
    day = datetime.now(timezone.utc).date() - timedelta(days=days_ago)
    return {"made": "m", "day": day.isoformat(), "loss": {"base": 0.9, "by_satellite": {"a": 1.0}}, **more}


@pytest.mark.parametrize("doc", [None, _file(loss=None), _file(loss={"by_satellite": "broken"}),
                                 _file(loss={"by_satellite": {"a": 2}}), _file(day="soon"), _file(days_ago=3)])
def test_a_coverage_file_without_usable_figures_gives_none(monkeypatch, doc):
    """No file, a file from before the key, a broken one, or one older than coverage-data keeps."""
    assert _published(monkeypatch, doc)[0] is None


def test_the_figures_are_read_once_for_both_beidou_parts(monkeypatch):
    read, asked = _published(monkeypatch, _file(days_ago=1), "BeiDou-3 MEO")
    today = datetime.now(timezone.utc).date()
    assert read["by_satellite"] == {"a": 1.0} and asked == [f"BeiDou-{today}", f"BeiDou-{today - timedelta(days=1)}"]
    assert read["file"] == f"BeiDou-{today - timedelta(days=1)}"   # the source links the file it read
    assert READ_PUBLISHED("BeiDou-3") == read and len(asked) == 2   # kept, not asked again
    _, asked = _published(monkeypatch, None)
    READ_PUBLISHED("NavIC")
    assert len(asked) == 6   # a failed read is not kept: the next page asks again (3 files each)


@pytest.mark.parametrize("broken", [{}, {"loss": None}, {"loss": {"by_satellite": {}}}, {"loss": {"by_satellite": {"A": "x"}}},
                                    {"day": "", "loss": {"by_satellite": {"A": 0.5}}}])
def test_a_newest_coverage_file_with_no_loss_figures_does_not_hide_the_day_before(monkeypatch, broken):
    """Without them there would be no score, beside a good file of yesterday."""
    today, before = (nutshell_geometry.day_file("GPS", date(2026, 12, day)) for day in (25, 24))
    files = {today: {"day": "2026-12-25", **broken},
             before: {"day": "2026-12-24", "made": "m", "loss": {"base": 1.0, "by_satellite": {"A": 0.5}}}}
    monkeypatch.setattr(nutshell_geometry, "read", files.get)
    satellite_score._loss.clear()
    assert satellite_score._loss("GPS", date(2026, 12, 25))["day"] == "24 Dec"
    del files[before]
    satellite_score._loss.clear()
    with pytest.raises(LookupError):
        satellite_score._loss("GPS", date(2026, 12, 25))
