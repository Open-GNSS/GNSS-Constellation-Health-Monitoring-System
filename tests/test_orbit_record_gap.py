"""Orbit record gap report helpers use one row model for markdown, JSON and summary text."""
import gzip
import json
from datetime import date, datetime, timezone
from pathlib import Path

import numpy as np
import pytest
import requests
from skyfield.api import EarthSatellite
from skyfield.framelib import itrs

from data import celestrak
from evidence.settings import BROADCAST_HOURLY_SOURCE
from scripts import orbit_record_gap
from test_celestrak import IRNSS_1B

# A finished copy as the sources serve it: gzip, made after its day ended (BKG's 14 Dec 2026 file header).
FINISHED = gzip.compress((Path(__file__).resolve().parent / "fixtures" / "finished_copy_header_348.rnx").read_bytes())


ROWS = [
    {"satellite": "QZS-2", "signal_id": "J02", "record_epoch": "2026-10-18T00:00:00Z", "typical_km": 3.2, "largest_km": 41.0,
     "mostly": "ahead on its path", "note": "", "age_days": 0.5, "mean_longitude_deg": 139.74},
    {"satellite": "NavIC NVS-01", "signal_id": "I06", "record_epoch": None, "typical_km": None, "largest_km": None, "mostly": "",
     "note": "not in the day's broadcast file", "age_days": None, "mean_longitude_deg": None},
    {"satellite": "BeiDou-3 G8", "signal_id": "C58", "record_epoch": None, "typical_km": None, "largest_km": None, "mostly": "",
     "note": "not in the day's broadcast file", "age_days": None, "mean_longitude_deg": None},
]


def test_summary_words_cover_typical_worst_and_not_in_broadcast():
    said = orbit_record_gap.summary(ROWS)

    assert said == "3 satellites: orbit records off by 3.2 km typical, worst 41.0 km (QZS-2); 2 not in the broadcast file"


def test_json_payload_has_only_the_public_row_shape():
    payload = orbit_record_gap.json_payload(date(2026, 10, 17), "2026-10-18T06:00:00Z", ROWS)

    assert payload == {
        "day": "2026-10-17",
        "checked": "2026-10-18T06:00:00Z",
        "satellites": [
            {"satellite": "QZS-2", "signal_id": "J02", "record_epoch": "2026-10-18T00:00:00Z", "typical_km": 3.2,
             "largest_km": 41.0, "mostly": "ahead on its path", "note": "", "fitted_km": None},
            {"satellite": "NavIC NVS-01", "signal_id": "I06", "record_epoch": None, "typical_km": None, "largest_km": None,
             "mostly": "", "note": "not in the day's broadcast file", "fitted_km": None},
            {"satellite": "BeiDou-3 G8", "signal_id": "C58", "record_epoch": None, "typical_km": None, "largest_km": None,
             "mostly": "", "note": "not in the day's broadcast file", "fitted_km": None},
        ],
    }


def test_markdown_table_matches_the_existing_format_for_the_same_rows():
    text = orbit_record_gap.markdown_report(date(2026, 10, 17), 18, ROWS)

    expected = """# How far off each orbit record is, 2026-10-17

Gap = distance between where the orbit record nearest in time (rolled to the moment with SGP4) puts the satellite and where its own broadcast orbit puts it, every 15 minutes over the day (UTC) that a broadcast record covers. Along: + means the satellite is ahead of where the record says. Broadcast orbits are good to metres; a gap of kilometres is the record's.

| Satellite | Signal ID | Record from | Days between record and last sample | Typical gap | Largest gap | Mostly | Mean longitude (broadcast) | Yesterday's fitted record |
|---|---|---|---|---|---|---|---|---|
| QZS-2 | J02 | 18 Oct 00:00 | 0.5 days | 3.2 km | 41.0 km | ahead on its path | 139.74° |  |
| NavIC NVS-01 | I06 | | | | | not in the day's broadcast file | |  |
| BeiDou-3 G8 | C58 | | | | | not in the day's broadcast file | |  |

Broadcast file: IGS merged navigation file for the day, GPS - UTC = 18 s from its header. Orbit records: the orbit history plus CelesTrak's newest."""
    assert text == expected


