"""How far a fitted orbit record (analysis/orbit_fit.py) is from the broadcast orbit one, two and three days on.

The record fitted to day D's broadcast positions is rolled with SGP4 to every broadcast position of day D + k
(the same source the fit used, every 15 minutes; GLONASS every 30) and the 3D distance is kept, in km.
`measure` does one check day; `summed` pools the check days into median, 95th percentile and largest per age.

A burn between D and D + k is not fit error, so that satellite-day is left out, with the reason: when a day in
(D, D + k] has its own fit refused (a burn inside the day breaks a single-arc fit, analysis/orbit_fit.py), when such
a day has no fit to tell (a burn cannot be ruled out), or when the burn detector (analysis/maneuver_detection.py, as
analysis/history_run.py runs it) puts a burn in that span, run on the orbit history and on the daily fitted records:
a step in semi-major axis or inclination between two days' fits is a burn the single-day fit absorbed.
"""
import csv
from datetime import datetime, time, timedelta, timezone
from pathlib import Path

import numpy as np
from skyfield.api import EarthSatellite, load
from skyfield.framelib import itrs

from analysis.score_rules import orbit_type

_ts = load.timescale()
_LETTERS = Path(__file__).resolve().parent.parent / "registry" / "constellations.csv"


def constellation(signal_id):
    """'GPS', 'BeiDou', ... from a signal ID's first letter (registry/constellations.csv), or '' when unknown."""
    with open(_LETTERS, newline="") as handle:
        letters = {row["svn_letter"]: row["constellation"] for row in csv.DictReader(handle)}
    return letters.get((signal_id or " ")[0], "")


def orbit_class(row, name):
    """MEO, or for one revolution a sidereal day the dashboard's own GEO / IGSO / QZO (analysis/score_rules.py)."""
    if abs(float(row["MEAN_MOTION"]) - 1.0027) > 0.05:
        return "MEO"
    return orbit_type(float(row["INCLINATION"]), name)


def errors_km(row, samples):
    """[km] from a record (its TLE lines, rolled with SGP4) to each broadcast position [(utc, Earth-fixed xyz km)],
    or None when the record cannot be read. The TLE lines are what the dashboard rolls, so they are what is measured."""
    try:
        satellite = EarthSatellite(row["TLE_LINE1"], row["TLE_LINE2"], ts=_ts)
    except (KeyError, TypeError, ValueError):
        return None
    out = []
    for utc, fixed in samples:
        t = _ts.from_datetime(utc)
        out.append(float(np.linalg.norm(itrs.rotation_at(t).T @ fixed - satellite.at(t).position.km)))
    return out


def _fit_state(payload, norad):
    """'fitted', 'failed' (its own fit refused: a burn inside the day), or 'unknown' (no fit file, or no fit tried)."""
    if payload is None:
        return "unknown"
    for satellite in payload.get("satellites", []):
        if str(satellite.get("norad")) == str(norad):
            if isinstance(satellite.get("row"), dict):
                return "fitted"
            return "failed" if str(satellite.get("note", "")).startswith("did not fit") else "unknown"
    return "unknown"


def _burn_between(fits, norad, fitted_day, day):
    """Why a burn cannot be ruled out between fitted_day and day (both dates), or None."""
    for k in range(1, (day - fitted_day).days + 1):
        between = fitted_day + timedelta(days=k)
        state = _fit_state(fits.get(between), norad)
        if state == "failed":
            return f"its own fit on {between.isoformat()} was refused (a burn inside the day)"
        if state == "unknown":
            return f"no fit on {between.isoformat()} to rule out a burn"
    return None


def measure(day, fits, positions, signals, ages, checked):
    """One check day's comparisons: every record fitted `age` days before `day`, against `day`'s broadcast positions.

    fits: {date: fitted-orbit payload (scripts/orbit_record_gap.py), or None when that day has none}, `day` included.
    positions: {norad: [(utc, Earth-fixed xyz km)]} from `day`'s broadcast file, for the satellites it carries, read
    under the signal IDs in signals ({norad: signal ID} on `day`, from the registry). Each comparison keeps both signal
    IDs, the one its record was fitted to and the one its positions were read under, for `summed` to check.
    """
    out = []
    for age in ages:
        fitted_day = day - timedelta(days=age)
        for satellite in (fits.get(fitted_day) or {}).get("satellites", []):
            row = satellite.get("row")
            if not isinstance(row, dict) or satellite.get("norad") is None:
                continue
            norad = int(satellite["norad"])
            name = constellation(satellite.get("signal_id"))
            entry = {"satellite": satellite.get("satellite"), "norad": norad, "signal_id": satellite.get("signal_id"),
                     "check_signal_id": signals.get(norad),
                     "constellation": name, "orbit_class": orbit_class(row, name),
                     "fitted_day": fitted_day.isoformat(), "age_days": age, "record_epoch": row.get("EPOCH"),
                     "fit_km": satellite.get("fit_km")}
            if fits[fitted_day].get("refitted"):
                entry["refitted"] = True   # the job missed that day; fitted again for the backfill by the same code
            reason = _burn_between(fits, norad, fitted_day, day)
            if reason is None and not positions.get(norad):
                reason = f"no broadcast positions on {day.isoformat()}"
            errors = None if reason else errors_km(row, positions[norad])
            if reason is None and errors is None:
                reason = "the record could not be read"
            if reason:
                entry["excluded"] = reason
            else:
                entry["errors_km"] = [round(value, 2) for value in errors]   # 10 m: the TLE lines themselves round to tens of metres
            out.append(entry)
    # a fitted day with no file gives no comparisons at all: named here, so the gap is said rather than left out
    missing = [(day - timedelta(days=age)).isoformat() for age in ages if fits.get(day - timedelta(days=age)) is None]
    return {"day": day.isoformat(), "checked": checked, "ages": list(ages), "fitted_days_missing": missing,
            "comparisons": out}


