"""The 3D orbit view: true orbit planes from the history elements, plain numbers for the page, and a page safe to embed."""
import json
from collections import Counter
from datetime import datetime
import math

import numpy as np
import pandas as pd
import pytest

from analysis.history_run import load_orbit_history_as_dataframes
from config.config import BEIDOU3_SATS, GENERATIONS
from evidence.registry_settings import REGISTRY_CATALOGUE_FILE
from evidence.registry_tables import generation_satellites
from reviewed_registry import read_reviewed
from ui import almanac_status, data, palette, satellite_score, scores
from data import celestrak
from data.celestrak import as_history_row
from test_celestrak import IRNSS_1B
from ui.components.orbit_view import hover_cards, orbit_view_html, orbit_view_payload, scored_elsewhere
from ui.data import GENERATION, SATELLITES
from ui.figures.constellation_3d import BELT_RADIUS
from ui.figures.fleet import fleet_rows, orbit_words, plane_letters
from ui.figures.orbits_3d import EARTH_KM, LAND_FILE, ORBIT_POINTS, latest_elements, orbit_points, position_at
from ui.figures.slot_belt import slot_belt
from ui.figures.slot_rows import slot_rows
from ui.pages_data import load_master_map_data

HOSTILE = "</script><script>alert(1)</script>"


@pytest.fixture(scope="module")
def history():
    return pd.concat(load_orbit_history_as_dataframes("beidou3", BEIDOU3_SATS), ignore_index=True)


@pytest.fixture(scope="module")
def beidou(history):
    return latest_elements(history)


def normal(el):
    loop = orbit_points(el)
    n = np.cross(loop[:, 0], loop[:, 45])
    return n / np.linalg.norm(n)


def node_deg(el):
    """Direction of the ascending node in the equator plane, worked out from the drawn orbit."""
    n = normal(el)
    return math.degrees(math.atan2(n[0], -n[1])) % 360


def test_beidou3_igso_orbits_lie_in_three_planes_with_nodes_120_degrees_apart(beidou):
    names = ["BeiDou-3 I1", "BeiDou-3 I2", "BeiDou-3 I3"]
    nodes = sorted(node_deg(beidou[n]) for n in names)
    gaps = [nodes[1] - nodes[0], nodes[2] - nodes[1], 360 - nodes[2] + nodes[0]]
    assert all(abs(gap - 120) < 10 for gap in gaps), gaps
    for first, second in [(0, 1), (1, 2), (0, 2)]:   # distinct planes: normals far apart
        angle = math.degrees(math.acos(np.dot(normal(beidou[names[first]]), normal(beidou[names[second]]))))
        assert angle > 60


def test_a_geo_orbit_lies_in_the_equator_plane_at_geostationary_height(beidou):
    el = beidou["BeiDou-3 G4"]
    loop = orbit_points(el)
    assert np.abs(loop[2]).max() < 0.3   # within a few degrees of the equator
    assert np.allclose(np.linalg.norm(loop, axis=0), 6.61, atol=0.05)
    here = position_at(el, el["epoch"])
    assert abs(np.linalg.norm(here) - 6.61) < 0.05 and abs(here[2]) < 0.3


def test_the_payload_has_one_entry_per_row_with_its_loop_position_slot_and_card(history):
    rows = slot_rows([{"Satellite": "BeiDou-3 G4", "Designated Lon (°)": 140.0, "Current Mean Lon (°)": 142.0,
                       "Lon Slot Deviation (°)": 2.0, "Lon Deviation Score": 50.0},
                      {"Satellite": "NO-ELEMENTS", "Designated Lon (°)": 10.0}])
    scene = orbit_view_payload(rows, history, None)
    geo, missing = scene["satellites"]
    assert len(geo["loop"]) == ORBIT_POINTS and all(len(p) == 3 for p in geo["loop"])
    assert abs(math.hypot(*geo["at"]) - 6.61) < 0.05
    assert geo["slot_at"][2] == 0 and abs(math.hypot(*geo["slot_at"]) - BELT_RADIUS) < 0.01
    assert geo["state"] == palette.SLOT_OFF and geo["slot"] == "off its slot, 2.00°" and geo["name"] == "BeiDou-3 G4"
    assert missing["loop"] is None and missing["at"] is None and missing["slot_at"] is not None
    assert scene["land"] and all(abs(math.hypot(*p) - 1) < 0.01 for p in scene["land"])