def test_write_json_writes_the_public_payload(tmp_path):
    out = tmp_path / "gap.json"
    orbit_record_gap.write_json(out, date(2026, 10, 17), "2026-10-18T06:00:00Z", ROWS)

    assert json.loads(out.read_text())["satellites"][0]["satellite"] == "QZS-2"


ONE_SOURCE = (("First", "https://first.example/{year}/{doy:03d}/BRDC00IGS_R_{year}{doy:03d}0000_01D_MN.rnx.gz"),)
TWO_SOURCES = (("First", "https://first.example/{year}/{doy:03d}.gz"),
               ("Second", "https://second.example/{year}/{doy:03d}.gz"))


class _Reply:
    def __init__(self, status_code, content=b""):
        self.status_code, self.content = status_code, content

    def raise_for_status(self):
        if self.status_code >= 400:
            raise __import__("requests").HTTPError(str(self.status_code))


def _one_source(monkeypatch, tmp_path):
    monkeypatch.setattr(orbit_record_gap, "SAVED", tmp_path)
    monkeypatch.setattr(orbit_record_gap, "_UNREACHABLE", set())
    monkeypatch.setattr(orbit_record_gap, "BROADCAST_SOURCES", ONE_SOURCE)


def test_the_newest_day_falls_back_when_yesterdays_file_is_not_there_yet(monkeypatch, tmp_path):
    import requests
    _one_source(monkeypatch, tmp_path)
    asked = []

    def get(url, timeout):
        asked.append(url)
        return _Reply(404) if "2980000" in url else _Reply(200, FINISHED)

    monkeypatch.setattr(requests, "get", get)
    assert orbit_record_gap.newest_day(date(2026, 10, 26)) == date(2026, 10, 24)
    assert len(asked) == 2
    assert orbit_record_gap._saved(date(2026, 10, 24)).read_bytes() == FINISHED


def test_rows_for_day_fills_every_field_the_report_json_and_dashboard_read(monkeypatch):
    from datetime import datetime, timezone
    used = datetime(2026, 10, 24, 22, 0, tzinfo=timezone.utc)
    sample = lambda km, at: (km, km, 0.1, 0.0, 55.0, at)   # gap, along, cross, radial, longitude, UTC
    monkeypatch.setattr(orbit_record_gap, "navigation_text", lambda day, file=None: "text")
    monkeypatch.setattr(orbit_record_gap, "leap_seconds", lambda text: 18)
    monkeypatch.setattr(orbit_record_gap, "read_navigation", lambda text: {"I02": ["record"]})
    monkeypatch.setattr(orbit_record_gap, "read_status", lambda text: {
        "I02": {"health": 0, "accuracy_m": 3.1, "iod": 3, "newest": datetime(2026, 10, 24, 12, 0)}})
    monkeypatch.setattr(orbit_record_gap, "time_corrections", lambda text: {"GPUT": -1.86e-9})
    monkeypatch.setattr(orbit_record_gap, "read_glonass", lambda text: {})
    monkeypatch.setattr(orbit_record_gap, "tracked", lambda day: [("I002", "IRNSS-1B", 39635, "I02"),
                                                                  ("I003", "IRNSS-1C", 40269, "I03")])
    monkeypatch.setattr(orbit_record_gap, "orbit_records", lambda norads, now: {39635: ["record"]})
    monkeypatch.setattr(orbit_record_gap, "broadcast_samples", lambda broadcast, signal_id, leap, day: [])
    monkeypatch.setattr(orbit_record_gap, "compare", lambda positions, records: ([sample(2.0, used), sample(4.0, used)], used))

    rows, leap, checked, corrections = orbit_record_gap.rows_for_day(date(2026, 10, 24), now=datetime(2026, 10, 26, 6, tzinfo=timezone.utc))

    assert leap == 18 and checked == "2026-10-26T06:00:00Z"
    measured, missing = rows
    assert measured["record_epoch"] == "2026-10-24T22:00:00Z" and measured["typical_km"] == 3.0
    assert measured["largest_km"] == 4.0 and measured["mostly"] == "ahead on its path" and measured["age_days"] == 0.0
    assert measured["health"] == 0 and measured["accuracy_m"] == 3.1
    assert measured["broadcast_newest"] == "2026-10-24T12:00:00"
    assert missing["note"] == "not in the day's broadcast file" and missing["typical_km"] is None
    assert orbit_record_gap.json_payload(date(2026, 10, 24), checked, rows)["satellites"][0]["typical_km"] == 3.0


