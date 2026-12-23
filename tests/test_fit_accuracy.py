"""Fitted-record accuracy as it ages: the distance measured, the satellite-days left out, and the pooled numbers."""
import json
from datetime import date, datetime, timedelta, timezone

import numpy as np
import pytest
from skyfield.api import EarthSatellite, load
from skyfield.framelib import itrs

from analysis import fit_accuracy
from scripts import fit_accuracy as job

# BeiDou-3 G4 (GEO), as in tests/test_orbit_fit.py
TLE = ("1 56564U 23066A   26292.31455302 -.00000278  00000-0  00000+0 0  9994",
       "2 56564   0.4524   8.1520 0005748 207.1566  65.7354  1.00267984 12639")
ROW = {"TLE_LINE1": TLE[0], "TLE_LINE2": TLE[1], "MEAN_MOTION": "1.00267984", "INCLINATION": "0.4524",
       "EPOCH": "2026-10-19T07:32:57.000000"}
_ts = load.timescale()


def _positions(day, shift_km=0.0, count=96):
    """Earth-fixed positions the record itself gives every 15 minutes of `day`, moved shift_km along x (inertial)."""
    satellite = EarthSatellite(*TLE, ts=_ts)
    out = []
    for step in range(count):
        utc = datetime.combine(day, datetime.min.time(), timezone.utc) + timedelta(minutes=15 * step)
        t = _ts.from_datetime(utc)
        inertial = satellite.at(t).position.km + np.array([shift_km, 0.0, 0.0])
        out.append((utc, itrs.rotation_at(t) @ inertial))
    return out


def _fit_file(day, note=None, signal_id="C59"):
    entry = {"satellite": "BeiDou-3 G4", "signal_id": signal_id, "norad": 56564}
    entry |= {"note": note} if note else {"fit_km": 0.5, "row": ROW}
    return {"day": day.isoformat(), "satellites": [entry]}


D = date(2026, 10, 20)


def test_the_distance_is_zero_on_the_record_itself_and_the_shift_when_moved():
    assert max(fit_accuracy.errors_km(ROW, _positions(D))) < 1e-6
    assert fit_accuracy.errors_km(ROW, _positions(D, shift_km=2.0)) == pytest.approx([2.0] * 96, abs=1e-6)
    assert fit_accuracy.errors_km({"TLE_LINE1": "broken"}, _positions(D)) is None


def test_orbit_class_is_the_dashboards_geo_igso_qzo_rule_or_meo():
    assert fit_accuracy.orbit_class(ROW, "BeiDou") == "GEO"
    assert fit_accuracy.orbit_class({"MEAN_MOTION": "1.0027", "INCLINATION": "6.99"}, "NavIC") == "GEO"   # IRNSS-1C
    assert fit_accuracy.orbit_class({"MEAN_MOTION": "1.0027", "INCLINATION": "55.1"}, "BeiDou") == "IGSO"
    assert fit_accuracy.orbit_class({"MEAN_MOTION": "1.0027", "INCLINATION": "41.0"}, "QZSS") == "QZO"
    assert fit_accuracy.orbit_class({"MEAN_MOTION": "2.0056", "INCLINATION": "55.0"}, "GPS") == "MEO"


def _measure(fits, shift_km=1.0):
    day = D + timedelta(days=2)
    return fit_accuracy.measure(day, fits, {56564: _positions(day, shift_km)}, {56564: "C59"}, (1, 2), "now")["comparisons"]


def test_records_one_and_two_days_old_are_measured_against_the_check_day():
    fits = {D + timedelta(days=k): _fit_file(D + timedelta(days=k)) for k in range(3)}
    entries = _measure(fits)
    assert [(entry["fitted_day"], entry["age_days"]) for entry in entries] == [("2026-10-21", 1), ("2026-10-20", 2)]
    assert entries[0]["errors_km"] == [1.0] * 96
    assert entries[0]["constellation"] == "BeiDou" and entries[0]["orbit_class"] == "GEO"


