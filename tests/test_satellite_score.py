"""A satellite's score is its health × its dependability (ui/satellite_score.py), and the share of the
service that goes with each satellite (ui/coverage_loss.py)."""
import json
import re
from datetime import date, datetime, timedelta, timezone
from html import unescape

import numpy as np
import pytest

from ui import coverage_loss, meo_overview, nutshell_geometry, orbit_section, palette, satellite_score, surfaces
from analysis import stop_chance


@pytest.fixture(autouse=True)
def _chances(monkeypatch):
    """A chance for each age used here, so these tests are of the score and not of the record (tests/test_stop_chance.py)."""
    monkeypatch.setattr(stop_chance, "chance", lambda name, used, life, day: {1.27: 0.3, 0.86: 0.1, 0.2: 0.01}[used])


READ_PUBLISHED = satellite_score.published_loss   # the real one: conftest replaces it in every test


def _snapshot(value="in service", word="high", used=1.27, years=10, finding="past"):
    age = {"word": word, "says": finding, "rule": {"no data": "S3", "low": "S0", "moderate": "S5", "high": "S4"}[word]}
    status = {"not usable": [{"word": "out of service", "says": "is not usable", "rule": "S1"}],
              "unknown": [{"word": "no data", "says": "status unknown", "rule": "S2"}]}.get(value, [])
    return {"snapshot": {"version": 1, "satellites": [{"svn": "E201", "name": "GSAT0201"}], "decisions": [
        {"entity": "E201", "kind": "operating_status", "value": value, "source": "the operator's page"},
        {"entity": "E201", "kind": "risk", "value": (status or [age])[0]["word"], "evidence": json.dumps({
            "findings": status + [age] * (word != "low" or not status),   # S0 is written only when no other rule is raised
            "inputs": {"used_fraction": used, "design_life": {"years": years}}})}]}}


def _loss(share):
    return {"made": "2026-12-20T07:20:00Z", "day": "20 Dec", "base": 0.95, "by_satellite": {"GSAT0201": share}}


def _read(health=95.0, loss=_loss(1.0), unheard=None, **snapshot):
    return satellite_score.readings("Galileo", {"GSAT0201": health}, _snapshot(**snapshot), loss,
                                    {"GSAT0201": unheard} if unheard else None)["GSAT0201"]


SILENT = ("silent", "Silent, in no daily broadcast file since 1 Dec", [("IGS daily file of 22 Dec", None)])


def test_the_score_is_health_times_dependability():
    """IRNSS-1B, 25 Dec: 89.8 and 70 make 62.9. The lower of the two said 70, and hid that its orbit was off as well."""
    read = _read(89.8)
    assert (read["score"], read["health"], read["dependability"]) == (62.9, 89.8, 70.0)
    assert _read(93.1, word="moderate", used=0.86)["score"] == 83.8


@pytest.mark.parametrize("health, dependability, score", [(0, 100, 0), (100, 0, 0), (100, 100, 100), (0, 0, 0), (50, 50, 25)])
def test_the_extremes(monkeypatch, health, dependability, score):
    monkeypatch.setattr(stop_chance, "chance", lambda *_: 1 - dependability / 100)
    assert _read(float(health))["score"] == score


def test_a_part_with_no_data_is_left_out_and_never_filled_in():
    alone = _read(95.0, loss=None)
    assert (alone["score"], alone["dependability"]) == (95.0, None) and "not been published" in alone["missing"]
    # with no health there is no telling whether it works now: dependability alone is not a score
    assert (_read(None)["score"], _read(None)["dependability"]) == (None, 70.0)
    neither = _read(None, loss=None)
    assert (neither["score"], neither["health"], neither["dependability"]) == (None, None, None)


@pytest.mark.parametrize("word", ["low", "moderate", "high"])
def test_no_loss_gives_100_whatever_the_age(word):
    assert _read(word=word, loss=_loss(0.0))["dependability"] == 100.0


def test_chance_times_loss():
    assert _read(word="high")["dependability"] == 70.0
    assert _read(word="moderate", used=0.86)["dependability"] == 90.0
    assert _read(word="low", used=0.2)["dependability"] == 99.0
    assert _read(word="high", loss=_loss(0.25))["dependability"] == pytest.approx(92.5)