def test_a_satellite_judged_by_plane_with_no_slot_of_its_own_says_so_in_the_key_and_on_its_card(history):
    """23 Dec: we know where it is, so "position not known" was untrue; a longitude slot's own words stay."""
    row = {"name": "BeiDou-3 G4", "slot_lon": None, "actual_lon": None, "note": "", "state": palette.SLOT_UNKNOWN, "deviation_deg": None}
    by_plane = {**row, "unjudged": ("no slot to check against", "no slot to check against: slot A2A not listed")}
    drawn = orbit_view_payload([by_plane], history, None)["satellites"][0]
    assert drawn["state"] == drawn["slot"] == "no slot to check against"   # the key and the card's chip
    assert drawn["note"] == "slot A2A not listed" and drawn["status"] == "idle"
    by_longitude = orbit_view_payload([row], history, None)["satellites"][0]
    assert by_longitude["state"] == by_longitude["slot"] == palette.SLOT_UNKNOWN and by_longitude["note"] == ""


def test_the_page_gets_earths_turn_so_it_can_say_which_longitude_faces_the_viewer(history):
    rows = slot_rows([{"Satellite": "BeiDou-3 G4", "Designated Lon (°)": 140.0}])
    scene = orbit_view_payload(rows, history, None)
    x, y, _ = scene["satellites"][0]["slot_at"]
    assert (math.degrees(math.atan2(y, x)) - scene["turn"]) % 360 == pytest.approx(140.0, abs=0.01)
    assert scene["earth_km"] == EARTH_KM


def meo_row(norad):
    """A CelesTrak row for a MEO satellite in BeiDou-3's plane A."""
    return as_history_row({**IRNSS_1B, "NORAD_CAT_ID": norad, "MEAN_MOTION": 1.862, "INCLINATION": 54.2,
                           "RA_OF_ASC_NODE": 298.0})


def test_the_payload_holds_both_parts_with_plane_and_slot_words(history, reviewed_registry):
    rows = slot_rows([{"Satellite": "BeiDou-3 G4", "Designated Lon (°)": 140.0},
                      {"Satellite": "BeiDou-3 I1", "Designated Lon (°)": 111.0}])
    fleet = fleet_rows(generation_satellites(*GENERATIONS["BeiDou-3"]),
                       {**load_master_map_data(), "catalogue": read_reviewed(REGISTRY_CATALOGUE_FILE)})
    # CelesTrak lists G4 and M7 (43107); it leaves out the tracked I1 (44204) and M3-S (41315)
    live = {"rows": {43107: [meo_row(43107)], 41315: [meo_row(41315)]}, "listed": {56564, 43107}}
    payload = orbit_view_payload(rows, history, None, fleet, live, {"BeiDou-3 G4"}, scored_elsewhere("BeiDou-3"))
    sats = {s["name"]: s for s in payload["satellites"]}

    assert list(sats) == ["BeiDou-3 G4", "BeiDou-3 I1", "BeiDou-3 M7"]   # M3-S is on neither page: not drawn, not counted
    g4, i1, m7 = sats.values()
    assert g4["tracked"] and g4["service"] and g4["group"] == "GEO" and g4["note"] == ""
    assert i1["tracked"] and not i1["service"] and i1["note"] == "not listed by CelesTrak"   # hidden under In service
    assert m7["orbit"] == "MEO · plane A, slot A-4" and m7["group"] == "Plane A" and len(m7["loop"]) == ORBIT_POINTS
    assert not m7["tracked"] and not m7["service"] and m7["score"] is None   # the page above counts it on the MEO page
    assert m7["slot"] == m7["state"] == "scored on the MEO page"
    assert m7["note"] == "" and m7["where"] == [] and m7["slot_at"] is None
    assert payload["notes"] == {"service": "", "all": f"Orbits known for 3 of {2 + len(SATELLITES['BeiDou-3 MEO'])}."}


def test_two_satellites_with_one_name_keep_their_own_orbit_and_plane():
    fleet = [{"norad": 58654, "name": "Beidou-3 M28", "group": "Plane B", "orbit": "MEO · plane B"},
             {"norad": 61187, "name": "Beidou-3 M28", "group": "Plane A", "orbit": "MEO · plane A"}]
    live = {"rows": {58654: [as_history_row({**IRNSS_1B, "NORAD_CAT_ID": 58654, "MEAN_MOTION": 1.862, "RA_OF_ASC_NODE": 58.0})],
                     61187: [meo_row(61187)]}, "listed": {58654, 61187}}
    b, a = orbit_view_payload([], None, None, fleet, live, elsewhere={"Beidou-3 M28": "scored on the MEO page"})["satellites"]

    assert (b["group"], a["group"]) == ("Plane B", "Plane A") and b["loop"] != a["loop"]


