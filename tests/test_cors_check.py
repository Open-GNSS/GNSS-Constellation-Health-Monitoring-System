"""The daily CORS station check (analysis/cors_check.py, scripts/cors_check.py, scripts/build_cors_stations.py).

Fixtures in tests/fixtures/cors/, never live downloads:
- IISC00IND_R_20263540000_01D_30S_MO.crx.gz: IISC's real day-354 (20 Dec 2026) file from BKG, cut to its first 32
  epochs (GPS time 00:00:00 to 00:15:30) and compressed again.
- IISC_20261220_G.pos: rnx2rtkp x/y/z-ecef output in RTKLIB's own layout (src/solution.c outecef), written from IISC's
  IGc20 position plus known east/north/up errors: odd epochs E 0.6 N 0.8 U -2.0 (H 1, V 2), even ones E -1.2 N 1.6 U 2.0
  (H 2, V 2), the last (GPS 00:15:30) E 3 U 1; GPS 00:05:00 and 00:05:30 not solved.
- IGc20_excerpt.ssc, soln_IGc20_excerpt.snx, psd_IGc20_excerpt.snx: the IGc20 files' lines for every station in
  evidence/cors_stations.csv, and TSKB (a station that needs a post-seismic model).
"""
import csv
import gzip
import json
import shutil
from datetime import date, datetime, timezone
from pathlib import Path

import hatanaka
import numpy as np
import pytest

from analysis import cors_check as cc
from scripts import build_cors_stations as build
from scripts import cors_check as job
from ui import cors_settings as cs

FIX = Path(__file__).parent / "fixtures" / "cors"
DAY = date(2026, 12, 20)
LEAP = 18
ROOT = Path(__file__).resolve().parent.parent


def _iisc_row():
    coords = cc.parse_coordinates((FIX / "IGc20_excerpt.ssc").read_text())
    solns = cc.parse_solutions((FIX / "soln_IGc20_excerpt.snx").read_text())
    psd = cc.parse_post_seismic((FIX / "psd_IGc20_excerpt.snx").read_text())
    return build.reference_fields("IISC", coords, solns, psd, datetime(2026, 12, 20, tzinfo=timezone.utc))


def _rinex_text():
    return hatanaka.decompress((FIX / "IISC00IND_R_20263540000_01D_30S_MO.crx.gz").read_bytes()).decode("ascii")


# --- reference coordinates ---------------------------------------------------------------------------------------

def test_iisc_reference_is_igc20_solution_4_with_its_antenna_height():
    row = _iisc_row()
    assert row["problem"] == "" and row["soln"] == "4" and row["epoch"] == "2020-01-01"
    assert float(row["x"]) == pytest.approx(1337935.80643886) and float(row["vz"]) == pytest.approx(0.0336280295866877)
    assert float(row["ecc_u"]) == pytest.approx(0.078) and float(row["ecc_n"]) == 0 and float(row["ecc_e"]) == 0


def test_reference_position_moves_with_velocity_and_adds_the_antenna_height():
    row = _iisc_row()
    at_epoch = cc.reference_position(row, datetime(2020, 1, 1, tzinfo=timezone.utc))
    marker = np.array([float(row[k]) for k in ("x", "y", "z")])
    lat, lon = cc.lat_lon(marker)
    assert cc.enu_rotation(lat, lon) @ (at_epoch - marker) == pytest.approx([0, 0, 0.078], abs=1e-9)
    later = cc.reference_position(row, datetime(2026, 12, 20, tzinfo=timezone.utc))
    years = (datetime(2026, 12, 20) - datetime(2020, 1, 1)).days / 365.25
    assert later - at_epoch == pytest.approx(years * np.array([float(row[k]) for k in ("vx", "vy", "vz")]), abs=1e-6)


def test_lat_lon_of_iisc_matches_its_site_record():
    lat, lon = cc.lat_lon(np.array([1337935.806, 6070317.126, 1427877.297]))
    assert lat == pytest.approx(13 + 1 / 60 + 16.2 / 3600, abs=1e-4)      # 13° 01' 16.2" (IGc20 SITE/ID)
    assert lon == pytest.approx(77 + 34 / 60 + 13.3 / 3600, abs=1e-4)     # 77° 34' 13.3"