@pytest.mark.parametrize("word, used", [("high", 1.27), ("moderate", 0.86), ("low", 0.2)])
@pytest.mark.parametrize("more", [{"value": "unknown", "unheard": SILENT}, {"unheard": SILENT}])
def test_silent_is_beside_the_number_and_never_changes_it(more, word, used):
    """The founder, 25 Dec: "being silent is something else and should be differentiated as such"."""
    working, read = _read(word=word, used=used), _read(word=word, used=used, **more)
    assert working["status"] == "" and read["status"] == "silent" and read["says"]
    assert [read[key] for key in ("score", "health", "dependability", "why")] == [
        working[key] for key in ("score", "health", "dependability", "why")]
    assert _read(None, **more)["score"] is None


@pytest.mark.parametrize("value", ["not usable", "retired"])
@pytest.mark.parametrize("loss", [_loss(1.0), _loss(0.0), None])
def test_one_its_operator_switched_off_has_a_dependability_and_a_score_of_0(value, loss):
    """The founder, 25 Dec: "if the operator has switched it off and its not usable then its dependability score is 0 and
    it gets a zero overall score". Whatever its age, its loss, or a coverage file not read; its health stays its own."""
    read = _read(100.0, loss, value=value)
    assert (read["score"], read["health"], read["dependability"], read["missing"]) == (0.0, 100.0, 0.0, "")
    assert read["why"] == f"Its operator marks it {value}, so its dependability is 0" and read["status"] == value
    assert read["sources"] == read["status_sources"] and read["sources"][0][0] == "the operator's page"
    assert _read(None, loss, value=value)["score"] is None   # with no orbit score it has no number, as any other
    assert _read(100.0, loss, value=value, unheard=SILENT)["status"] == value   # the operator's word, not our listening


def test_a_silent_one_not_in_the_coverage_file_has_no_data_for_dependability_not_a_loss_of_0():
    read = _read(67.0, loss={**_loss(1.0), "by_satellite": {}}, value="unknown", unheard=SILENT)
    assert (read["score"], read["dependability"], read["lost"]) == (67.0, None, "")
    assert "not among the satellites counted" in read["missing"]


def test_one_no_source_says_is_in_use_has_no_score():
    read = _read(95.0, value="unknown", unheard=("no data", "No data: no source says it is in use", []))
    assert (read["score"], read["dependability"], read["status"]) == (None, None, "no data")


@pytest.mark.parametrize("says, kwargs", [
    ("No design life is held", {"word": "no data", "used": None, "years": None, "finding": "No design life is held for it."}),
    ("not been published", {"loss": None}),
    ("not among the satellites counted", {"loss": {**_loss(1.0), "by_satellite": {}}}),
    ("No design life is held", {"word": "no data", "used": None, "years": None, "finding": "No design life is held for it.",
                                "value": "unknown"}),   # what its age lacks, not what its status does
])
def test_each_missing_input_leaves_health_alone_and_says_so(says, kwargs):
    read = _read(95.0, **kwargs)
    assert (read["score"], read["dependability"]) == (95.0, None)
    assert says in read["missing"]


def test_without_the_almanac_the_score_is_health_alone():
    read = satellite_score.readings("Galileo", {"GSAT0201": 88.0}, {"snapshot": None}, _loss(1.0))["GSAT0201"]
    assert (read["score"], read["dependability"]) == (88.0, None) and "not read" in read["missing"]


def test_the_reason_is_one_plain_line():
    assert _read()["why"] == "Past its 10-year design life, 30.0% likely to leave service within 12 months, and no other satellite can cover for it"
    assert _read(100.0, _loss(0.0))["why"] == "Past its 10-year design life, 30.0% likely to leave service within 12 months, but losing it changes nothing: others cover"
    assert _read(word="low", used=0.2, loss=_loss(0.2549))["why"] == \
        "20% through its 10-year design life, 1.0% likely to leave service within 12 months, and without it a position is 25% less accurate on average"