def test_a_refused_fit_between_is_a_burn_and_a_missing_day_cannot_rule_one_out():
    fits = {D: _fit_file(D), D + timedelta(days=1): _fit_file(D + timedelta(days=1), "did not fit within 5 km"),
            D + timedelta(days=2): _fit_file(D + timedelta(days=2))}
    two_days = [entry for entry in _measure(fits) if entry["age_days"] == 2][0]
    assert "errors_km" not in two_days and "refused (a burn inside the day)" in two_days["excluded"]

    fits[D + timedelta(days=1)] = None
    two_days = [entry for entry in _measure(fits) if entry["age_days"] == 2][0]
    assert two_days["excluded"] == "no fit on 2026-10-21 to rule out a burn"
    day = D + timedelta(days=2)
    payload = fit_accuracy.measure(day, fits, {56564: _positions(day)}, {56564: "C59"}, (1, 2), "")
    assert payload["fitted_days_missing"] == ["2026-10-21"]                # its records are named missing, not left out
    assert fit_accuracy.summed([payload], [], {}, "")["fitted_days_missing"] == ["2026-10-21"]


def test_a_record_fitted_to_a_signal_the_registry_later_gives_another_satellite_is_left_out_when_pooled():
    # COSMOS 2456 and 2475 swapped R01 and R26 on 23 Nov 2026; the registry learned it a week later (#315), after
    # the day's file was measured: the check is made when pooling, so a swap learned later still takes the day out
    fits = {D + timedelta(days=k): _fit_file(D + timedelta(days=k), signal_id="C59") for k in range(3)}
    day = {"day": "2026-10-22", "comparisons": _measure(fits)}
    assert day["comparisons"][0]["signal_id"] == day["comparisons"][0]["check_signal_id"] == "C59"
    as_then = {when: {56564: "C59"} for when in ("2026-10-20", "2026-10-21", "2026-10-22")}
    pooled = fit_accuracy.summed([day], [], as_then, "")
    assert pooled["excluded"] == [] and pooled["constellations"][0]["ages"]["1"]["samples"] == 96
    learned = fit_accuracy.summed([day], [], {**as_then, "2026-10-21": {56564: "C60"}}, "")     # fitted under it
    assert [item["age_days"] for item in learned["excluded"]] == [1]
    assert learned["excluded"][0]["reason"] == ("fitted to C59; the registry now gives this satellite C60 on 2026-10-21 "
                                                "(a swap it learned later)")
    # the R01/R26 case: the swap came at 22:26 on the fitted day, so that day still reads the old ID at noon, but the
    # check day's positions were read under the old ID: both comparisons go
    learned = fit_accuracy.summed([day], [], {**as_then, "2026-10-22": {56564: "C60"}}, "")
    assert [item["age_days"] for item in learned["excluded"]] == [1, 2]
    assert learned["excluded"][0]["reason"].startswith("compared with C59; the registry now gives this satellite C60 on 2026-10-22")


def _day(check, comparisons):
    return {"day": check, "comparisons": comparisons}


def _entry(fitted_day, age, errors, satellite="NAVSTAR 70", constellation="GPS", kind="MEO"):
    return {"satellite": satellite, "norad": satellite, "signal_id": "G06", "check_signal_id": "G06",
            "constellation": constellation,
            "orbit_class": kind, "fitted_day": fitted_day, "age_days": age, "errors_km": errors}


def _registry(days):
    """The registry agreeing with every entry: each satellite still holds the signal it was fitted to and read under."""
    out = {}
    for day in days:
        for entry in day["comparisons"]:
            out.setdefault(entry["fitted_day"], {})[entry["norad"]] = entry["signal_id"]
            out.setdefault(day["day"], {})[entry["norad"]] = entry["check_signal_id"]
    return out


def test_pooled_numbers_are_over_every_sample_and_name_their_days():
    days = [_day("2026-12-02", [_entry("2026-12-01", 1, [0.1, 0.2, 0.3])]),
            _day("2026-12-03", [_entry("2026-12-02", 1, [0.4, 0.5])])]
    payload = fit_accuracy.summed(days, [], _registry(days), "now")
    (gps,) = payload["constellations"]            # one orbit class: no separate MEO row
    stats = gps["ages"]["1"]
    assert stats["median_km"] == 0.3 and stats["max_km"] == 0.5 and stats["samples"] == 5
    assert stats["p95_km"] == pytest.approx(np.percentile([0.1, 0.2, 0.3, 0.4, 0.5], 95), abs=1e-3)
    assert stats["satellite_days"] == 2 and stats["check_days"] == ["2026-12-02", "2026-12-03"]
    assert payload["check_days"] == ["2026-12-02", "2026-12-03"]


