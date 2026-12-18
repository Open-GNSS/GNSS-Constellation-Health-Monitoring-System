"""Coverage map data: day_grid matches Geometry's dop_series, pdop_grid matches calculate_dop_for_location, and the
published JSON shape."""
import json
from datetime import date, datetime, timedelta, timezone

import numpy as np
import pandas as pd
from skyfield.api import EarthSatellite, load
from skyfield.framelib import itrs

from analysis.dop_calculations import calculate_dop_for_location, pdop_grid
from ui import coverage_data as cd
from ui import geometry_data as gd
from ui import geometry_settings as gs
from ui import nutshell_settings as ns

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
MASK = gs.ELEVATION_MASK_DEG
DAY = date(2026, 12, 3)


def _gps():
    ts = load.timescale()
    return {name: EarthSatellite(l1, l2, name, ts) for name, l1, l2 in TLES}


def test_pdop_grid_agrees_with_calculate_dop_for_location():
    satellites = _gps()
    ts = load.timescale()
    at = ts.from_datetime(WHEN)
    positions = np.stack([sat.at(at).frame_xyz(itrs).km for sat in satellites.values()])
    lats, lons = np.meshgrid(np.arange(-75, 90, 15.0), np.arange(-165, 180, 30.0), indexing="ij")
    lats, lons = lats.ravel(), lons.ravel()
    got_pdop, got_seen = pdop_grid(positions, lats, lons, MASK)
    for lat, lon, pdop, seen in zip(lats, lons, got_pdop, got_seen):
        dop, names, _ = calculate_dop_for_location(satellites, lat, lon, WHEN, elevation_mask_deg=MASK)
        if dop:
            assert abs(pdop - dop["PDOP"]) < 1e-6
        else:
            assert np.isnan(pdop)
        assert seen == len(names)


def test_the_service_area_and_the_cities_outside_it():
    assert cd.in_area("NavIC", [8.08], [77.55])[0]
    assert not cd.in_area("NavIC", [51.51], [-0.13])[0]
    lats, lons = cd.cells("NavIC")
    assert 50 < len(lats) < 200 and len(cd.cells("GPS")[0]) == 18 * 36
    for name, cities in ns.GEO_OUTSIDE.items():
        points = [gs.CITIES[c] for c in cities]
        assert not cd.in_area(name, [p[0] for p in points], [p[1] for p in points]).any(), name


def test_only_satellites_in_service_and_in_place_are_counted(monkeypatch):
    history = pd.DataFrame({"satellite": ["IRNSS-1B", "IRNSS-1C", "IRNSS-1D", "IRNSS-1I", "NVS-03"]})
    result = {"history": history, "set_aside": ["IRNSS-1D"], "moving": {"NVS-03": {}}}
    reading = {"snapshot": {"satellites": [], "decisions": [
        {"entity": "I002", "kind": "operating_status", "value": "in service"},
        {"entity": "I003", "kind": "operating_status", "value": "not usable"},
        {"entity": "I009", "kind": "operating_status", "value": "in service"},
    ]}, "live": True, "error": None}
    assert cd.counted(result, "NavIC", reading) == ["IRNSS-1B", "IRNSS-1I"]   # 1C not usable, 1D set aside, NVS-03 moving
    monkeypatch.setattr(cd.gd, "satellites_from_history", lambda history, names: {n: n for n in names})
    assert cd.counted_set("NavIC", result, reading=reading) == ("In service: IRNSS-1B, IRNSS-1I", "NavIC",
                                                                 {"IRNSS-1B": "IRNSS-1B", "IRNSS-1I": "IRNSS-1I"})
    unread = {"snapshot": None, "live": False, "error": "x"}
    assert cd.counted_set("NavIC", result, reading=unread)[0].startswith("Operating status not read")


def test_day_times():
    times = cd.day_times(DAY, 15)
    assert len(times) == 96
    assert times[0] == datetime(2026, 12, 3, 0, 0, tzinfo=timezone.utc)
    assert times[-1] == datetime(2026, 12, 3, 23, 45, tzinfo=timezone.utc)
    assert len(cd.day_times(DAY, 10)) == 144
    import pytest
    with pytest.raises(AssertionError):
        cd.day_times(DAY, 7)


def test_summary_handles_ties_all_nan_and_some_nan():
    pdop = np.vstack([
        np.array([1.0, 2.0, 1.0, np.nan]),
        np.array([np.nan, np.nan, np.nan, np.nan]),
        np.array([3.0, 3.0, 3.0, 3.0]),
    ])
    s = cd.summary(pdop)
    assert s["best"] == [1.0, None, 3.0]
    assert s["best_at"] == [0, None, 0]
    assert s["worst"] == [None, None, 3.0]
    assert s["worst_at"] == [3, 0, 0]   # all-NaN row: first window without a position
    assert s["no_fix"] == [1, 4, 0]
    pdop2 = np.array([[np.nan, 1.0]])
    s2 = cd.summary(pdop2)
    assert s2["worst"] == [None] and s2["worst_at"] == [0]