def test_a_reading_carries_the_loss_half_of_its_reason_for_the_risk_card():
    assert _read()["lost"] == "no other satellite can cover for it"
    assert _read(100.0, _loss(0.0))["lost"] == "losing it changes nothing: others cover"
    assert _read(loss=None)["lost"] == ""


def test_the_chance_is_asked_of_the_satellites_own_constellation_on_the_snapshots_day(monkeypatch):
    asked = []
    monkeypatch.setattr(stop_chance, "chance", lambda *given: asked.append(given) or 0.1)
    snapshot = _snapshot()
    snapshot["snapshot"]["published_at"] = "2026-12-26T12:17:07Z"
    satellite_score.readings("BeiDou-3 MEO", {"GSAT0201": 90.0}, snapshot, _loss(1.0))
    satellite_score.readings("Galileo", {"GSAT0201": 90.0}, snapshot, _loss(1.0))
    assert ("Galileo", 1.27, 10, date(2026, 12, 26)) in asked and all(name in ("BeiDou", "Galileo") for name, *_ in asked)


def _card(read, score=95.0, style="bezel", **more):
    return unescape(surfaces.calm_tile("GSAT0201", score=score, slot="in step", slot_status="ok", style=style, checks=[],
                                       scored=read, **more))


def test_a_card_shows_one_number_and_opens_to_the_multiplication():
    html = _card(_read(95.0))
    assert '<span class="sat-bezel-score warn">' in html and ">66.5<" in html
    assert html.count("Health 95.0 × dependability 70.0% = 66.5") >= 2   # the number's tooltip, and the opened card
    assert "Past its 10-year design life, 30.0% likely to leave service within 12 months, and no other satellite can cover for it" in html and "Coverage file, 20 Dec" in html
    assert not re.search(r"lower of|set by|scores 0|orbit × risk", html)
    alone = _card(_read(95.0, loss=None))
    assert ">95.0<" in alone and "Health alone, 95.0: dependability has no data" in alone and "not been published" in alone


@pytest.mark.parametrize("style", ["bezel", "deadband"])
@pytest.mark.parametrize("status, more, number, sum_, tone", [
    ("Not usable", {"value": "not usable"}, "0.0", "Health 100.0 × dependability 0.0% = 0.0", "bad"),
    ("Silent", {"value": "unknown", "unheard": SILENT}, "100.0", "Health 100.0 × dependability 100.0% = 100.0", "idle")])
def test_a_status_is_said_before_the_number_and_the_number_is_never_green(style, status, more, number, sum_, tone):
    read = _read(100.0, _loss(0.0), **more)
    html = _card(read, 100.0, style)
    assert surfaces.score_tone(read) == tone
    assert f">{number}<" in html and not re.search(r'(sat-score|sat-bezel-score|sat-bezel|sat-deadband) ok"', html)
    first = f'aria-label="{status}. Score {number} of 100' if style == "bezel" else f"<span>{status}</span>"   # the ring is one image
    assert html.index(first) < html.index(sum_) and f"<span>{status}</span>" in html
    tile = surfaces.tile("GSAT0201", "", 100.0, "Healthy", "in step", "ok", scored=read)   # the Compare view
    assert "Healthy" not in tile and status in tile and '"s num ok"' not in tile and 'tile ok"' not in tile


@pytest.mark.parametrize("more", [{"value": "not usable"}, {"value": "unknown", "unheard": SILENT}])
def test_the_compare_tile_shows_no_green_tag_on_a_satellite_that_does_not_work(more):
    """25 Dec: GSAT0210 was "Not usable" in red with a green "in step" beside it. Where it is stays said, in grey."""
    def tile(read, words="in step", tone="ok"):
        return surfaces.tile("GSAT0210", "", 100.0, "Healthy", words, tone, scored=read)

    out = _read(100.0, _loss(0.0), **more)
    assert 'class="chip idle">in step' in tile(out) and 'chip ok"' not in tile(out)
    assert 'class="chip bad">off its plane' in tile(out, "off its plane", "bad")   # a fault keeps its colour
    assert 'class="chip ok">in step' in tile(_read(100.0, _loss(0.0)))


