"""One state and one word for one satellite, wherever a page says it, on every file of one saved day (tests/real_day.py)."""
import re
from html import unescape

import pytest

from ui import almanac_status, data, home_data, nutshell_health, orbit_age, palette, scores, surfaces, three_measures
from ui.components import world_view


@pytest.fixture
def day(real_day):
    with real_day.at():
        data.refresh()
        yield


def _words(html):
    return " ".join(unescape(re.sub(r"<[^>]+>", " ", html)).split())


def test_silent_is_said_only_of_the_satellites_counted_silent(day):
    """25 Dec: IRNSS-1G, IRNSS-1D, GSAT0210 and GSAT0204 read "Health flag: silent" under a status of no data or not usable."""
    unheard = 0
    for name in data.SATELLITES:
        measured = scores.summary(name)
        checks = three_measures.tile_checks(measured)
        for sat in measured["sats"]:
            said = {check["key"]: check["now"] for check in checks[sat["name"]]}
            assert ("silent" in said["flag"]) is almanac_status.is_silent(sat), sat["name"]
            assert (said["clock"] == "no navigation message") is almanac_status.is_silent(sat), sat["name"]
            unheard += said["flag"] == "not in the broadcast file"
    assert unheard > 5


def test_a_test_satellites_card_says_exactly_where_it_still_counts(day):
    """25 Dec: "outside the constellation's score" on three that the orbit check counts, one of them in the station check too."""
    seen = {}
    for name in ("BeiDou-3", "BeiDou-3 MEO"):
        measured = scores.summary(name)
        for sat in measured["sats"]:
            if not sat["test"]:
                continue
            assert almanac_status.counts_in_service(sat) is None
            said = (sat["silent_says"] or sat["no_data_says"]).split("A test satellite: ")[1]
            counts = [check for check in ("orbit", "station", "clock_steady", "care") if sat[check] is not None]
            assert said == "left out of the share in service, but still counted in " + " and ".join(f"the {c} check" for c in counts)
            seen[sat["name"]] = counts
    assert seen == {"BeiDou-3S IGSO-2S": ["orbit", "station"], "BeiDou-3S M1S": ["orbit"], "BeiDou-3S M2S": ["orbit"]}


def test_a_finding_names_its_part_and_only_the_clocks_heard(day):
    finding = {name: nutshell_health.title(scores.summary(name), home_data.slots_to_confirm(name)) for name in data.SATELLITES}
    assert finding["BeiDou-3"].startswith("BeiDou-3's IGSO and GEO part scores ")
    assert finding["BeiDou-3 MEO"].startswith("BeiDou-3's MEO part scores ") and finding["NavIC"].startswith("NavIC scores ")
    assert "the clocks of the 4 we can hear are within limits" in finding["NavIC"]
    assert "its clocks are within limits" in finding["GPS"]   # all 32 heard


def test_home_says_slot_to_confirm_as_the_constellations_own_page_does_and_names_one_or_two(day):
    from views import home
    for name, expected in (("NavIC", "NVS-01"), ("QZSS", "QZS-1R")):
        measured = scores.summary(name)
        for sat in measured["sats"]:   # as home_data.slots_to_confirm says it; the saved day's history is too short to
            sat["confirm"] = expected in sat["name"] and sat["state"] == palette.SLOT_OFF
        said = _words(home._counted(measured, home._split(measured)))
        assert f"1 slot to confirm ({expected})" in said and not re.search(rf"off its slot \([^)]*{expected}", said)
    assert "not usable, by its operator (QZS-7)" in said   # the other of the two its last sentence names


ISRO = {"source_name": "ISRO, Satellites launched so far (list of 10 Apr 2026)", "source_link": "https://www.isro.gov.in/list.pdf",
        "what": "Operational for Messaging service/Disaster Alerts"}


