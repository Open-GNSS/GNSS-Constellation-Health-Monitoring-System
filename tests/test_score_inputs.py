"""A score is made from every input it needs, or not at all. 25 Dec 2026: a process that had never read the operating
status scored Galileo 100 in place of 84, NavIC 83 in place of 48; without the orbits, GPS 91 in place of 94."""
from html import unescape
import re

import pytest
from streamlit.testing.v1 import AppTest

from analysis.broadcast_orbit import NOT_IN_FILE
from data import broadcast_live, celestrak
from real_day import SOURCES
from scripts import almanac_scores
from test_home import NAME, rows
from ui import data, scores, systems

PARTS = [part for parts in systems.SYSTEMS.values() for part in parts]
COPIES = ("operating status", "operating status, copy on GitHub")
NO_STATUS = "both copies of the operating status"
COVERAGE = "the coverage worked out each day"   # one of scores.OWN_INPUTS
LIVE = "live broadcast files"   # not in SOURCES: that day's copy is kept on disk, as on the server


def scored():
    """{part: what the pages read of it, or what is missing}, from what this process has read."""
    data.refresh()
    out = {}
    for part in PARTS:
        try:
            read = scores.summary(part)
        except scores.MissingInput as error:
            out[part] = str(error)
            continue
        out[part] = {**{key: read[key] for key in ("score", "kept_score", "healthy", "total", "silent", "unknown", "usable",
                                                   "score_parts")},
                     "sats": [(sat["name"], sat["score"], sat["orbit_score"], sat["ok"], sat["operating_status"])
                              for sat in read["sats"]]}
    return out


RIGHT = {}   # what each part reads when every source answers, kept for the tests after the first


@pytest.mark.parametrize("source", [None, *SOURCES, LIVE, NO_STATUS])
def test_a_source_never_read_gives_the_right_scores_or_no_data(real_day, source):
    """Each source in turn does not answer, in a process that has read nothing. A new address a score comes to read is
    refused here once tests/real_day.py saves it, and fails the last line until then."""
    with real_day.at():
        if not RIGHT:
            RIGHT.update(scored())
            real_day.restart()
        if source == LIVE:
            broadcast_live.SAVED.unlink()
        real_day.refused = {*COPIES} if source == NO_STATUS else {source} - {None, LIVE}
        read = scored()
    assert all(isinstance(part, dict) and part["score"] is not None for part in RIGHT.values())
    wrong = {part for part in PARTS if isinstance(read[part], dict) and read[part] != RIGHT[part]}
    assert not wrong
    assert not real_day.unknown


def without_live(real_day):
    """A new process, and BKG's live files not read."""
    real_day.restart()
    broadcast_live.SAVED.unlink()
    data.refresh()


def test_no_live_broadcast_and_an_old_daily_file_is_no_score(real_day, monkeypatch):
    """28 Dec 2026: with the daily file 6 days old, one run without BKG's live files would have stored NavIC at 53 in place
    of 27, its four silent satellites taken for working ones. QZSS has none missing from that file, and one that fell
    silent since would be scored as working too."""
    with real_day.at():
        data.refresh()
        right = {name: scores.work_out(name)["score"] for name in ("NavIC", "QZSS")}
        without_live(real_day)
        assert {name: scores.work_out(name)["score"] for name in right} == right   # a new daily file says it alone
        monkeypatch.setattr(data, "DAILY_OLDEST_DAYS", 0)
        for name in right:
            with pytest.raises(scores.MissingInput, match="which satellites are silent") as error:
                scores.work_out(name)
            assert not error.value.every


def test_an_old_daily_file_is_enough_where_the_live_files_heard_every_other_satellite(real_day, monkeypatch):
    """One of BKG's four files not read: it calls none newly silent, and the silences known stand (data/broadcast_live.py)."""
    monkeypatch.setattr(data, "DAILY_OLDEST_DAYS", 0)
    with real_day.at():
        data.refresh()
        right, live = scores.work_out("NavIC")["score"], broadcast_live.statuses()
        monkeypatch.setattr(broadcast_live, "statuses", lambda: {**live, "judged": []})
        assert scores.work_out("NavIC")["score"] == right
        heard = {signal_id: row for signal_id, row in live["statuses"].items() if signal_id != "I10"}
        monkeypatch.setattr(broadcast_live, "statuses", lambda: {**live, "judged": [], "statuses": heard})
        with pytest.raises(scores.MissingInput, match="which satellites are silent"):
            scores.work_out("NavIC")


def test_a_satellite_with_no_signal_id_yet_does_not_hold_back_its_constellation(real_day, monkeypatch):
    """NVS-03 was followed without one from 6 to 30 Nov 2026: no broadcast file can name it, so none says it is silent."""
    with real_day.at():
        data.refresh()
        gap = data._published_gap()
        rows = [{**row, "signal_id": None, "health": None, "note": NOT_IN_FILE} if row["satellite"] == "NVS-03" else row
                for row in gap["satellites"]]
        monkeypatch.setattr(data, "_published_gap", lambda: {**gap, "satellites": rows})
        assert scores.work_out("NavIC")["score"] is not None