def test_summary_average_counts_only_moments_with_a_position():
    """The day's average of the measure, over the moments that gave a position; no_fix says how many did not."""
    s = cd.summary(np.array([[1.0, 2.0, 1.0, np.nan], [np.nan] * 4, [1.23456, 1.23456, 1.23457, 1.23456]]))
    assert s["mean"] == [round(4 / 3, 4), None, 1.2346]
    assert s["no_fix"] == [1, 4, 0]


def test_day_grid_matches_dop_series_at_five_points():
    satellites = _gps()
    lats = np.array([20.0, 35.0, -10.0, 0.0, 5.0])   # 0°N 0°E has windows with under 4 in view
    lons = np.array([80.0, -120.0, 150.0, 0.0, -75.0])
    times = cd.day_times(DAY, ns.COVERAGE_WINDOW_MINUTES)
    pdop, seen = cd.day_grid(satellites, lats, lons, times, MASK)
    end = datetime(2026, 12, 3, 23, 45, tzinfo=timezone.utc)
    for i, (lat, lon) in enumerate(zip(lats, lons)):
        series = gd.dop_series(satellites, lat, lon, end, MASK, hours=23.75, step_minutes=ns.COVERAGE_WINDOW_MINUTES)
        assert len(series) == len(times)
        for j, row in enumerate(series.itertuples()):
            if row.PDOP is None or (isinstance(row.PDOP, float) and np.isnan(row.PDOP)):
                assert np.isnan(pdop[i, j])
            else:
                assert abs(pdop[i, j] - row.PDOP) < 0.005
            assert seen[i, j] == row.seen


def test_build_shape_and_json(monkeypatch):
    satellites = _gps()
    history = pd.DataFrame({
        "satellite": list(satellites),
        "TLE_LINE1": [TLES[i][1] for i in range(len(TLES))],
        "TLE_LINE2": [TLES[i][2] for i in range(len(TLES))],
        "EPOCH": [WHEN] * len(TLES),
    })
    result = {"history": history, "set_aside": [], "moving": {}}
    reading = {"snapshot": None, "live": False, "error": "x"}
    monkeypatch.setattr(cd, "counted_set", lambda name, res, **_: ("Counted", "GPS", satellites))
    monkeypatch.setattr(cd, "cells", lambda name: (np.array([20.0]), np.array([80.0])))
    now = datetime(2026, 12, 18, 0, 41, 7, tzinfo=timezone.utc)
    payload = cd.build("GPS", result, DAY, reading=reading, now=now)
    keys = {"version", "constellation", "made", "day", "start", "window_minutes", "windows", "mask_deg", "uere_m",
            "grid_deg", "regional", "area", "elements", "points", "sets"}
    assert keys <= set(payload)
    assert payload["windows"] == 1440 // ns.COVERAGE_WINDOW_MINUTES
    assert payload["version"] == 2
    case = payload["sets"][0]["cases"][ns.COVERAGE_CASE]
    alone = {**case["measures"]["pdop"], "seen": case["seen"]}
    assert alone["per_unit"] == 100
    n = len(payload["points"]["lat"])
    for key in ("best", "best_at", "worst", "worst_at", "mean", "no_fix"):
        assert len(alone[key]) == n
    assert len(alone["values"]) == n and len(alone["seen"]) == n
    json.dumps(payload)
    assert cd.file_name("BeiDou-3") == cd.file_name("BeiDou-3 MEO") == ns.GEO_BEIDOU_NAME


def test_ten_minute_windows_with_one_edit(monkeypatch):
    monkeypatch.setattr(ns, "COVERAGE_WINDOW_MINUTES", 10)
    satellites = _gps()
    history = pd.DataFrame({
        "satellite": list(satellites),
        "TLE_LINE1": [TLES[i][1] for i in range(len(TLES))],
        "TLE_LINE2": [TLES[i][2] for i in range(len(TLES))],
        "EPOCH": [WHEN] * len(TLES),
    })
    result = {"history": history, "set_aside": [], "moving": {}}
    monkeypatch.setattr(cd, "counted_set", lambda name, res, **_: ("Counted", "GPS", satellites))
    monkeypatch.setattr(cd, "cells", lambda name: (np.array([20.0]), np.array([80.0])))
    payload = cd.build("GPS", result, DAY, reading={"snapshot": None, "live": False, "error": None},
                       now=datetime(2026, 12, 18, tzinfo=timezone.utc))
    assert payload["window_minutes"] == 10 and payload["windows"] == 144


def test_file_name():
    assert cd.file_name("GPS") == "GPS"
    assert cd.file_name("BeiDou-3") == "BeiDou"
    assert cd.file_name("BeiDou-3 MEO") == "BeiDou"