def test_station_with_a_discontinuity_after_igc20_has_no_reference():
    coords = cc.parse_coordinates((FIX / "IGc20_excerpt.ssc").read_text())
    solns = cc.parse_solutions((FIX / "soln_IGc20_excerpt.snx").read_text())
    psd = cc.parse_post_seismic((FIX / "psd_IGc20_excerpt.snx").read_text())
    when = datetime(2026, 12, 20, tzinfo=timezone.utc)
    mizu = build.reference_fields("MIZU", coords, solns, psd, when)
    assert mizu["x"] == "" and "solution 19" in mizu["problem"] and "2026-05-15" in mizu["problem"]
    tskb = build.reference_fields("TSKB", coords, solns, psd, when)
    assert tskb["x"] == "" and "post-seismic" in tskb["problem"]
    assert build.reference_fields("XXXX", coords, solns, psd, when)["problem"].startswith("not in IGc20")


def test_snx_time_and_solution_on():
    assert cc.snx_time("00:000:00000") is None
    assert cc.snx_time("12:102:31117") == datetime(2012, 4, 11, 8, 38, 37, tzinfo=timezone.utc)
    assert cc.snx_time("98:014:00000").year == 1998
    periods = cc.parse_solutions((FIX / "soln_IGc20_excerpt.snx").read_text())["IISC"]
    assert cc.solution_on(periods, datetime(2012, 4, 11, 8, 38, 36, tzinfo=timezone.utc)) == 3
    assert cc.solution_on(periods, datetime(2012, 4, 11, 8, 38, 37, tzinfo=timezone.utc)) == 4


# --- reading the solver and the receiver --------------------------------------------------------------------------

def test_read_positions_turns_gps_time_into_utc_and_keeps_single_solutions():
    rows = cc.read_positions((FIX / "IISC_20261220_G.pos").read_text(), LEAP)
    assert len(rows) == 30
    assert rows[0][0] == datetime(2026, 12, 19, 23, 59, 42, tzinfo=timezone.utc)
    assert rows[0][2] == 9 and rows[-1][2] == 6
    utc = (FIX / "IISC_20261220_G.pos").read_text().replace("%  GPST ", "%  UTC  ")
    assert cc.read_positions(utc, LEAP)[0][0] == datetime(2026, 12, 20, tzinfo=timezone.utc)
    lines = (FIX / "IISC_20261220_G.pos").read_text().splitlines()
    first = next(i for i, line in enumerate(lines) if not line.startswith("%"))
    fields = lines[first].split()
    lines[first] = " ".join(fields[:5] + ["2"] + fields[6:])   # quality 2 (float), not a single-point solution
    assert len(cc.read_positions("\n".join(lines), LEAP)) == 29


def test_read_positions_refuses_output_it_does_not_know():
    with pytest.raises(ValueError):
        cc.read_positions("2026/12/20 00:00:00.000 1 2 3 5 8\n", LEAP)


def test_recorded_epochs_from_the_rinex_file():
    times = cc.recorded_epochs(_rinex_text(), LEAP)
    assert len(times) == 32
    assert times[0] == datetime(2026, 12, 19, 23, 59, 42, tzinfo=timezone.utc)
    assert times[-1] == datetime(2026, 12, 20, 0, 15, 12, tzinfo=timezone.utc)


# --- the statistics -----------------------------------------------------------------------------------------------

def _iisc_summary():
    row = _iisc_row()
    reference = cc.reference_position(row, datetime(2026, 12, 20, 12, tzinfo=timezone.utc))
    positions = cc.read_positions((FIX / "IISC_20261220_G.pos").read_text(), LEAP)
    return cc.summarise(positions, cc.recorded_epochs(_rinex_text(), LEAP), reference, DAY, 15)