def test_a_probe_that_fails_tries_the_day_before(monkeypatch, tmp_path):
    import requests
    _one_source(monkeypatch, tmp_path)

    def get(url, timeout):
        if "2980000" in url:
            raise requests.HTTPError("500 blip")
        return _Reply(200, FINISHED)

    monkeypatch.setattr(requests, "get", get)
    assert orbit_record_gap.newest_day(date(2026, 10, 26)) == date(2026, 10, 24)


def test_the_file_comes_from_the_next_source_when_the_first_times_out(monkeypatch, tmp_path):
    import gzip
    import requests
    monkeypatch.setattr(orbit_record_gap, "SAVED", tmp_path)
    monkeypatch.setattr(orbit_record_gap, "_UNREACHABLE", set())
    monkeypatch.setattr(orbit_record_gap, "BROADCAST_SOURCES", (
        ("First", "https://first.example/{year}/{doy:03d}.gz"), ("Second", "ftp://second.example/{year}/{doy:03d}.gz")))
    asked = []

    def get(url, timeout):
        asked.append(url)
        raise requests.ConnectTimeout("Connection to first.example timed out. (connect timeout=60)")

    class FtpReply:
        def __enter__(self):
            return self

        def __exit__(self, *_):
            return False

        def read(self):
            return gzip.compress(b"     3.04           N: GNSS NAV DATA")

    def urlopen(url, timeout):
        asked.append(url)
        return FtpReply()

    monkeypatch.setattr(requests, "get", get)
    monkeypatch.setattr(orbit_record_gap.urllib.request, "urlopen", urlopen)
    day = date(2026, 11, 18)

    assert orbit_record_gap.navigation_text(day) == "     3.04           N: GNSS NAV DATA"
    assert orbit_record_gap.broadcast_source(day) == "Second"
    assert orbit_record_gap.json_payload(day, "2026-11-19T06:00:00Z", [], source="Second")["broadcast_from"] == "Second"
    orbit_record_gap.download(date(2026, 11, 17))   # the source that timed out is not asked again in this run
    assert [url.split("/")[2] for url in asked] == ["first.example", "second.example", "second.example"]


@pytest.mark.parametrize("fault", [requests.ConnectTimeout("timed out"), requests.ConnectionError("refused"),
                                   _Reply(503, b"an error page")], ids=["timeout", "refused", "503"])
def test_any_fault_at_the_first_source_leaves_the_second_to_give_the_file(monkeypatch, fault):
    """The coverage and position-error jobs read their files through this one."""
    monkeypatch.setattr(orbit_record_gap, "_UNREACHABLE", set())

    asked = []

    def get(url, timeout):
        asked.append(url.split("/")[2])
        if asked[-1] == "second.example":
            return _Reply(200, b"the file")
        if isinstance(fault, Exception):
            raise fault
        return fault

    monkeypatch.setattr(requests, "get", get)
    assert orbit_record_gap.fetch_first(TWO_SOURCES, year=2026, doy=351) == ("Second", b"the file")
    assert asked == ["first.example", "second.example"]


def test_no_source_giving_the_file_says_what_each_one_answered(monkeypatch, tmp_path):
    import pytest
    import requests
    _one_source(monkeypatch, tmp_path)
    monkeypatch.setattr(requests, "get", lambda url, timeout: _Reply(404))
    with pytest.raises(RuntimeError, match="for 2026-11-18. First: no such file yet"):
        orbit_record_gap.navigation_text(date(2026, 11, 18))
    assert orbit_record_gap.broadcast_source(date(2026, 10, 1)) == "First"   # a copy saved before sources were noted


def test_an_early_copy_is_rejected_and_the_next_finished_copy_is_saved(monkeypatch, tmp_path):
    monkeypatch.setattr(orbit_record_gap, "SAVED", tmp_path)
    monkeypatch.setattr(orbit_record_gap, "_UNREACHABLE", set())
    monkeypatch.setattr(orbit_record_gap, "BROADCAST_SOURCES", TWO_SOURCES)
    early = gzip.compress((Path(__file__).resolve().parent / "fixtures" / "early_copy_header_348.rnx").read_bytes())
    finished = gzip.compress((Path(__file__).resolve().parent / "fixtures" / "finished_copy_header_348.rnx").read_bytes())

    def get(url, timeout=60):
        return early if "first.example" in url else finished

    monkeypatch.setattr(orbit_record_gap, "_get", get)
    day = date(2026, 12, 14)
    source = orbit_record_gap.download(day)

    assert source == "Second"
    assert orbit_record_gap._saved(day).read_bytes() == finished
    assert orbit_record_gap.broadcast_source(day) == "Second"