def test_in_service_shows_exactly_the_satellites_the_page_counts_in_service_on_every_page(real_day):
    """25 Dec: it showed those CelesTrak lists: on NavIC three silent ones and not a fourth, on BeiDou-3 not IGSO-6 and
    IGSO-7, both in service. All shows each of the page's satellites once, so its groups add up to the page's own count."""
    with real_day.at():
        data.refresh()
        for name in data.SATELLITES:
            result, measured = data.load(name), scores.summary(name)
            rows = ([{"name": s["name"], "slot_lon": None, "actual_lon": None, "note": "", "state": s["state"], "deviation_deg": None}
                     for s in measured["sats"]])
            fleet = fleet_rows(GENERATION[name], load_master_map_data())
            drawn = orbit_view_payload(rows, result["history"], satellite_score.in_table(result["health"], measured["readings"]),
                                       fleet, celestrak.state, almanac_status.names_in_service(measured["sats"]), scored_elsewhere(name))["satellites"]
            assert sum(s["service"] for s in drawn) == measured["usable"][0], name
            says = {s["name"]: measured["readings"][s["name"]]["status"] for s in measured["sats"]}
            assert not any(s["service"] and says[s["name"]] for s in drawn if s["tracked"]), name   # none silent, not usable or with no data
            assert all(s["state"] == says[s["name"]] for s in drawn if s["tracked"] and says[s["name"]]), name
        parts = [scores.summary(part) for part in ("BeiDou-3", "BeiDou-3 MEO")]
        rows = [{"name": s["name"], "slot_lon": None, "actual_lon": None, "note": "", "state": s["state"], "deviation_deg": None}
                for s in parts[0]["sats"]]
        health = satellite_score.in_table(data.load("BeiDou-3")["health"], parts[0]["readings"])
        groups = Counter(s["group"] for s in orbit_view_payload(
            rows, None, health, fleet_rows(GENERATION["BeiDou-3"], load_master_map_data()), celestrak.state, (),
            scored_elsewhere("BeiDou-3"))["satellites"])
        assert sum(groups.values()) == sum(len(part["sats"]) for part in parts) == 38 and groups["GEO"] + groups["IGSO"] == 10


@pytest.mark.parametrize("status, broadcast, group, test, counted", [
    ("in service", "ok", "GEO", False, True), ("in service", "silent", "GEO", False, False),
    ("not usable", "bad", "GEO", False, False), ("unknown", "silent", "GEO", False, False), ("unknown", None, "GEO", False, False),
    ("testing", "ok", "GEO", False, False), ("spare", "ok", "GEO", False, False), ("retired", "ok", "GEO", False, False),
    ("in service", "ok", "set aside", False, False), ("in service", "ok", "GEO", True, False)])
def test_every_status_is_in_the_3d_views_in_service_only_when_the_page_counts_it(status, broadcast, group, test, counted):
    sat = {"name": "S", "operating_status": status, "broadcast": broadcast, "group": group, "test": test}
    row = {"name": "S", "slot_lon": None, "actual_lon": None, "note": "", "state": palette.SLOT_IN, "deviation_deg": None}
    drawn, = orbit_view_payload([row], None, None, in_service=almanac_status.names_in_service([sat]))["satellites"]
    assert drawn["service"] is counted


def test_one_with_a_slot_to_confirm_or_no_data_is_said_so_as_in_the_flat_view_and_on_its_card():
    row = {"name": "NVS-01", "slot_lon": 129.5, "actual_lon": 127.5, "note": "", "state": palette.SLOT_OFF, "deviation_deg": 2.0,
           "confirm": True}
    drawn, = orbit_view_payload([row], None, None)["satellites"]
    assert drawn["state"] == drawn["slot"] == "slot to confirm" and drawn["status"] == "idle"   # not amber "off its slot"
    health = pd.DataFrame([{"Satellite": "BeiDou-3S IGSO-2S", "Type": "IGSO", "Overall Score": None, "Status": "no data"}])
    row = {**row, "name": "BeiDou-3S IGSO-2S", "state": palette.SLOT_IN, "confirm": False}
    drawn, = orbit_view_payload([row], None, health)["satellites"]
    assert (drawn["state"], drawn["said"], drawn["slot"], drawn["status"], drawn["group"]) == ("no data", "no data", "in slot", "idle", "IGSO")
    dot = slot_belt([{**row, "actual_lon": 129.5, "status": "no data"}]).split('class="sbelt-sat"')[1].split("</circle>")[0]
    assert f'stroke="{palette.IDLE}"' in dot and palette.OK not in dot


def test_plane_words_come_from_the_registry():
    registry = [{"plane": "1", "slot": "A-4"}, {"plane": "1", "slot": ""}, {"plane": "G", "slot": "140E"},
                {"plane": "", "slot": ""}]
    letters = plane_letters(registry)
    assert [orbit_words(row, letters) for row in registry] == ["MEO · plane A, slot A-4", "MEO · plane A",
                                                                "GEO · slot 140E", ""]