def test_summary_recovers_the_known_errors_per_window():
    s = _iisc_summary()
    w = s["windows"]
    assert len(w["h50"]) == 96
    # window 0: 30 recorded (GPS 00:00:30 to 00:15:00), 28 solved; H is 1 or 2 m, V 2 m
    assert (w["h50"][0], w["h95"][0], w["v50"][0], w["v95"][0]) == (1.5, 2.0, 2.0, 2.0)
    assert w["availability"][0] == round(28 / 30, 3) and w["sats"][0] == 8.5
    # window 1: the one epoch at GPS 00:15:30 = UTC 00:15:12
    assert (w["h50"][1], w["v50"][1], w["availability"][1], w["sats"][1]) == (3.0, 1.0, 1.0, 6.0)
    assert all(w[key][2] is None for key in w)   # nothing recorded: no data, not zero


def test_summary_of_the_day():
    s = _iisc_summary()
    assert (s["epochs_recorded"], s["epochs_solved"]) == (31, 29)   # GPS 00:00:00 is still 19 Dec in UTC
    assert (s["h50"], s["v50"], s["availability"]) == (2.0, 2.0, round(29 / 31, 3))
    assert s["sigma_3d"] == round(cc.sigma_3d(2.0, 2.0), 2)


def test_window_recorded_but_unsolved_is_zero_availability_not_missing():
    reference = np.array([1337935.8, 6070317.1, 1427877.3])
    recorded = [datetime(2026, 12, 20, 0, 1, tzinfo=timezone.utc)]
    s = cc.summarise([], recorded, reference, DAY, 15)
    assert s["windows"]["availability"][0] == 0.0 and s["windows"]["h50"][0] is None
    assert s["h50"] is None and s["sigma_3d"] is None and s["availability"] == 0.0


def test_sigma_3d_matches_the_iisc_check_of_17_december():
    # uere-model check: GPS alone at IISC, H50 1.02 m, V50 1.26 m, about 2.2 m
    assert cc.sigma_3d(1.02, 1.26) == pytest.approx(2.23, abs=0.01)


# --- the job, with a stand-in solver and files ---------------------------------------------------------------------

def _stations():
    row = _iisc_row() | {"code": "IISC00IND", "name": "IISC", "place": "Bengaluru, India", "area": "NavIC"}
    mizu = {key: "" for key in row} | {"code": "MIZU00JPN", "name": "MIZU", "place": "Mizusawa, Japan", "area": "QZSS",
                                       "problem": "IGc20 has no coordinates for solution 19"}
    return [row, mizu]


def _fake_fetch(code, day, folder):
    target = folder / f"{code}.crx.gz"
    shutil.copy(FIX / "IISC00IND_R_20263540000_01D_30S_MO.crx.gz", target)
    return target, "BKG"


def _fake_solver(fails=()):
    seen = []

    def solve(obs, nav, letter):
        seen.append((Path(obs).exists(), letter))
        if letter in fails:
            raise RuntimeError("rnx2rtkp stopped with exit 1")
        return (FIX / "IISC_20261220_G.pos").read_text()
    solve.seen = seen
    return solve


def test_measure_reports_each_constellation_and_says_why_not(tmp_path):
    solver = _fake_solver(fails={"R"})
    out = job.measure(DAY, _stations(), tmp_path / "nav.rnx", LEAP, solver, _fake_fetch, tmp_path, periods=None)
    iisc, mizu = out["stations"]
    assert iisc["from"] == "BKG" and iisc["problem"] is None
    assert iisc["results"]["G"]["windows"]["h50"][0] == 1.5
    assert iisc["results"]["R"] == {"no_data": "the solver failed: rnx2rtkp stopped with exit 1"}
    assert iisc["results"]["J"]["no_data"].startswith("no QZSS measure")
    assert set(iisc["results"]) == set(cs.CONSTELLATIONS) | set(cs.NO_DATA)
    assert mizu["results"] == {} and "solution 19" in mizu["problem"]
    assert [letter for _, letter in solver.seen] == list(cs.CONSTELLATIONS)   # MIZU never solved
    assert all(exists for exists, _ in solver.seen)
    assert list(tmp_path.glob("IISC*")) == [] and list(tmp_path.glob("*.rnx")) == []   # station files deleted