def test_pdop_grid_refuses_the_layouts_the_geometry_page_refuses():
    """Satellites bunched ever closer in one patch of sky over 0° N 0° E: where calculate_dop_values gives up (condition
    number, GDOP over 100), pdop_grid says no position too, and where it answers they agree."""
    from analysis.dop_calculations import calculate_dop_values, calculate_design_matrix

    here = np.array([6378.137, 0.0, 0.0])
    answers = []
    for spread in (8000, 3000, 1000, 300, 100, 30, 10, 1):
        sats = here + np.array([[20000, dy, dz] for dy, dz in ((spread, 0), (-spread, 0), (0, spread), (0, -spread * 0.9),
                                                                (spread * 0.3, spread * 0.4))], float)
        pdop, seen = pdop_grid(sats, [0.0], [0.0], MASK)
        sight = (sats - here) / np.linalg.norm(sats - here, axis=1, keepdims=True)
        east, north, up = sight[:, 1], sight[:, 2], sight[:, 0]
        rows = [{"elevation": np.degrees(np.arcsin(u)), "azimuth": np.degrees(np.arctan2(e, n))} for e, n, u in
                zip(east, north, up)]
        dop = calculate_dop_values(calculate_design_matrix(rows, 0.0, 0.0, MASK))
        answers.append(dop is not None)
        assert seen[0] == 5
        assert (np.isnan(pdop[0]) and dop is None) or abs(pdop[0] - dop["PDOP"]) < 1e-6
    assert any(answers) and not all(answers)   # the sweep crosses from a position to none


def test_a_satellite_sgp4_cannot_place_is_left_out_not_every_place_blanked():
    satellites = _gps()
    ts = load.timescale()
    positions = np.stack([sat.at(ts.from_datetime(WHEN)).frame_xyz(itrs).km for sat in satellites.values()])
    lats, lons = np.array([20.0, 35.0, -10.0]), np.array([80.0, -120.0, 150.0])
    clean = pdop_grid(positions, lats, lons, MASK)
    broken = pdop_grid(np.vstack([positions, [[np.nan] * 3]]), lats, lons, MASK)
    assert np.array_equal(clean[1], broken[1]) and np.allclose(clean[0], broken[0], equal_nan=True)


def test_best_and_worst_keep_enough_places_to_colour_a_band_edge_right():
    out = cd.summary(np.array([[4.9962, 2.0, 9.9971]]))
    assert out["best"] == [2.0] and out["worst"] == [9.9971]
    out = cd.summary(np.array([[4.9962, 3.0]]))
    assert out["worst"] == [4.9962]   # good, as on the Geometry page; rounded to 5.00 it would draw as moderate


def test_without_the_operating_status_the_job_writes_nothing(monkeypatch, tmp_path):
    """Counting every satellite would not match the Geometry page: yesterday's files must stay, and the job must fail."""
    import sys
    from pathlib import Path

    import pytest

    sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
    import coverage_map

    monkeypatch.setattr(coverage_map.data, "refresh", lambda: None)
    monkeypatch.setattr(coverage_map.almanac_snapshot, "read",
                        lambda timeout=None: {"snapshot": None, "live": False, "error": "timed out"})
    monkeypatch.setattr(sys, "argv", ["coverage_map.py", "--out-dir", str(tmp_path)])
    with pytest.raises(SystemExit) as stopped:
        coverage_map.main()
    assert "timed out" in str(stopped.value) and not list(tmp_path.iterdir())


def test_the_publish_step_never_force_pushes_without_yesterdays_files():
    from pathlib import Path
    step = (Path(__file__).resolve().parent.parent / ".github/workflows/coverage-map.yml").read_text()
    publish = step[step.index("- name: Publish on coverage-data"):]
    assert '[ "$remote_exit" -eq 2 ] || exit "$remote_exit"' in publish
    assert publish.index("exit \"$remote_exit\"") < publish.index("git push --quiet --force")


def test_a_constellation_with_no_satellites_to_count_is_not_built(monkeypatch):
    import pytest
    monkeypatch.setattr(cd, "counted_set", lambda *a, **k: ("In service: ", "NavIC", {}))
    with pytest.raises(ValueError, match="no satellites"):
        cd.build("NavIC", {}, DAY, reading={"snapshot": {}})


def test_the_multi_constellation_set_names_what_has_no_orbit_data(monkeypatch):
    # DeepSeek (#368): an in-service satellite without an element set, or a part that will not load, must be named,
    # never dropped unsaid from the Geometry page's multi-constellation cases
    from ui import data
    monkeypatch.setattr(data, "SATELLITES", {"NavIC": {}, "GPS": {name: i for i, (name, _, _) in enumerate(TLES, 1)},
                                             "GLONASS": {"R1": 1}})
    history = pd.DataFrame([{"satellite": name, "EPOCH": pd.Timestamp("2026-12-02"), "TLE_LINE1": one, "TLE_LINE2": two}
                            for name, one, two in TLES[:4]])

    def load(part):
        if part == "GLONASS":
            raise ValueError("no orbit data")
        return {"history": history, "set_aside": ["NAVSTAR 48"]}

    others, missing = cd.others_in_service("NavIC", {"snapshot": None}, load)
    assert sorted(others["GPS"]) == ["NAVSTAR 51", "NAVSTAR 54", "NAVSTAR 56"]   # NAVSTAR 48 is set aside
    assert sorted(missing) == ["GLONASS", "NAVSTAR 57", "NAVSTAR 58"]