def _stats(errors, days):
    values = np.array(errors, dtype=float)
    return {"median_km": round(float(np.median(values)), 3), "p95_km": round(float(np.percentile(values, 95)), 3),
            "max_km": round(float(values.max()), 3), "samples": int(values.size), "satellite_days": days[0],
            "check_days": sorted(days[1])}


def _burn_found(burns, entry, day):
    """The burn (satellite, start, end, found in) whose window touches [fitted day start, check day end], as words."""
    start = datetime.combine(datetime.fromisoformat(entry["fitted_day"]).date(), time.min, timezone.utc)
    end = datetime.combine(day + timedelta(days=1), time.min, timezone.utc)
    for satellite, window_start, window_end, found_in in burns:
        if satellite == entry["satellite"] and window_start < end and window_end > start:
            return (f"a burn in {found_in} between {window_start:%d %b %H:%M} "
                    f"and {window_end:%d %b %H:%M} UTC")
    return None


def _swapped(signals, entry, check_day):
    """Why a record or its positions were another satellite's, or None: the record was fitted, or the check day's
    positions read, under a signal ID the registry no longer gives this satellite that day (a swap it learned later,
    as GLONASS R01/R26 on 23 Nov 2026)."""
    for when, used, words in ((entry["fitted_day"], entry.get("signal_id"), "fitted to"),
                              (check_day, entry.get("check_signal_id"), "compared with")):
        now_named = signals.get(when, {}).get(entry.get("norad"))
        if now_named != used:
            return (f"{words} {used}; the registry now gives this satellite {now_named or 'no signal ID'} on {when} "
                    "(a swap it learned later)")
    return None


def summed(days, burns, signals, made):
    """Pool per-day payloads (from `measure`) into error against age per constellation, orbit class and satellite.

    burns: [(satellite name, window start, window end, where it was found)] with aware UTC datetimes, from the burn
    detector. signals: {day (ISO): {norad: signal ID}} as the registry gives them now, for every fitted and check day.
    Both are applied here,
    not when measured, so a burn found or a swap learned after its day still takes that day out.
    """
    groups, satellites, excluded = {}, {}, []
    for payload in sorted(days, key=lambda item: item["day"]):
        day = datetime.fromisoformat(payload["day"]).date()
        for entry in payload.get("comparisons", []):
            reason = entry.get("excluded") or _swapped(signals, entry, payload["day"]) or _burn_found(burns, entry, day)
            if reason:
                excluded.append({"satellite": entry["satellite"], "fitted_day": entry["fitted_day"],
                                 "check_day": payload["day"], "age_days": entry["age_days"], "reason": reason})
                continue
            age, errors = str(entry["age_days"]), entry.get("errors_km") or []
            if not errors:
                continue
            for key in ((entry["constellation"], "all"), (entry["constellation"], entry["orbit_class"])):
                pool = groups.setdefault(key, {}).setdefault(age, ([], [0, set()]))
                pool[0].extend(errors)
                pool[1][0] += 1
                pool[1][1].add(payload["day"])
            own = satellites.setdefault(entry["satellite"], {"constellation": entry["constellation"],
                                                             "orbit_class": entry["orbit_class"], "ages": {}})
            pool = own["ages"].setdefault(age, ([], [0, set()]))
            pool[0].extend(errors)
            pool[1][0] += 1
            pool[1][1].add(payload["day"])
    check_days = sorted({payload["day"] for payload in days})
    classes = {}
    for name, kind in groups:
        classes.setdefault(name, set()).add(kind)
    return {
        "made": made,
        "check_days": check_days,
        # an orbit class gets its own row only where the constellation has more than one (BeiDou GEO, IGSO, MEO)
        "constellations": [{"constellation": name, "orbit_class": kind,
                            "ages": {age: _stats(*pool) for age, pool in sorted(ages.items())}}
                           for (name, kind), ages in sorted(groups.items()) if kind == "all" or len(classes[name]) > 2],
        # a satellite's own rows leave out the list of check days (its constellation's row has them): a third of the file
        "satellites": [{"satellite": name, "constellation": own["constellation"], "orbit_class": own["orbit_class"],
                        "ages": {age: {key: value for key, value in _stats(*pool).items() if key != "check_days"}
                                 for age, pool in sorted(own["ages"].items())}}
                       for name, own in sorted(satellites.items())],
        "excluded": excluded,
        "fitted_days_missing": sorted({when for payload in days for when in payload.get("fitted_days_missing", [])}),
    }