def test_measure_keeps_going_when_a_station_file_is_missing(tmp_path):
    def fetch(code, day, folder):
        raise RuntimeError("BKG: no such file yet; GA: no such file yet")
    out = job.measure(DAY, _stations()[:1], tmp_path / "nav.rnx", LEAP, _fake_solver(), fetch, tmp_path,
                      periods=None)
    assert out["stations"][0]["problem"].startswith("no observation file")
    assert out["stations"][0]["results"] == {}


def test_measure_refuses_a_file_for_another_station(tmp_path):
    rows = _stations()[:1]
    rows[0] = rows[0] | {"code": "LCK400IND", "name": "LCK4"}
    out = job.measure(DAY, rows, tmp_path / "nav.rnx", LEAP, _fake_solver(), _fake_fetch, tmp_path, periods=None)
    assert "marker IISC" in out["stations"][0]["problem"] and out["stations"][0]["results"] == {}


def test_measure_drops_a_station_that_moved_after_the_list_was_built(tmp_path):
    periods = cc.parse_solutions((FIX / "soln_IGc20_excerpt.snx").read_text())
    periods["IISC"] = periods["IISC"][:3] + [(4, periods["IISC"][3][1], datetime(2026, 6, 1, tzinfo=timezone.utc)),
                                             (5, datetime(2026, 6, 1, tzinfo=timezone.utc), None)]
    out = job.measure(DAY, _stations()[:1], tmp_path / "nav.rnx", LEAP, _fake_solver(), _fake_fetch, tmp_path,
                      periods=periods)
    assert "solution 5" in out["stations"][0]["problem"] and out["stations"][0]["results"] == {}


def test_payload_is_json_and_names_its_sources(tmp_path):
    out = job.measure(DAY, _stations(), tmp_path / "nav.rnx", LEAP, _fake_solver(), _fake_fetch, tmp_path,
                      periods=None)
    text = json.dumps(out, allow_nan=False)
    back = json.loads(text)
    assert back["day"] == "2026-12-20" and back["window_minutes"] == 15 and back["windows"] == 96
    assert back["solver"]["tag"] == cs.RTKLIB_TAG and back["reference"]["frame"] == "IGc20"


# --- the files in the repository -----------------------------------------------------------------------------------

def test_station_list_rows_are_complete():
    with open(cs.STATIONS_CSV, newline="") as handle:
        rows = list(csv.DictReader(handle))
    codes = [row["code"] for row in rows]
    assert len(codes) == len(set(codes)) and all(len(code) == 9 for code in codes)
    for row in rows:
        assert row["area"] in ("NavIC", "QZSS", "global")
        if row["problem"]:
            assert row["x"] == ""
        else:
            [float(row[k]) for k in ("x", "y", "z", "vx", "vy", "vz", "ecc_u", "ecc_n", "ecc_e")]   # all numbers
            assert row["soln"].isdigit() and row["source"].startswith("IGc20")
            assert 6.3e6 < float(np.linalg.norm([float(row[k]) for k in ("x", "y", "z")])) < 6.4e6
    assert {"IISC00IND", "LCK400IND", "SGOC00LKA", "MIZU00JPN"} <= set(codes)


def test_schedule_runs_the_check_after_the_igs_files_land():
    table = json.loads((ROOT / "evidence" / "schedule.json").read_text())
    rows = [row for row in table["jobs"] if row["workflow"] == "cors-check.yml"]
    assert len(rows) == 1 and rows[0]["cron"] == "0 11 * * *"
    assert (ROOT / ".github" / "workflows" / "cors-check.yml").exists()


def test_workflow_builds_the_pinned_solver():
    text = (ROOT / ".github" / "workflows" / "cors-check.yml").read_text()
    assert cs.RTKLIB_TAG in text and cs.RTKLIB_COMMIT in text and cs.BRANCH in text


def test_gzip_fixture_is_whole():
    gzip.decompress((FIX / "IISC00IND_R_20263540000_01D_30S_MO.crx.gz").read_bytes())