def test_newest_day_skips_yesterday_when_only_an_early_copy_exists(monkeypatch, tmp_path):
    monkeypatch.setattr(orbit_record_gap, "SAVED", tmp_path)
    monkeypatch.setattr(orbit_record_gap, "_UNREACHABLE", set())
    monkeypatch.setattr(orbit_record_gap, "BROADCAST_SOURCES", ONE_SOURCE)
    early = gzip.compress((Path(__file__).resolve().parent / "fixtures" / "early_copy_header_348.rnx").read_bytes())
    finished = gzip.compress((Path(__file__).resolve().parent / "fixtures" / "finished_copy_header_348.rnx").read_bytes())

    def get(url, timeout=60):
        if "/348/" in url:
            return early
        if "/347/" in url:
            return finished
        return None

    monkeypatch.setattr(orbit_record_gap, "_get", get)

    assert orbit_record_gap.newest_day(date(2026, 12, 15)) == date(2026, 12, 13)
    assert orbit_record_gap._saved(date(2026, 12, 13)).read_bytes() == finished


def test_a_day_igs_never_posted_comes_from_bkgs_hourly_copy(monkeypatch, tmp_path):
    """IGS's file for 23 to 26 Dec 2026 never came, and for 27 and 28 Dec only a part-day copy: every run from
    26 Dec 06:00 UTC failed. BKG's hourly copy had all six days, stamped "UTC" where IGS's says "GMT"."""
    monkeypatch.setattr(orbit_record_gap, "SAVED", tmp_path)
    monkeypatch.setattr(orbit_record_gap, "_UNREACHABLE", set())
    part_day = gzip.compress(b"MergeMNfile.tcl     IGS                 20261228 134357 GMT PGM / RUN BY / DATE\n")
    hourly = lambda stamp: gzip.compress(   # noqa: E731
        f"GR50 V4.80          BKG Frankfurt       {stamp} UTC PGM / RUN BY / DATE\n".encode())
    asked = []

    def get(url, timeout=60):
        asked.append(url)
        if "BRDC00WRD_R" not in url:
            return part_day if "/362/" in url else None
        return hourly("20261229 052015" if "/362/" in url else "20261227 210000")   # 27 Dec's: made before its day ended

    monkeypatch.setattr(orbit_record_gap, "_get", get)
    day = date(2026, 12, 28)
    assert orbit_record_gap.newest_day(date(2026, 12, 29)) == day
    assert orbit_record_gap.broadcast_source(day) == BROADCAST_HOURLY_SOURCE[0]
    assert ["BRDC00IGS_R" in url for url in asked] == [True, True, False]   # both IGS copies first
    with pytest.raises(RuntimeError, match="BKG hourly copy: early copy .2026-12-27 21:00:00 UTC, before day end"):
        orbit_record_gap.download(date(2026, 12, 27))


def test_a_satellite_the_hourly_copy_heard_once_all_day_is_not_in_it(monkeypatch, tmp_path):
    """24 Dec 2026: one message each named C56 (its own of the day before) and I06, silent for months, whose every angle
    was the same number. They put two satellites 31,000 and 43,000 km from their orbit records. IGS's merge leaves such
    messages out; BKG's hourly copy does not. Every satellite really heard that week sent six or more."""
    monkeypatch.setattr(orbit_record_gap, "SAVED", tmp_path)
    message = lambda name, hour, number="1": f"{name} 2026 12 24 {hour:02d} 00 00 {number}\n      {number}\n"   # noqa: E731
    head, real = "    18    LEAP SECONDS\n    END OF HEADER\n", message("I02", 1) + message("I02", 3)
    text = head + real + message("I06", 1) + message("C56", 7) + message("C56", 7, "2")   # C56's one, from two stations
    day = date(2026, 12, 24)
    orbit_record_gap._saved(day).write_bytes(gzip.compress(text.encode()))
    for source, held in ((BROADCAST_HOURLY_SOURCE[0], head + real), ("BKG", text)):
        orbit_record_gap._saved(day, ".source").write_text(source + "\n")
        assert orbit_record_gap.navigation_text(day) == held