def test_the_face_gives_the_reason_when_dependability_is_the_lower_part():
    """IRNSS-1I, 20 Dec: 90 from dependability, while its next manoeuvre was the sentence. The reason is on the face; the
    manoeuvre stays in the card."""
    step = {"text": "Next east-west manoeuvre 20-21 Dec", "tone": "ok"}
    face, card = _card(_read(word="moderate", used=0.86), style="deadband", next_step=step).split('<div class="sat-detail')
    assert ">86% through its 10-year design life, 10.0% likely to leave service within 12 months, and no other satellite can cover for it.</div>" in face
    assert "Next east-west" not in face and "Next east-west" in card
    assert "Next east-west" in _card(_read(60.0), 60.0, "deadband", next_step=step).split('<div class="sat-detail')[0]


def _row(name, score, part=100):
    return {"name": name, "signal_id": name[-3:], "plane": "A", "plane_agrees": True, "u": 10 * score, "slot": "A1",
            "slot_at": 0, "node_rate": 0, "score": score, "status": "Healthy", "parts": {"plane": part, "spacing": 100},
            "checks": [("plane", "", "", 0, part), ("spacing", "", "", 0, 100)]}


def _reading(score, status=""):
    return {"score": score, "status": status, "says": status, "health": 100.0, "dependability": None, "missing": "", "why": "",
            "status_sources": [], "sources": []}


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
    assert ring(_reading(70.0)) == ["warn", "warn", "warn"]
    assert ring(_reading(95.0, "not usable")) == ring(_reading(95.0, "silent")) == ["bad", "bad", "bad"]


def test_a_slot_satellite_s_check_line_keeps_each_check_s_own_colour():
    """Its line is under the picture, not round the number. A status alone takes it over: no green on one that does not work."""
    checks = [{"key": key, "label": key, "status": "ok", "square": square, "now": "", "tip": ""}
              for key, square in (("orbit", "ok"), ("station", "drop"))]
    line = lambda read: re.findall(r'sat-check-seg (\w+)"', surfaces.calm_tile(
        "S", score=100.0, slot="in slot", slot_status="ok", checks=checks, scored=read))
    assert line(_reading(70.0)) == ["ok", "warn"]
    assert line(_reading(95.0, "silent")) == ["bad", "bad"]


@pytest.mark.parametrize("status", ["silent", "not usable"])
def test_no_picture_shows_one_that_does_not_work_as_healthy(monkeypatch, status):
    """The 3D view colours an orbit by its place, and a plane's dot by its score: both say the status instead."""
    import pandas as pd
    from ui.components.orbit_view import orbit_view_payload
    health = pd.DataFrame([{"Satellite": "GSAT0210", "Type": "MEO", "Overall Score": 100.0}])
    row = {"name": "GSAT0210", "note": "", "state": "in slot", "deviation_deg": 0.0, "slot_lon": None, "actual_lon": None, "unjudged": ("not judged", "why: x")}
    read = {"GSAT0210": _reading(95.0, status)}
    sat, = orbit_view_payload([row], None, satellite_score.in_table(health, read))["satellites"]
    assert (sat["score"], sat["band"], sat["state"], sat["status"]) == (95.0, "idle", status, "bad") and sat["said"] == status
    belts = []
    monkeypatch.setattr(surfaces, "show", belts.append)
    monkeypatch.setattr(surfaces, "picture", str)   # the drawing itself, not packed into an image
    orbit_section.render_belt([{**row, "slot_lon": 55.0, "actual_lon": 55.0}], health_df=satellite_score.in_table(health, read))
    dot = re.search(r'<circle class="sbelt-sat".*?</circle>', belts[0]).group(0)
    assert f'stroke="{palette.BAD}"' in dot and palette.OK not in dot and f"GSAT0210: {status}; in slot" in dot
    assert f'<b>Status</b> <span class="tt-v">{status}</span>' in belts[0]
    drawn = []
    monkeypatch.setattr(meo_overview, "plane_strip", lambda sats: drawn.extend(sats) or "")
    meo_overview._strip([_row("GSAT0210", 100.0)], read)
    assert (drawn[0]["tone"], drawn[0]["filled"], drawn[0]["status"], drawn[0]["score"]) == ("bad", False, status, "95.0")
    assert drawn[0]["title"].startswith(f"GSAT0210 (210), {status}, slot")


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