def test_a_file_with_a_non_ascii_byte_is_still_solved(tmp_path):
    raw = hatanaka.decompress((FIX / "IISC00IND_R_20263540000_01D_30S_MO.crx.gz").read_bytes())
    raw = raw.replace(b"for use.  For further", b"for use.  F\xe9r further", 1)   # a COMMENT line

    def fetch(code, day, folder):
        target = folder / f"{code}.crx.gz"
        target.write_bytes(hatanaka.compress(raw, compression="gz"))
        return target, "BKG"
    solver = _fake_solver()
    out = job.measure(DAY, _stations()[:1], tmp_path / "nav.rnx", LEAP, solver, fetch, tmp_path, periods=None)
    assert out["stations"][0]["problem"] is None and out["stations"][0]["results"]["G"]["epochs_solved"] == 29


def test_a_run_where_every_solve_failed_publishes_nothing(tmp_path, monkeypatch):
    """A missing or broken solver gives no_data everywhere: the run must fail, not publish a file of no data."""
    out = job.measure(DAY, _stations()[:1], tmp_path / "nav.rnx", LEAP, _fake_solver(fails=set(cs.CONSTELLATIONS)),
                      _fake_fetch, tmp_path, periods=None)
    assert out["stations"][0]["results"] and job.measured(out) == []
    monkeypatch.setattr(job, "navigation_text", lambda day: "    18    18  2185     7                    LEAP SECONDS\n")
    monkeypatch.setattr(job, "broadcast_source", lambda day: "BKG")
    monkeypatch.setattr(job, "_periods", lambda: None)
    monkeypatch.setattr(job, "fetch_observations", _fake_fetch)
    monkeypatch.setattr(job.sys, "argv", ["cors_check.py", "--rnx2rtkp", str(tmp_path / "no-such-binary"),
                                          "--out-dir", str(tmp_path / "out"), "--day", "2026-12-20"])
    with pytest.raises(SystemExit, match="nothing is published"):
        job.main()
    assert not (tmp_path / "out").exists()


def test_an_unreadable_discontinuity_list_stops_the_run(monkeypatch):
    class Down:
        def raise_for_status(self):
            raise job.requests.HTTPError("503")
    monkeypatch.setattr(job.requests, "get", lambda *a, **k: Down())
    with pytest.raises(job.requests.HTTPError):
        job._periods()


def test_errors_keep_their_signs_east_north_up():
    """A solved position 1 m east, 2 m north, 3 m down of the reference reads back as (1, 2, -3), not swapped."""
    row = _iisc_row()
    reference = cc.reference_position(row, datetime(2026, 12, 20, 12, tzinfo=timezone.utc))
    lat, lon = cc.lat_lon(reference)
    rot = cc.enu_rotation(lat, lon)
    solved = reference + rot.T @ np.array([1.0, 2.0, -3.0])
    assert rot @ (solved - reference) == pytest.approx([1.0, 2.0, -3.0], abs=1e-9)
    assert rot[0] @ np.array([0.0, 0.0, 1.0]) == 0.0   # east has no polar component
    assert rot[1][2] > 0 and rot[2][2] > 0             # north and up both point towards the north pole at 13° N


def test_eccentricity_north_and_east_go_where_they_say():
    row = _iisc_row() | {"ecc_u": "0", "ecc_n": "0.5", "ecc_e": "-0.25"}
    when = datetime(2020, 1, 1, tzinfo=timezone.utc)
    marker = np.array([float(row[k]) for k in ("x", "y", "z")])
    lat, lon = cc.lat_lon(marker)
    enu = cc.enu_rotation(lat, lon) @ (cc.reference_position(row, when) - marker)
    assert enu == pytest.approx([-0.25, 0.5, 0.0], abs=1e-9)