def test_the_report_names_the_file_it_read():
    said = orbit_record_gap.markdown_report(date(2026, 12, 28), 18, [], BROADCAST_HOURLY_SOURCE[0])
    assert "Broadcast file: BKG hourly copy" in said and "IGS merged" not in said
    assert "Broadcast file: IGS merged navigation file for the day" in orbit_record_gap.markdown_report(
        date(2026, 12, 22), 18, [], "ESA GSSC")


def test_fitted_json_payload_has_the_fitted_row_shape_for_one_satellite(monkeypatch):
    nav = """\
     3.04           N: GNSS NAV DATA    M: MIXED            RINEX VERSION / TYPE
    18    18  1929     7                                    LEAP SECONDS
                                                            END OF HEADER
G05 2026 10 17 12 00 00-2.374444156890E-04-2.273736754430E-13 0.000000000000E+00
     7.900000000000E+01-3.321875000000E+01 4.205175162420E-09 1.338709451310E+00
    -1.775100827220E-06 5.256904172710E-03 4.507601261140E-06 5.153579437260E+03
     5.616000000000E+05-5.960464477540E-08 5.470402803660E-02-6.891787052150E-08
     9.824780880420E-01 3.054062500000E+02 1.514884101050E+00-7.996404510920E-09
     3.821587755900E-11 1.000000000000E+00 2.440000000000E+03 0.000000000000E+00
     2.000000000000E+00 0.000000000000E+00-1.024454832080E-08 7.900000000000E+01
     5.544180000000E+05 4.000000000000E+00
"""
    monkeypatch.setattr(orbit_record_gap, "tracked", lambda day: [("G005", "NAVSTAR 5", 56564, "G05")])
    monkeypatch.setattr(orbit_record_gap, "cospar_ids", lambda: {"G005": "2023-066A"})
    monkeypatch.setattr(orbit_record_gap, "broadcast_samples",
                        lambda broadcast, signal_id, leap, day: [(day.isoformat(), [0, 0, 0])] * 12)
    row = {"EPOCH": "2026-10-17T23:45:00.000000", "TLE_LINE1": "1 56564U 23066A   26290.98958333  .00000000  00000-0  00000+0 0  9999",
           "TLE_LINE2": "2 56564   0.4517   8.1717 0005748 207.1120 307.4819  1.00268485    02"}
    monkeypatch.setattr(orbit_record_gap, "fit_orbit",
                        lambda samples, norad, object_id, name: (row, 0.12))

    rows = orbit_record_gap.fitted_satellites(date(2026, 10, 17), nav, "2026-10-18T06:00:00Z")

    assert orbit_record_gap.fitted_json_payload(date(2026, 10, 17), "2026-10-18T06:00:00Z", rows) == {
        "day": "2026-10-17",
        "checked": "2026-10-18T06:00:00Z",
        "satellites": [{"satellite": "NAVSTAR 5", "signal_id": "G05", "norad": 56564,
                        "fit_km": 0.12, "row": row}],
    }


def _on_track(row, utc, shift_km=0.0):
    """(utc, Earth-fixed xyz km) where the orbit record puts its satellite, pushed `shift_km` away from the Earth."""
    ts = orbit_record_gap._ts
    at = EarthSatellite(row["TLE_LINE1"], row["TLE_LINE2"], ts=ts).at(ts.from_datetime(utc))
    guess = at.position.km * (1 + shift_km / np.linalg.norm(at.position.km))
    return utc, itrs.rotation_at(ts.from_datetime(utc)) @ guess   # inertial -> Earth-fixed, as compare undoes it


def test_the_gap_is_how_far_each_broadcast_position_is_from_where_the_record_puts_the_satellite():
    row = celestrak.as_history_row(IRNSS_1B)
    epoch = datetime(2026, 10, 7, 23, 9, 31, tzinfo=timezone.utc)
    record = (epoch, row["TLE_LINE1"], row["TLE_LINE2"])
    moments = [datetime(2026, 10, 8, 0, 15, tzinfo=timezone.utc), datetime(2026, 10, 8, 0, 45, tzinfo=timezone.utc)]

    exact, _ = orbit_record_gap.compare([_on_track(row, m) for m in moments], [record])
    off, _ = orbit_record_gap.compare([_on_track(row, m, shift_km=5.0) for m in moments], [record])

    assert max(s[0] for s in exact) < 1e-3   # on the track: no gap
    assert all(abs(s[0] - 5.0) < 0.01 and abs(s[3] - 5.0) < 0.01 for s in off)   # 5 km, all of it radial
    assert orbit_record_gap.compare([_on_track(row, moments[0])], []) == ([], None)   # no orbit record: nothing to compare