@pytest.mark.parametrize("without, loss", [(np.nan, 1.0), (4.0, 0.5), (2.0, 0.0), (1.9, 0.0)])
def test_the_loss_at_the_extremes(without, loss):
    """No position left without it: all of it. PDOP doubled everywhere: half, as the position error doubles. Nothing changed:
    none. A satellite that leaves a slightly lower PDOP behind (rounding, never geometry) is no gain."""
    grid = lambda satellites, *_: (np.full((2, 3), 2.0 if "a" in satellites else without), None)
    out = coverage_loss.figures({"a": 1, "b": 2}, np.array([0.0, 60.0]), np.zeros(2), [0, 1, 2], 5.0, grid)
    assert (out["by_satellite"]["a"], out["by_satellite"]["b"]) == (loss, 0.0)
    silent = coverage_loss.figures({"b": 2}, np.array([0.0, 60.0]), np.zeros(2), [0, 1, 2], 5.0, grid, silent={"a": 1})
    assert silent is None if np.isnan(without) else silent["silent"] == {"a": loss}


def test_the_loss_is_averaged_over_places_and_moments():
    """At the equator PDOP goes from 2 to 4 at one moment of two; at 60°, half the weight, the position goes at both."""
    def grid(satellites, *_):
        return np.array([[2.0, 2.0], [2.0, 2.0]] if "a" in satellites else [[4.0, 2.0], [np.nan, np.nan]]), None
    out = coverage_loss.figures({"a": 1, "b": 2}, np.array([0.0, 60.0]), np.zeros(2), [0, 1], 5.0, grid)
    assert out["by_satellite"]["a"] == pytest.approx(0.5)   # (1 × 0.25 + 0.5 × 1) / 1.5
    assert out["base"] == 1.0   # still the share of place and time with a position, whatever its accuracy


def test_the_loss_is_a_share_of_what_there_was_not_of_everything():
    """Half the places have a position; the satellite that gives it to all of them takes all of it, not half."""
    def grid(satellites, *_):
        return np.array([[2.0 if "a" in satellites else np.nan], [np.nan]]), None
    out = coverage_loss.figures({"a": 1, "b": 2}, np.zeros(2), np.zeros(2), [0], 5.0, grid)
    assert (out["base"], out["by_satellite"]) == (0.5, {"a": 1.0, "b": 0.0})


def _grid(satellites, *_):
    """Two places of equal weight: "a" and "b" give the first a position together, "c" alone the second; "d" adds nothing."""
    return np.array([[2.0 if {"a", "b"} <= set(satellites) else np.nan], [2.0 if "c" in satellites else np.nan]]), None


def test_a_satellite_keeps_its_loss_on_the_day_it_falls_silent():
    """Taken out of those in use, it is added back to ask the same question, so its number does not jump that day."""
    args = (np.zeros(2), np.zeros(2), [0], 5.0, _grid)
    working = coverage_loss.figures(dict.fromkeys("abcd"), *args)
    for name, share in (("a", 0.5), ("c", 0.5), ("d", 0.0)):
        silent = coverage_loss.figures(dict.fromkeys(sorted(set("abcd") - {name})), *args, silent={name: None})
        assert working["by_satellite"][name] == silent["silent"][name] == share
        assert name not in silent["by_satellite"]


def test_silent_satellites_leave_the_figures_of_those_in_use_as_they_were():
    args = (np.zeros(2), np.zeros(2), [0], 5.0, _grid)
    alone, beside = coverage_loss.figures(dict.fromkeys("ab"), *args), coverage_loss.figures(dict.fromkeys("ab"), *args, silent={"c": None})
    assert alone == {"base": 0.5, "by_satellite": {"a": 1.0, "b": 1.0}, "silent": {}}
    assert beside == {**alone, "silent": {"c": 0.5}}   # served 1 with it, 0.5 without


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
    return {"made": "m", "day": day.isoformat(), coverage_loss.KEY: {"base": 0.9, "by_satellite": {"a": 1.0}}, **more}