def test_station_list_matches_igc20_for_every_station():
    """Every committed row is what the builder writes from IGc20 (the excerpt holds every listed station), to the
    digit: a hand edit or a typo in a reference fails here."""
    with open(cs.STATIONS_CSV, newline="") as handle:
        rows = {row["code"][:4]: row for row in csv.DictReader(handle)}
    coords = cc.parse_coordinates((FIX / "IGc20_excerpt.ssc").read_text())
    solns = cc.parse_solutions((FIX / "soln_IGc20_excerpt.snx").read_text())
    psd = cc.parse_post_seismic((FIX / "psd_IGc20_excerpt.snx").read_text())
    assert len(rows) == 16
    for code in rows:
        built = build.reference_fields(code, coords, solns, psd, datetime(2026, 12, 21, tzinfo=timezone.utc))
        assert {k: rows[code][k] for k in (*build.REFERENCE, "problem")} == \
            {k: built[k] for k in (*build.REFERENCE, "problem")}, code
    assert float(_iisc_row()["x"]) == pytest.approx(1337935.80643886, abs=1e-4)


def test_unreadable_epochs_are_one_stations_problem_not_the_runs(tmp_path):
    raw = hatanaka.decompress((FIX / "IISC00IND_R_20263540000_01D_30S_MO.crx.gz").read_bytes()).decode("ascii")
    header = raw[: raw.index("\n", raw.index("END OF HEADER")) + 1]

    def fetch(code, day, folder):
        target = folder / f"{code}.crx.gz"
        target.write_bytes(gzip.compress(header.encode()))   # a header and no epochs
        return target, "BKG"
    out = job.measure(DAY, _stations()[:1], tmp_path / "nav.rnx", LEAP, _fake_solver(), fetch, tmp_path, periods=None)
    assert out["stations"][0]["problem"].startswith("the observation file's epochs could not be read")


def test_an_error_page_in_place_of_the_discontinuity_list_stops_the_run(monkeypatch, tmp_path):
    class Page:
        text = "<html><body>Service unavailable</body></html>"

        def raise_for_status(self):
            return None
    monkeypatch.setattr(job.requests, "get", lambda *a, **k: Page())
    monkeypatch.setattr(job, "navigation_text", lambda day: "    18    18  2185     7                    LEAP SECONDS\n")
    monkeypatch.setattr(job, "broadcast_source", lambda day: "BKG")
    monkeypatch.setattr(job.sys, "argv", ["cors_check.py", "--rnx2rtkp", "x", "--out-dir", str(tmp_path / "out"),
                                          "--day", "2026-12-20"])
    with pytest.raises(ValueError, match="not IGc20's discontinuity list"):
        job.main()
    assert not (tmp_path / "out").exists()