def test_a_satellite_on_isros_list_is_not_said_to_have_no_source(day):
    measured = scores.summary("NavIC")
    assert measured["operating"]["IRNSS-1C"]["declared"]["source_name"] == ISRO["source_name"]
    assert measured["operating"]["IRNSS-1G"]["declared"]["what"].startswith("Operational for Messaging service")
    card = surfaces.calm_tile("IRNSS-1C", score=35.0, slot="in slot", slot_status="ok", notice_place={"say": "We read no notices from ISRO."},
                              operating={"value": "unknown", "why": None, "source": None, "declared": ISRO})
    said = _words(card)
    assert "the operator gave no status we hold" not in said and "No source we read reports on it today" not in said
    assert f"no status for today; {ISRO['source_name']} says: {ISRO['what']}" in said and f'href="{ISRO["source_link"]}"' in card


def test_one_set_aside_with_no_status_says_no_data_on_its_face():
    face = lambda **more: surfaces.calm_tile("IRNSS-1G", slot="left its slot", slot_status="bad", **more).split("sat-detail")[0]
    assert "No data" in face(operating={"value": "unknown"})
    assert "No data" not in face(operating={"value": "not usable"})
    assert "No data" not in face(operating={"value": "unknown"}, unscored="new, not scored yet")


def test_an_orbit_measured_from_a_stale_record_says_when_and_is_never_green(day):
    """25 Dec: COSMOS 2460, its orbit record 94 days old, read "Orbit normal · 100.0" in green and "Orbit kept: kept"."""
    card = surfaces.calm_tile("COSMOS 2460", score=100.0, slot="in step", slot_status="ok", style="bezel",
                              age_html='<span class="sat-age bad">orbit 94.3 days old</span>')
    answer = card.split("calm-src")[0].rsplit("calm-value", 1)[-1]
    assert "normal when last measured · 100.0" in _words(card) and "ok" not in re.findall(r"[\w-]+", answer)
    stale = orbit_age.stale("Galileo", data.load("Galileo"))
    assert stale == {"GSAT0204": "3.2 days old"}
    checks = {c["key"]: c for c in three_measures.tile_checks(scores.summary("Galileo"), stale)["GSAT0204"]}
    assert (checks["orbit"]["now"], checks["orbit"]["status"]) == ("kept when last measured", "idle")
    assert "orbit record 3.2 days old" in checks["orbit"]["tip"]


@pytest.mark.parametrize("status, words", [("bad", "94.3 days, so the place shown is projected from it"), ("ok", "94.3 days")])
def test_the_world_map_says_a_place_from_a_stale_record_is_projected(status, words):
    assert world_view._age_words({"age": {"age_days": 94.3, "status": status}}) == words


def test_a_slot_to_confirm_is_never_also_called_off_its_slot(day):
    """Its tile's checks, Home's squares and the flat picture say the one word (the review of 25 Dec found them and Compare saying both)."""
    from ui.figures import slot_belt
    from views import home
    measured = scores.summary("NavIC")
    off = {sat["name"] for sat in measured["sats"] if sat["name"] == "NVS-01" and sat["state"] == palette.SLOT_OFF}
    assert off, "the saved day has NVS-01 off its slot"
    station = {c["key"]: c for c in three_measures.tile_checks(measured, confirm=off)["NVS-01"]}["station"]
    assert "slot to confirm" in station["tip"] and "off its slot" not in station["tip"]
    for sat in measured["sats"]:
        sat["confirm"] = sat["name"] in off
    heat = _words(re.sub(r'aria-label="([^"]*)"', r"> \1 <", home._heat(measured, 0)))
    assert "slot to confirm: kept steadily off the slot in our table" in heat
    row = {"name": "NVS-01", "state": palette.SLOT_OFF, "deviation_deg": 1.5, "note": "", "confirm": True}
    dot = slot_belt._dot(row, 0, 0)
    assert "slot to confirm" in dot and "off its slot" not in dot


def test_compare_says_slot_to_confirm_too(day, monkeypatch):
    from test_score_inputs import compare
    monkeypatch.setattr(home_data, "slots_to_confirm", lambda name, params=None: {"NVS-01"} if name == "NavIC" else set())
    grid = next(body for body in compare({"NavIC": ["NVS-01", "IRNSS-1B"]}) if "tiles cmp" in body)
    assert "slot to confirm" in grid and "off its slot" not in grid