@pytest.mark.parametrize("doc", [None, _file(accuracy_loss=None), _file(accuracy_loss={"by_satellite": "broken"}),
                                 _file(accuracy_loss={"by_satellite": {"a": 2}}), _file(day="soon"), _file(days_ago=3)])
def test_a_coverage_file_without_usable_figures_gives_none(monkeypatch, doc):
    """No file, a file from before the key, a broken one, or one older than coverage-data keeps."""
    assert _published(monkeypatch, doc)[0] is None


def test_a_silent_satellites_figure_is_read_and_a_file_without_them_still_reads(monkeypatch):
    loss = {"base": 0.9, "by_satellite": {"a": 1.0}}
    assert _published(monkeypatch, _file(accuracy_loss=loss))[0]["by_satellite"] == {"a": 1.0}
    assert _published(monkeypatch, _file(accuracy_loss={**loss, "silent": {"b": 0.25}}))[0]["by_satellite"] == {"a": 1.0, "b": 0.25}
    assert _published(monkeypatch, _file(accuracy_loss={**loss, "silent": {"b": 2}}))[0] is None   # as a broken figure of one in use


def test_the_figures_are_read_once_for_both_beidou_parts(monkeypatch):
    read, asked = _published(monkeypatch, _file(days_ago=1), "BeiDou-3 MEO")
    today = datetime.now(timezone.utc).date()
    assert read["by_satellite"] == {"a": 1.0} and asked == [f"BeiDou-{today}", f"BeiDou-{today - timedelta(days=1)}"]
    assert read["file"] == f"BeiDou-{today - timedelta(days=1)}"   # the source links the file it read
    assert READ_PUBLISHED("BeiDou-3") == read and len(asked) == 2   # kept, not asked again
    _, asked = _published(monkeypatch, None)
    READ_PUBLISHED("NavIC")
    assert len(asked) == 6   # a failed read is not kept: the next page asks again (3 files each)


@pytest.mark.parametrize("broken", [{}, {"accuracy_loss": None}, {"accuracy_loss": {"by_satellite": {}}},
                                    {"accuracy_loss": {"by_satellite": {"A": "x"}}},
                                    {"day": "", "accuracy_loss": {"by_satellite": {"A": 0.5}}},
                                    {"loss": {"base": 1.0, "by_satellite": {"A": 0.9}}}])
def test_a_newest_coverage_file_with_no_loss_figures_does_not_hide_the_day_before(monkeypatch, broken):
    """Without them there would be no score, beside a good file of yesterday."""
    today, before = (nutshell_geometry.day_file("GPS", date(2026, 12, day)) for day in (25, 24))
    files = {today: {"day": "2026-12-25", **broken},
             before: {"day": "2026-12-24", "made": "m", "accuracy_loss": {"base": 1.0, "by_satellite": {"A": 0.5}}}}
    monkeypatch.setattr(nutshell_geometry, "read", files.get)
    satellite_score._loss.clear()
    assert satellite_score._loss("GPS", date(2026, 12, 25))["day"] == "24 Dec"
    del files[before]
    satellite_score._loss.clear()
    with pytest.raises(LookupError):
        satellite_score._loss("GPS", date(2026, 12, 25))


def test_a_new_satellite_is_never_said_to_be_0_percent_likely_to_leave_service():
    assert satellite_score._likely(0.00048, 1).startswith("less than 0.1% likely")
    assert satellite_score._likely(0.0006, 1).startswith("0.1% likely")


def test_a_tile_s_word_is_for_its_health_today_and_its_number_for_its_score():
    """IRNSS-1B, 26 Dec: health 89.8 and score 71.7. The tile in Compare said "Fair" where every count says healthy."""
    from ui import surfaces
    read = {"score": 71.7, "health": 89.8, "dependability": 79.8, "status": "", "says": "", "missing": ""}
    html = surfaces.tile("IRNSS-1B", score=89.8, slot="in slot", slot_status="ok", scored=read)
    assert '<div class="s num warn">71.7</div>' in html and surfaces.chip("Healthy", "ok") in html and "Fair" not in html
    low = surfaces.tile("X", score=72.0, slot="in slot", slot_status="ok", scored={**read, "health": 72.0, "score": 57.5})
    assert surfaces.chip("Fair", "warn") in low