def test_a_full_run_writes_the_day_with_leap_seconds_and_the_discontinuity_list_wired_in(monkeypatch, tmp_path):
    """main() as the workflow runs it, with a stand-in solver: the published file has the fixture's known errors in
    the right UTC windows, which needs the nav file's 18 leap seconds and IGc20's discontinuity list passed through."""
    periods = cc.parse_solutions((FIX / "soln_IGc20_excerpt.snx").read_text())
    stations = tmp_path / "stations.csv"
    with open(stations, "w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=build.COLUMNS)
        writer.writeheader()
        writer.writerow({k: _stations()[0][k] for k in build.COLUMNS})
    monkeypatch.setattr(cs, "STATIONS_CSV", stations)
    monkeypatch.setattr(job, "navigation_text", lambda day: "    18    18  2185     7                    LEAP SECONDS\n")
    monkeypatch.setattr(job, "broadcast_source", lambda day: "BKG")
    monkeypatch.setattr(job, "_periods", lambda: periods)
    monkeypatch.setattr(job, "fetch_observations", _fake_fetch)
    monkeypatch.setattr(job, "rnx2rtkp", lambda binary: _fake_solver())
    leaps, measure = [], job.measure
    monkeypatch.setattr(job, "measure", lambda *a, **k: leaps.append(a[3]) or measure(*a, **k))
    monkeypatch.setattr(job.sys, "argv", ["cors_check.py", "--rnx2rtkp", "x", "--out-dir", str(tmp_path / "out"),
                                          "--day", "2026-12-20"])
    job.main()
    assert leaps == [18]
    payload = json.loads((tmp_path / "out" / "cors-2026-12-20.json").read_text())
    g = payload["stations"][0]["results"]["G"]
    assert (g["epochs_recorded"], g["epochs_solved"]) == (31, 29)        # 18 s: GPS 00:00:00 is 19 Dec in UTC
    assert g["windows"]["h50"][:2] == [1.5, 3.0] and g["windows"]["availability"][0] == round(28 / 30, 3)
    assert payload["navigation"] == {"file": "BRDC00IGS_R_20263540000_01D_MN.rnx", "from": "BKG"}


def test_the_solver_runs_single_point_one_constellation_at_a_time(monkeypatch):
    calls = []

    class Done:
        returncode, stdout, stderr = 0, "pos", ""
    monkeypatch.setattr(job.subprocess, "run", lambda args, **kw: calls.append((args, kw)) or Done())
    assert job.rnx2rtkp("/bin/rnx2rtkp")("obs.rnx", "nav.rnx", "I") == "pos"
    args, kw = calls[0]
    assert args == ["/bin/rnx2rtkp", "-p", "0", "-e", "-t", "-m", "5", "-sys", "I", "obs.rnx", "nav.rnx"]
    assert kw["timeout"] == cs.SOLVER_SECONDS
    Done.returncode, Done.stderr = 1, "no obs data"
    with pytest.raises(RuntimeError, match="exit 1: no obs data"):
        job.rnx2rtkp("/bin/rnx2rtkp")("obs.rnx", "nav.rnx", "G")


def test_a_constellation_the_receiver_does_not_record_is_no_data_not_zero_availability(tmp_path):
    """YELL's receiver records no BeiDou (20 Dec 2026): that says nothing about BeiDou, so it is never 0 %."""
    raw = hatanaka.decompress((FIX / "IISC00IND_R_20263540000_01D_30S_MO.crx.gz").read_bytes()).decode("ascii")
    head, body = raw.split("END OF HEADER", 1)
    body = "".join(line for line in body.splitlines(True) if not line.startswith("C"))

    def fetch(code, day, folder):
        target = folder / f"{code}.crx.gz"
        target.write_bytes(gzip.compress((head + "END OF HEADER" + body).encode()))
        return target, "BKG"
    solver = _fake_solver()
    out = job.measure(DAY, _stations()[:1], tmp_path / "nav.rnx", LEAP, solver, fetch, tmp_path, periods=None)
    results = out["stations"][0]["results"]
    assert results["C"] == {"no_data": "the station's receiver recorded no BeiDou satellite that day"}
    assert results["G"]["epochs_solved"] == 29 and "C" not in [letter for _, letter in solver.seen]


def test_one_bkg_timeout_does_not_skip_bkg_for_the_next_station(tmp_path, monkeypatch):
    """GA holds only the Asia-Pacific stations: were BKG dropped for the run, the others would read "no file"."""
    from scripts import orbit_record_gap as gap
    asked = []

    def get(address, timeout=60):
        asked.append(address)
        if len(asked) == 1:
            raise job.requests.Timeout("timed out")
        return b"file" if "bkg.bund.de" in address else None
    monkeypatch.setattr(gap, "_get", get)
    monkeypatch.setattr(gap, "_UNREACHABLE", {"BKG"})   # it did not answer for the navigation file either
    with pytest.raises(RuntimeError):
        job.fetch_observations("WTZR00DEU", DAY, tmp_path)
    assert job.fetch_observations("HRAO00ZAF", DAY, tmp_path)[1] == "BKG"


def test_a_cut_off_solver_line_is_one_constellations_problem(tmp_path):
    cut = "\n".join((FIX / "IISC_20261220_G.pos").read_text().splitlines()[:16])[:-90]
    out = job.measure(DAY, _stations()[:1], tmp_path / "nav.rnx", LEAP, lambda obs, nav, letter: cut, _fake_fetch,
                      tmp_path, periods=None)
    assert out["stations"][0]["results"]["G"]["no_data"].startswith("the solver failed")


def test_a_day_past_the_kept_ones_fails_instead_of_reporting_success():
    text = (ROOT / ".github" / "workflows" / "cors-check.yml").read_text()
    assert text.index('rm -f -- "$file"') < text.index('[ -e "cors-$DAY.json" ] ||') < text.index("git push --quiet --force")
