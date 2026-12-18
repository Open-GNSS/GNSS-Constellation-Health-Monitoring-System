"""The Geometry card's numbers: the batched served test agrees with analysis/dop_calculations.py point by point, the
share weights each point by cos(latitude), the day's steps run in order, and the what-if names the right satellites."""
from datetime import datetime, timedelta, timezone

import numpy as np
import pandas as pd
from skyfield.api import EarthSatellite, load
from skyfield.framelib import itrs

from analysis.dop_calculations import calculate_dop_for_location
from ui import geometry_settings as gs
from ui import nutshell_geometry as ng
from ui import nutshell_settings as ns

# Six GPS element sets of 2 Dec 2026, few enough that some places see under 4 satellites and some a poor PDOP.
TLES = [
    ("NAVSTAR 48", "1 26407U 00040A   26336.98958333  .00000000  00000-0  00000+0 0  9990",
     "2 26407  54.8220 208.4645 0113882 305.5350 179.4272  2.00559144    07"),
    ("NAVSTAR 51", "1 27663U 03005A   26336.98958333  .00000000  00000-0  00000+0 0  9999",
     "2 27663  54.8510 208.2689 0154164  54.6986 204.8337  2.00551406    03"),
    ("NAVSTAR 54", "1 28190U 04009A   26336.98958333  .00000000  00000-0  00000+0 0  9990",
     "2 28190  54.6987 268.8511 0119173 178.2717 239.8681  2.00570460    08"),
    ("NAVSTAR 56", "1 28474U 04045A   26336.98958333  .00000000  00000-0  00000+0 0  9995",
     "2 28474  55.0272 318.0785 0175375 321.4871 157.6098  2.00563045    05"),
    ("NAVSTAR 57", "1 28874U 05038A   26336.98958333  .00000000  00000-0  00000+0 0  9992",
     "2 28874  54.7502 266.3507 0127537 299.9209 143.5948  2.00554069    03"),
    ("NAVSTAR 58", "1 29486U 06042A   26336.98958333  .00000000  00000-0  00000+0 0  9998",
     "2 29486  54.7289 144.6296 0109848  59.5000 286.2375  2.00562325    05"),
]
WHEN = datetime(2026, 12, 3, 6, 0, tzinfo=timezone.utc)


def test_served_agrees_with_the_dop_calculation_everywhere():
    ts = load.timescale()
    satellites = {name: EarthSatellite(l1, l2, name, ts) for name, l1, l2 in TLES}
    at = ts.from_datetime(WHEN)
    positions = np.stack([sat.at(at).frame_xyz(itrs).km for sat in satellites.values()])
    lats, lons = np.meshgrid(np.arange(-75, 90, 15.0), np.arange(-165, 180, 30.0), indexing="ij")
    lats, lons = lats.ravel(), lons.ravel()
    got = ng.served(positions, lats, lons, gs.ELEVATION_MASK_DEG)
    want = []
    for lat, lon in zip(lats, lons):
        dop, seen, _ = calculate_dop_for_location(satellites, lat, lon, WHEN, elevation_mask_deg=gs.ELEVATION_MASK_DEG)
        want.append(bool(dop) and len(seen) >= ns.GEO_MIN_SATS and dop["PDOP"] <= ns.GEO_MAX_PDOP)
    assert got.tolist() == want
    assert 0 < sum(want) < len(want)   # the case tests both answers


def test_the_share_weights_each_point_by_the_area_it_stands_for():
    assert ng.area_share([0, 60], [1, 0]) == np.float64(1 / 1.5)   # cos 60° = 0.5: the point at 60° counts half
    assert ng.area_share([10, 20, 30], [1, 1, 1]) == 1.0
    assert ng.area_share([10, 20], [0, 0]) == 0.0


def test_the_day_runs_in_order_up_to_its_end():
    end = datetime(2026, 12, 4, 9, tzinfo=timezone.utc)
    times = ng.step_times(end)
    assert len(times) == ns.GEO_HOURS * 60 // ns.GEO_STEP_MINUTES + 1
    assert times[0] == end - timedelta(hours=ns.GEO_HOURS) and times[-1] == end
    assert times == sorted(times)


def test_fewer_satellites_than_a_fix_needs_serve_nowhere():
    shares = ng.day_shares((), {}, (20.0, 30.0), (80.0, 90.0), WHEN, 5.0)
    assert shares.tolist() == [0.0, 0.0]