def test_a_burn_found_later_takes_out_every_span_it_touches_and_nothing_else():
    utc = timezone.utc
    burn = ("NAVSTAR 70", datetime(2026, 12, 3, 23, 45, tzinfo=utc), datetime(2026, 12, 4, 23, 45, tzinfo=utc),
            "the daily fitted records")
    days = [_day("2026-12-04", [_entry("2026-12-03", 1, [38.0])]),     # across the burn
            _day("2026-12-05", [_entry("2026-12-04", 1, [11.0])]),     # fitted on the day of the burn
            _day("2026-12-06", [_entry("2026-12-05", 1, [0.2])])]      # after it
    payload = fit_accuracy.summed(days, [burn], _registry(days), "now")
    assert [item["check_day"] for item in payload["excluded"]] == ["2026-12-04", "2026-12-05"]
    assert payload["excluded"][0]["reason"] == "a burn in the daily fitted records between 03 Dec 23:45 and 04 Dec 23:45 UTC"
    assert payload["constellations"][0]["ages"]["1"]["max_km"] == 0.2


def test_beidou_gets_a_row_per_orbit_class_beside_its_whole():
    days = [_day("2026-12-02", [_entry("2026-12-01", 1, [1.6], "BeiDou-3 G4", "BeiDou", "GEO"),
                                _entry("2026-12-01", 1, [0.2], "BeiDou-3 M1", "BeiDou", "MEO")])]
    rows = {(row["constellation"], row["orbit_class"]) for row in fit_accuracy.summed(days, [], _registry(days), "now")["constellations"]}
    assert rows == {("BeiDou", "all"), ("BeiDou", "GEO"), ("BeiDou", "MEO")}


def test_a_step_in_the_daily_fitted_records_is_found_as_a_burn(tmp_path):
    for k in range(12):
        day = date(2026, 12, 1) + timedelta(days=k)
        sma = 26561.6 + 0.01 * k - (3.1 if k >= 6 else 0.0)        # NAVSTAR 70 lost 3.1 km on 7 Dec in this series
        row = {"EPOCH": f"{day.isoformat()}T23:45:00.000000", "SEMIMAJOR_AXIS": str(sma), "INCLINATION": "56.40"}
        (tmp_path / f"{day.isoformat()}.json").write_text(json.dumps(
            {"day": day.isoformat(), "satellites": [{"satellite": "NAVSTAR 70", "norad": 1, "row": row}]}))
    found = job.fitted_burns(tmp_path)
    assert [(name, start.date().isoformat(), end.date().isoformat()) for name, start, end, _ in found] == \
        [("NAVSTAR 70", "2026-12-06", "2026-12-07")]


def test_a_gps_step_under_the_history_threshold_is_still_a_burn_in_the_fitted_series(tmp_path):
    for k in range(12):                                             # NAVSTAR 78 gained 1.47 km on 30 Oct 2026
        day = date(2026, 10, 24) + timedelta(days=k)
        sma = 26559.57 + 0.005 * k + 0.003 * (-1) ** k + (1.47 if k >= 6 else 0.0)   # with its few metres of noise
        row = {"EPOCH": f"{day.isoformat()}T23:45:00.000000", "SEMIMAJOR_AXIS": str(sma), "INCLINATION": "55.56"}
        (tmp_path / f"{day.isoformat()}.json").write_text(json.dumps(
            {"day": day.isoformat(), "satellites": [{"satellite": "NAVSTAR 78", "norad": 1, "row": row}]}))
    assert [end.date().isoformat() for _, _, end, _ in job.fitted_burns(tmp_path)] == ["2026-10-30"]


def test_the_window_keeps_the_newest_check_days(tmp_path):
    for day in ("2026-09-01", "2026-12-01", "2026-12-20"):
        (tmp_path / f"{day}.json").write_text(json.dumps({"day": day, "comparisons": []}))
    assert [payload["day"] for payload in job.days_in(tmp_path, 90)] == ["2026-12-01", "2026-12-20"]