def test_a_constellation_without_its_own_file_is_no_data_alone(monkeypatch):
    """The coverage file is one for each constellation: without NavIC's, the other five keep their scores."""
    def cards():
        page = AppTest.from_file("views/home.py", default_timeout=60).run()
        assert not page.exception
        return {NAME.search(card).group(1): card for card in map(unescape, rows(page))}

    before = cards()
    monkeypatch.setitem(scores.INPUTS, COVERAGE, lambda name: name != "NavIC")
    after = cards()
    assert "Score " in before["NavIC"] and "Score " not in after["NavIC"]
    assert "No data. Not read yet: the coverage worked out each day." in after["NavIC"]
    assert {name: card for name, card in after.items() if name != "NavIC"} == {
        name: card for name, card in before.items() if name != "NavIC"}


def test_an_orbit_copy_without_a_constellation_gives_it_no_score_and_leaves_the_others(real_day):
    """The gate once asked for any orbit at all: NavIC would have been scored from its older history."""
    with real_day.at():
        data.refresh()
        for norad in data.SATELLITES["NavIC"].values():
            celestrak.state["rows"].pop(norad, None)
        with pytest.raises(scores.MissingInput, match="the satellites' orbits"):
            scores.summary("NavIC")
        assert scores.summary("GPS")["score"] is not None


def compare(picks):
    """What the Overview's Compare view writes for {constellation: [satellite, ...]}."""
    page = AppTest.from_file("views/overview.py", default_timeout=600)
    for key, value in {"compare": True, "compare_picks": picks, "window_shown": 90, "params": {}}.items():
        page.session_state[key] = value
    assert not page.run().exception
    return [unescape(part.proto.body) for part in page.get("html")]


def test_compare_shows_the_score_each_satellites_own_page_shows(real_day):
    """25 Dec: Compare drew the orbit score alone, so GSAT0210, not usable, read 100 and "Healthy" in green."""
    with real_day.at():
        data.refresh()
        shown = {part: scores.summary(part)["readings"] for part in ("NavIC", "Galileo")}
        picks = {"NavIC": ["IRNSS-1B", "IRNSS-1C"], "Galileo": ["GSAT0210", "GSAT0101"]}

        grid = next(body for body in compare(picks) if "tiles cmp" in body)
        tiles = dict(re.findall(r'<div class="n">(\S+).*?</div><div class="s [^"]*">([^<]+)<', grid))
        assert tiles == {name: f"{shown[part][name]['score']:.1f}" for part, names in picks.items() for name in names}
        assert all(f'<div class="s num {tone}">' in tile and "Healthy" not in tile and word in tile for name, word, tone in
                   (("IRNSS-1C", "Silent", "idle"), ("GSAT0210", "Not usable", "bad")) for tile in grid.split('<div class="tile ') if f">{name}" in tile)
        assert tiles["GSAT0210"] == "0.0" and grid.count('<div class="s num idle">') == 1
        real_day.restart()
        real_day.refused = {*COPIES}
        refused = compare(picks)
    assert not any("tiles cmp" in body for body in refused)
    assert any("Not read yet: the satellites' operating status" in body for body in refused)


def test_compare_keeps_the_others_when_one_constellation_lacks_its_own_file(real_day, monkeypatch):
    with real_day.at():
        data.refresh()
        own = COVERAGE
        monkeypatch.setitem(scores.INPUTS, own, lambda name, read=scores.INPUTS[own]: name != "NavIC" and read(name))
        page = compare({"NavIC": ["IRNSS-1B"], "Galileo": ["GSAT0101"]})
    grid = next(body for body in page if "tiles cmp" in body)
    assert "GSAT0101" in grid and "IRNSS-1B" not in grid
    assert any("NavIC: Not read yet: the coverage worked out each day." in body for body in page)


def test_the_scores_job_goes_on_without_the_file_of_one_constellation(monkeypatch):
    """That one keeps its last stored score; the others are scored."""
    monkeypatch.setattr(almanac_scores.time, "sleep", lambda _: None)
    monkeypatch.setitem(scores.INPUTS, COVERAGE, lambda name: name != "NavIC")
    almanac_scores.read_inputs()   # it does not stop the job
    with pytest.raises(scores.MissingInput) as error:
        scores.work_out("NavIC")
    assert not error.value.every and scores.missing("Galileo") == []


def test_a_try_again_asks_for_the_orbits_again(real_day, monkeypatch):
    """27 Dec 2026, 10:16 UTC: one failed read of the orbits, and no score was stored. The two tries after it, 20 and 60
    seconds later, asked nobody: after a failed look the orbits wait a minute (data/celestrak.py LOOK_AGAIN)."""
    real_day.refused, waits = {"orbits"}, []
    monkeypatch.setattr(almanac_scores.time, "sleep", lambda seconds: (waits.append(seconds), real_day.refused.clear()))
    with real_day.at():
        almanac_scores.read_inputs()   # it does not stop the job
    assert waits == [20] and real_day.asked["orbits"] == 2