def test_hover_cards_say_the_state_in_words_and_band_the_score():
    rows = slot_rows([{"Satellite": "A", "Designated Lon (°)": 10.0, "Current Mean Lon (°)": 12.0,
                       "Lon Slot Deviation (°)": 2.0, "Lon Deviation Score": 50.0}],
                     [{"name": "B", "slot_lon": 20.0, "actual_lon": None, "note": "set aside, graveyard orbit"}])
    health = pd.DataFrame([{"Satellite": "A", "Type": "GEO", "Overall Score": 65.0}])
    a, b = hover_cards(rows, health)
    assert a == {"name": "A", "orbit": "GEO", "slot": "off its slot, 2.00°", "status": "warn", "score": 65.0, "band": "warn",
                 "where": [("Slot", "10° E"), ("Mean longitude", "12° E, 2.00° east of its slot")]}
    assert b["where"] == [("Slot", "20° E")]   # where it is now is not known: not said
    assert b["orbit"] == "set aside, graveyard orbit" and b["score"] is None and b["status"] == "bad"


def test_names_stay_out_of_the_markup_and_nothing_is_fetched():
    rows = slot_rows([{"Satellite": HOSTILE, "Designated Lon (°)": 10.0}])
    page = orbit_view_html(rows, None, None)
    assert HOSTILE not in page and "\\u003c/script\\u003e" in page
    assert "<script src" not in page and "__DATA__" not in page and "__ROOT__" not in page


def test_the_land_file_is_small_and_names_its_source():
    land = json.loads(LAND_FILE.read_text())
    assert "Natural Earth" in land["source"] and LAND_FILE.stat().st_size < 60_000


def test_an_igso_slot_is_its_daily_figure_eight_centred_on_the_slot():
    from ui.figures.orbits_3d import orbit_scene, slot_path
    igso = {"epoch": datetime(2026, 11, 1), "n_rev_day": 1.0027, "e": 0.002, "i": 29.0, "raan": 80.0, "argp": 180.0,
            "m": 0.0}
    path = slot_path(igso, 55.0, turn_deg=0.0)
    lat = np.degrees(np.arctan2(path[2], np.hypot(path[0], path[1])))
    lon = np.degrees(np.arctan2(path[1], path[0]))
    assert 28.5 < lat.max() < 29.5 and -29.5 < lat.min() < -28.5      # up and down by its tilt
    assert abs(np.mean(lon) - 55.0) < 0.5 and 6 < np.ptp(lon) < 9       # about ±3.7° wide at 29° tilt, on 55°E

    geo = {**igso, "i": 2.0}
    rows = [{"name": "I", "slot_lon": 55.0, "state": "in slot"}, {"name": "G", "slot_lon": 83.0, "state": "in slot"}]
    scene = orbit_scene(rows, {"I": igso, "G": geo})
    assert scene["satellites"][0]["slot_path"] is not None and scene["satellites"][1]["slot_path"] is None


def test_when_the_page_counts_every_satellite_in_service_the_switch_is_not_shown_and_the_note_says_so():
    """25 Dec: "All 32 are in service" stood on Galileo's page beside "its operator marks 5 of 32 not usable": the view
    then took CelesTrak's listing for it. It is now said only when the page's own count is every one of them."""
    page = orbit_view_html([], None, None)

    assert "if (SATS.length && SATS.every(s => s.service))" in page and "All ${SATS.length} satellites are in service" in page
    assert '$("mode").hidden = true' in page and ".seg[hidden] { display: none; }" in page   # a choice that changes nothing


def test_a_satellite_judged_by_plane_says_step_and_plane_never_slot_and_one_outside_the_count_says_so(history):
    """Grok review, 29 Dec: the GPS tiles said "in step" and "off its plane" where the 3D card said "in slot"."""
    names = ["BeiDou-3 G1", "BeiDou-3 G2", "BeiDou-3 G3"]
    words = [(palette.SLOT_IN, "in step", None), (palette.SLOT_OFF, "off its plane, 1.2°", 1.2), (palette.SLOT_OFF, "out of step, 4.0°", 4.0)]
    rows = [{"name": name, "slot_lon": None, "actual_lon": None, "note": "", "state": state, "words": said, "deviation_deg": off}
            for name, (state, said, off) in zip(names, words)]
    satellites = orbit_view_payload(rows, history, None, in_service=names[:2])["satellites"]
    assert [sat["slot"] for sat in satellites] == ["in step", "off its plane, 1.2°", "out of step, 4.0°"]
    assert [sat["state"] for sat in satellites] == ["in step", "off its plane", "out of step"]   # the key and a plane's card
    assert [sat["said"] for sat in satellites] == ["in service", "in service", "not counted in service"]