def test_a_glonass_satellite_is_compared_at_the_moments_its_own_records_give(monkeypatch):
    used = datetime(2026, 10, 24, 22, 0, tzinfo=timezone.utc)
    at_0015, at_0045 = datetime(2026, 10, 24, 0, 15, tzinfo=timezone.utc), datetime(2026, 10, 24, 0, 45, tzinfo=timezone.utc)
    seen = []

    def compare(positions, records):
        seen.append([utc for utc, _ in positions])
        return [(2.0, 2.0, 0.1, 0.0, 55.0, used)] * 2, used

    monkeypatch.setattr(orbit_record_gap, "navigation_text", lambda day, file=None: "text")
    monkeypatch.setattr(orbit_record_gap, "leap_seconds", lambda text: 18)
    monkeypatch.setattr(orbit_record_gap, "read_navigation", lambda text: {})
    monkeypatch.setattr(orbit_record_gap, "read_status", lambda text: {
        "R01": {"health": 0, "accuracy_m": 2.0, "iod": 0, "newest": datetime(2026, 10, 24, 12, 0)}})
    monkeypatch.setattr(orbit_record_gap, "time_corrections", lambda text: {})
    monkeypatch.setattr(orbit_record_gap, "read_glonass", lambda text: {
        "R01": {at_0045: (1.0, 2.0, 3.0), at_0015: (4.0, 5.0, 6.0), datetime(2026, 10, 23, 23, 45, tzinfo=timezone.utc): (7.0, 8.0, 9.0)}})
    monkeypatch.setattr(orbit_record_gap, "tracked", lambda day: [("R001", "COSMOS 2620", 99999, "R01")])
    monkeypatch.setattr(orbit_record_gap, "orbit_records", lambda norads, now: {99999: ["record"]})
    monkeypatch.setattr(orbit_record_gap, "compare", compare)

    (row,), *_ = orbit_record_gap.rows_for_day(date(2026, 10, 24), now=datetime(2026, 10, 26, 6, tzinfo=timezone.utc))

    assert seen == [[at_0015, at_0045]]   # that day's records only, in time order
    assert row["typical_km"] == 2.0 and "not compared" not in row["note"] and row["note"] == ""


def test_every_tracked_satellite_the_registry_lists_is_checked_including_one_still_a_sighting():
    """NVS-03 joined the tracked list as a sighting (I-101228, in sightings.csv). Reading satellites.csv alone made
    the daily check fail on it with a KeyError from 6 Nov 2026, so the broadcast checks stopped updating."""
    from datetime import date

    from evidence.registry_tables import read_table

    names = {name for _, name, _, _ in orbit_record_gap.tracked(date(2026, 11, 8))}
    listed = {row["svn"] for row in read_table("satellites.csv") + read_table("sightings.csv")}
    expected = {row["dashboard_name"] for row in read_table("dashboard_satellites.csv") if row["svn"] in listed}

    assert names == expected and "NVS-03" in names
    # NVS-03 was a sighting (I-101228) until the IGS file listed it as I012 on 29 Nov 2026: look it up by name.
    svn = next(row["svn"] for row in read_table("dashboard_satellites.csv") if row["dashboard_name"] == "NVS-03")
    assert orbit_record_gap.cospar_ids()[svn] == "2026-245A"


def test_a_rows_clock_is_published_and_a_row_without_one_has_no_clock_key():
    clock = {"records": 14, "drift_ns_per_day": 864.0, "typical_step_ns": 0.2, "largest_step_ns": 1.1}
    payload = orbit_record_gap.json_payload(date(2026, 10, 17), "2026-10-18T06:00:00Z", [{**ROWS[0], "clock": clock}, ROWS[1]])

    assert payload["satellites"][0]["clock"] == clock and "clock" not in payload["satellites"][1]