def test_the_service_area_and_the_cities_outside_it():
    assert ng.in_area("NavIC", [8.08], [77.55])[0]         # Kanyakumari, India's southern tip
    assert not ng.in_area("NavIC", [51.51], [-0.13])[0]    # London
    lats, lons = ng.cells("NavIC")
    assert 50 < len(lats) < 200 and len(ng.cells("GPS")[0]) == 18 * 36
    for name, cities in ns.GEO_OUTSIDE.items():   # every listed city is drawn: each lies outside its area
        points = [gs.CITIES[c] for c in cities]
        assert not ng.in_area(name, [p[0] for p in points], [p[1] for p in points]).any(), name


def test_the_what_if_counts_those_marked_not_in_service_and_no_others():
    history = pd.DataFrame({"satellite": ["IRNSS-1B", "IRNSS-1C", "IRNSS-1D", "IRNSS-1I", "NVS-03"]})
    result = {"history": history, "set_aside": ["IRNSS-1D"], "moving": {"NVS-03": {}}}
    reading = {"snapshot": {"satellites": [], "decisions": [
        {"entity": "I002", "kind": "operating_status", "value": "in service"},
        {"entity": "I003", "kind": "operating_status", "value": "not usable"},
        {"entity": "I009", "kind": "operating_status", "value": "in service"},
    ]}, "live": True, "error": None}
    in_service, marked = ng.counted(result, "NavIC", reading)
    assert in_service == ["IRNSS-1B", "IRNSS-1I"]
    assert marked == ["IRNSS-1C"]   # IRNSS-1D is set aside and NVS-03 new: both stay out, as on the Geometry page


def test_the_words():
    assert [ng.pct(v) for v in (0, 0.0004, 0.4, 0.995, 0.9999, 1)] == ["0%", "0.1%", "40%", "99.5%", "99.9%", "100%"]
    assert [ng.tone(v) for v in (1, 0.98, 0.95, 0.5)] == ["ok", "ok", "warn", "bad"]
    assert ng.title("NavIC", 0, True) == "NavIC alone gives no position anywhere in its service area today"
    assert ng.title("GPS", 1, False) == "GPS alone gives a position everywhere in the world, all day"
    assert ng.title("QZSS", 0.995, True) == "QZSS alone gives a position over 99.5% of its service area today"
    assert [ng.short_name(p) for p in ("Northernmost (Hokkaido - Wakkanai)", "Northernmost (Mohe, Heilongjiang)",
                                       "Urumqi (Xinjiang)", "Hong Kong, China")] == ["Wakkanai", "Mohe", "Urumqi",
                                                                                     "Hong Kong"]


def test_without_the_operating_status_the_card_says_so_and_never_calls_satellites_in_service(monkeypatch):
    history = pd.DataFrame({"satellite": ["IRNSS-1B", "IRNSS-1C", "IRNSS-1D"]})
    result = {"history": history, "set_aside": ["IRNSS-1D"], "moving": {}}
    monkeypatch.setattr(ng.gd, "satellites_from_history", lambda history, names: {n: n for n in names})
    monkeypatch.setattr(ng.almanac_snapshot, "read_for_page", lambda: {"snapshot": None, "live": False, "error": "x"})
    label = ng.scenarios("NavIC", result)[0][0]
    assert label == "Operating status not read; counted: IRNSS-1B, IRNSS-1C" and "In service" not in label
    snapshot = {"satellites": [], "decisions": [{"entity": "I002", "kind": "operating_status", "value": "in service"}]}
    monkeypatch.setattr(ng.almanac_snapshot, "read_for_page", lambda: {"snapshot": snapshot, "live": True, "error": None})
    options = ng.scenarios("NavIC", result)
    assert options[0][0] == "In service: IRNSS-1B"
    assert options[1][0].startswith("What if IRNSS-1C, not known to be in service, were counted")


def test_the_multi_constellation_set_names_what_has_no_orbit_data(monkeypatch):
    # DeepSeek: an in-service satellite without an element set, or a part that will not load, must be named, never
    # dropped unsaid from the Geometry page's multi-constellation cases
    from ui import data
    monkeypatch.setattr(data, "SATELLITES", {"NavIC": {}, "GPS": {name: i for i, (name, _, _) in enumerate(TLES, 1)},
                                             "GLONASS": {"R1": 1}})
    history = pd.DataFrame([{"satellite": name, "EPOCH": pd.Timestamp("2026-12-02"), "TLE_LINE1": one, "TLE_LINE2": two}
                            for name, one, two in TLES[:4]])

    def load(part):
        if part == "GLONASS":
            raise ValueError("no orbit data")
        return {"history": history, "set_aside": ["NAVSTAR 48"]}

    others, missing = ng.others_in_service("NavIC", {"snapshot": None}, load)
    assert sorted(others["GPS"]) == ["NAVSTAR 51", "NAVSTAR 54", "NAVSTAR 56"]   # NAVSTAR 48 is set aside
    assert sorted(missing) == ["GLONASS", "NAVSTAR 57", "NAVSTAR 58"]
