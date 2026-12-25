"""How far off each tracked satellite's orbit record is, measured against its own broadcast orbit,
and fresh orbit records fitted to the broadcast positions when the newest regular record is stale.

For one UTC day, every 15 minutes: where the orbit record nearest in time (TLE, rolled with SGP4)
puts each dashboard satellite, against where the satellite's broadcast orbit puts it (good to
metres). It can also fit an SGP4 record to those broadcast positions, so a day with no fresh regular
record still leaves a usable one behind. GLONASS broadcasts a position every 30 minutes and no orbit elements,
so it is compared and fitted at those moments, not every 15 minutes.
Prints a Markdown report. Read-only apart from the files it is told to write.

    python scripts/orbit_record_gap.py                   # the newest day a source has the IGS file for (BKG, else ESA GSSC)
    python scripts/orbit_record_gap.py --day 2026-10-17 --file BRDC00IGS_R_20262900000_01D_MN.rnx
    python scripts/orbit_record_gap.py --fitted fitted.json --previous-fitted-dir archive/orbits/fitted

Orbit records: the orbit history, plus CelesTrak's newest through data.celestrak, from the archive job's copy on orbit-data (CelesTrak is not asked). Issue 77.
"""
import argparse
import csv
import gzip
import json
import math
import re
import socket
import statistics
import sys
import urllib.error
import urllib.request
import zlib
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np
import requests
from skyfield.api import EarthSatellite, load
from skyfield.framelib import itrs

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from analysis.broadcast_orbit import (FIT, NOT_IN_FILE, day_health, nearest, position, read_glonass, read_messages,  # noqa: E402
                                      read_navigation, read_status, says, seconds_from_toe, system_time, time_corrections)
from analysis.broadcast_clock import clocks as broadcast_clocks  # noqa: E402
from analysis.fit_accuracy import errors_km  # noqa: E402
from analysis.orbit_fit import fit as fit_orbit  # noqa: E402
from data import celestrak  # noqa: E402
from data.orbit_history import load_orbit_history  # noqa: E402
from evidence.settings import (BROADCAST_HOURLY_SOURCE, BROADCAST_SOURCES, DAYS_OUT_WINDOW, ORBIT_FIT_MAX_KM,  # noqa: E402
                               ORBIT_FIT_MIN_SAMPLES)

ROOT = Path(__file__).resolve().parent.parent
SAVED = Path.home() / ".cache" / "gnss-health-monitor" / "broadcast"   # one copy per day, outside the repository
STEP = timedelta(minutes=15)
HISTORIES = ("navic", "qzss", "beidou3")
# What the broadcast files said on 23 Nov to 22 Dec 2026, before this check kept it for each day ("day_health"). A day
# archived with its own record is read from there. Nothing reads this file after 21 Jan 2027: delete it then.
DAY_HEALTH_BACKFILL = ROOT / "data" / "day_health_backfill.json"
_UNREACHABLE = set()   # names of the sources that did not answer in this run
_ts = load.timescale()


def _iso_utc(moment):
    return moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _saved(day, suffix=""):
    """The saved copy of the day's file; with suffix ".source", the note of which source served it."""
    doy = day.timetuple().tm_yday
    return SAVED / f"BRDC00IGS_R_{day.year}{doy:03d}0000_01D_MN.rnx.gz{suffix}"


def _get(address, timeout=60):
    """The file's bytes, or None when the source answers that it has no such file (yet)."""
    if address.startswith("ftp://"):
        try:
            with urllib.request.urlopen(address, timeout=timeout) as reply:
                return reply.read()
        except urllib.error.URLError as error:
            if re.search(r"\b550\b", str(error.reason)):   # FTP reply 550: no such file
                return None
            raise
    reply = requests.get(address, timeout=timeout)
    if reply.status_code == 404:
        return None
    reply.raise_for_status()
    return reply.content


def _no_answer(error):
    """True when the source did not answer at all (refused, timed out, name not found), not when it answered no."""
    if isinstance(error, urllib.error.URLError):
        error = error.reason
    return isinstance(error, (requests.ConnectionError, requests.Timeout, ConnectionError, TimeoutError, socket.gaierror))


def fetch_first(sources, timeout=60, **fields):
    """(name, bytes) from the first of `sources`, [(name, address with {fields})], that gives the file. A source that
    did not answer is not asked again in this run. Raises RuntimeError saying what each one answered."""
    said = []
    for name, address in sources:
        if name in _UNREACHABLE:
            said.append(f"{name}: not asked again, it did not answer earlier in this run")
            continue
        try:
            content = _get(address.format(**fields), timeout)
        except (requests.RequestException, OSError) as error:
            if _no_answer(error):
                _UNREACHABLE.add(name)
            said.append(f"{name}: {error}")
            continue
        if content is None:
            said.append(f"{name}: no such file yet")
            continue
        return name, content
    raise RuntimeError("; ".join(said))


def _finished_copy(day, content):
    """(True, '') when a merged file was made after `day` ended; (False, why) when it was an early copy."""
    try:
        header = gzip.decompress(content).decode("ascii", "replace")
    except (OSError, EOFError, zlib.error):
        return False, "unreadable copy (not a whole gzip file)"
    line = next((line for line in header.splitlines() if "PGM / RUN BY / DATE" in line), "")
    stamp = re.search(r"(\d{8})\s+(\d{6})\s+GMT", line)
    if not stamp:
        return True, ""
    made = datetime.strptime(f"{stamp.group(1)} {stamp.group(2)}", "%Y%m%d %H%M%S").replace(tzinfo=timezone.utc)
    end = datetime.combine(day + timedelta(days=1), datetime.min.time(), tzinfo=timezone.utc)
    if made < end:
        return False, f"early copy ({made:%Y-%m-%d %H:%M:%S} UTC, before day end)"
    return True, ""


def download(day):
    """Save the day's first finished copy from BROADCAST_SOURCES, and return its source name."""
    said = []
    for name, address in BROADCAST_SOURCES:
        if name in _UNREACHABLE:
            said.append(f"{name}: not asked again, it did not answer earlier in this run")
            continue
        try:
            content = _get(address.format(year=day.year, doy=day.timetuple().tm_yday))
        except (requests.RequestException, OSError) as error:
            if _no_answer(error):
                _UNREACHABLE.add(name)
            said.append(f"{name}: {error}")
            continue
        if content is None:
            said.append(f"{name}: no such file yet")
            continue
        finished, why = _finished_copy(day, content)
        if not finished:
            said.append(f"{name}: {why}")
            continue
        SAVED.mkdir(parents=True, exist_ok=True)
        _saved(day).write_bytes(content)
        _saved(day, ".source").write_text(name + "\n", encoding="utf-8")
        return name
    raise RuntimeError(f"No source gave the IGS broadcast file for {day.isoformat()}. {'; '.join(said)}")


def broadcast_source(day, file=None):
    """Which source served the day's file. A copy saved before sources were noted came from BKG, the only one then."""
    if file:
        return f"local file {Path(file).name}"
    note = _saved(day, ".source")
    return note.read_text(encoding="utf-8").strip() if note.exists() else BROADCAST_SOURCES[0][0]


def navigation_text(day, file=None):
    """The day's navigation file as text: the given file, the saved copy, or the first source's that has it (then saved)."""
    if file:
        return Path(file).read_text()
    if not _saved(day).exists():
        download(day)
    return gzip.decompress(_saved(day).read_bytes()).decode("ascii", "replace")


def newest_day(today):
    """The newest day a source has a finished IGS file for: yesterday, else up to three days back."""
    for back in (1, 2, 3):
        day = today - timedelta(days=back)
        if _saved(day).exists():   # only download() saves, after the finished-copy check
            return day
        try:
            download(day)
            return day
        except RuntimeError:
            continue
    return today - timedelta(days=1)


def leap_seconds(text):
    """GPS time minus UTC, from the file header."""
    line = next(line for line in text.splitlines() if "LEAP SECONDS" in line)
    return int(line[:6])


def _registry_rows():
    """satellites.csv and sightings.csv rows: a satellite CelesTrak lists before the IGS file does is in the second
    (NVS-03 as I-101228 from 6 Nov 2026), as evidence/registry_tables.py reads them."""
    rows = []
    for name in ("satellites.csv", "sightings.csv"):
        with open(ROOT / "registry" / name, newline="") as handle:
            rows += list(csv.DictReader(handle))
    return rows


def tracked(day):
    """[(svn, dashboard name, catalogue number, signal ID that day)] from the registry tables. A tracked satellite
    the registry does not list yet is left out, as the dashboard leaves it out (it names it in a notice)."""
    catalogue = {row["svn"]: int(row["catalogue_no"]) for row in _registry_rows() if row["catalogue_no"]}
    noon = f"{day.isoformat()}T12:00:00Z"
    with open(ROOT / "registry" / "signal_ids.csv", newline="") as handle:
        held = {row["svn"]: row["signal_id"] for row in csv.DictReader(handle)
                if row["valid_from"] <= noon and (not row["valid_to"] or row["valid_to"] > noon)}
    with open(ROOT / "registry" / "dashboard_satellites.csv", newline="") as handle:
        return [(row["svn"], row["dashboard_name"], catalogue[row["svn"]], held.get(row["svn"]))
                for row in csv.DictReader(handle) if row["svn"] in catalogue]


def cospar_ids():
    """{svn: COSPAR launch designator} from the registry."""
    return {row["svn"]: row["cospar_id"] for row in _registry_rows()}


def orbit_records(catalogue_numbers, now):
    """{catalogue number: [(epoch, line1, line2), ...] oldest first}: orbit history plus CelesTrak's newest, read from the
    archive job's copy on orbit-data (direct=False): this job never contacts CelesTrak."""
    records = {}
    for name in HISTORIES:
        history = (load_orbit_history(name) or {}).get("satellites") or {}
        for rows in history.values():
            for row in rows:
                records.setdefault(int(row["NORAD_CAT_ID"]), []).append(row)
    for norad, rows in celestrak.refresh(sorted(catalogue_numbers), now, direct=False)["rows"].items():
        records.setdefault(norad, []).extend(rows)
    out = {}
    for norad, rows in records.items():
        unique = {row["EPOCH"]: row for row in rows}
        out[norad] = sorted((datetime.fromisoformat(epoch).replace(tzinfo=timezone.utc), row["TLE_LINE1"], row["TLE_LINE2"])
                            for epoch, row in unique.items())
    return out


def broadcast_samples(broadcast, signal_id, leap, day):
    """[(utc, Earth-fixed xyz km)] for one satellite and day, only moments a broadcast record covers."""
    samples = []
    for k in range(int(timedelta(days=1) / STEP)):
        utc = datetime.combine(day, datetime.min.time(), timezone.utc) + k * STEP
        own = system_time(utc.replace(tzinfo=None), signal_id, leap)
        record = nearest(broadcast, own)
        if abs(seconds_from_toe(record, own)) > FIT:
            continue
        samples.append((utc, np.array(position(record, own))))
    return samples


def previous_fitted(path, day):
    """{norad: fitted payload row} from the fitted file for the day before, or {}."""
    if not path:
        return {}
    previous = Path(path) / f"{(day - timedelta(days=1)).isoformat()}.json"
    if not previous.exists():
        return {}
    try:
        payload = json.loads(previous.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    out = {}
    for satellite in payload.get("satellites", []):
        if satellite.get("row") is not None and satellite.get("norad") is not None:
            out[int(satellite["norad"])] = satellite
    return out


def compare(positions, records):
    """Per broadcast position ([(utc, Earth-fixed xyz km)]): (gap km, along km, cross km, radial km, broadcast longitude, UTC); and the last orbit record used."""
    samples, used = [], None
    if not records:
        return samples, used
    for utc, fixed in positions:
        epoch, line1, line2 = min(records, key=lambda record: abs(record[0] - utc))   # nearest in time, either side
        used = epoch
        t = _ts.from_datetime(utc)
        inertial = itrs.rotation_at(t).T @ fixed                       # Earth-fixed -> the frame SGP4's output uses
        at = EarthSatellite(line1, line2, ts=_ts).at(t)
        guess, speed = at.position.km, at.velocity.km_per_s
        radial = guess / np.linalg.norm(guess)
        cross = np.cross(guess, speed) / np.linalg.norm(np.cross(guess, speed))
        along = np.cross(cross, radial)
        gap = inertial - guess                                         # where it is, minus where the record says
        samples.append((float(np.linalg.norm(gap)), float(gap @ along), float(gap @ cross), float(gap @ radial),
                        math.degrees(math.atan2(fixed[1], fixed[0])), utc))
    return samples, used


def glonass_samples(glonass, signal_id, day):
    """[(utc, Earth-fixed xyz km)] for one GLONASS satellite: the positions its own records give on that day."""
    return sorted((utc, np.array(xyz)) for utc, xyz in glonass.get(signal_id, {}).items() if utc.date() == day)


def _fitted_gap(samples, row):
    """The median distance in km between a fitted record (rolled with SGP4) and broadcast positions, or None."""
    gaps = errors_km(row, samples)
    return statistics.median(gaps) if gaps else None


def rows_for_day(day, file=None, now=None, previous_fitted_dir=None):
    """Rows for each tracked satellite, plus the leap-second value, check time and the header's time corrections.

    previous_fitted_dir, when given and holding the previous day's fitted file, adds how far that
    fitted record already is from today's broadcast positions (the proof it stayed good overnight).
    """
    now = now or datetime.now(timezone.utc)
    checked = _iso_utc(now)
    text = navigation_text(day, file)
    leap, broadcast = leap_seconds(text), read_navigation(text)
    statuses = read_status(text)
    glonass = read_glonass(text)
    corrections = time_corrections(text)
    clocks = broadcast_clocks(text)
    satellites = tracked(day)
    records = orbit_records([norad for _, _, norad, _ in satellites], now)
    fitted = previous_fitted(previous_fitted_dir, day)
    rows = []
    for svn, name, norad, signal_id in satellites:
        row = {"satellite": name, "signal_id": signal_id, "record_epoch": None, "typical_km": None, "largest_km": None,
               "mostly": "", "note": "", "age_days": None, "mean_longitude_deg": None, "fitted_km": None,
               "health": None, "accuracy_m": None, "broadcast_newest": None}
        status = statuses.get(signal_id)
        if status is not None:
            row["health"] = status["health"]
            row["accuracy_m"] = status["accuracy_m"]
            row["broadcast_newest"] = status["newest"].strftime("%Y-%m-%dT%H:%M:%S")
            row["clock"] = clocks.get(signal_id)   # how steadily its clock ran that day (analysis/broadcast_clock.py)
        if signal_id not in statuses:
            row["note"] = NOT_IN_FILE
            rows.append(row)
            continue
        positions = (glonass_samples(glonass, signal_id, day) if signal_id[0] == "R"
                     else broadcast_samples(broadcast[signal_id], signal_id, leap, day))
        previous = fitted.get(norad)
        if previous and isinstance(previous.get("row"), dict):
            row["fitted_km"] = _fitted_gap(positions, previous["row"])
        samples, used = compare(positions, records.get(norad, []))
        if not samples:
            row["note"] = "no orbit record"
            rows.append(row)
            continue
        gaps = [s[0] for s in samples]
        parts = [statistics.mean(abs(s[i]) for s in samples) for i in (1, 2, 3)]
        biggest = max(range(3), key=lambda i: parts[i])
        sign = statistics.mean(s[biggest + 1] for s in samples)
        mostly = [("ahead" if sign > 0 else "behind") + " on its path", "off its orbit plane",
                  "higher" if sign > 0 else "lower"][biggest]
        longitude = math.degrees(math.atan2(statistics.mean(math.sin(math.radians(s[4])) for s in samples),
                                            statistics.mean(math.cos(math.radians(s[4])) for s in samples)))
        age = abs(samples[-1][5] - used).total_seconds() / 86400
        row |= {"record_epoch": _iso_utc(used), "typical_km": statistics.median(gaps), "largest_km": max(gaps), "mostly": mostly,
                "age_days": age, "mean_longitude_deg": longitude}
        rows.append(row)
    return rows, leap, checked, corrections


def add_last_heard(rows, archive_dir, day):
    """Since when each satellite missing from `day`'s file has been missing, from the archived daily checks before it:
    "last_heard", the last day whose file held it (None: none did), and "watched_from", the first day we looked. A day
    whose file held none of its constellation says nothing about it."""
    absent = {row["satellite"]: row for row in rows if row["note"] == NOT_IN_FILE}
    for row in absent.values():
        row["last_heard"] = row["watched_from"] = None
    for path in sorted(Path(archive_dir).glob("????-??-??.json")):
        if path.stem >= day.isoformat():
            break
        try:
            held = json.loads(path.read_text(encoding="utf-8"))["satellites"]
        except (OSError, ValueError, KeyError, TypeError):
            continue
        letters = {(old["signal_id"] or " ")[0] for old in held if old["note"] != NOT_IN_FILE}
        for old in held:
            row = absent.get(old["satellite"])
            if row is None or (old["signal_id"] or " ")[0] not in letters:
                continue
            row["watched_from"] = row["watched_from"] or path.stem
            if old["note"] != NOT_IN_FILE:
                row["last_heard"] = path.stem


def all_station_text(day):
    """The day's messages from every station's own file (BKG's hourly copy) as text, or None when it cannot be read."""
    try:
        _, content = fetch_first([BROADCAST_HOURLY_SOURCE], year=day.year, doy=day.timetuple().tm_yday)
        return gzip.decompress(content).decode("ascii", "replace")
    except (RuntimeError, OSError, EOFError, zlib.error) as error:
        print(f"No all-station broadcast file for {day.isoformat()}: {error}", file=sys.stderr)
        return None


def health_of_day(day, text):
    """analysis/broadcast_orbit.py day_health() of the IGS daily file (`text`) and the all-station file together.

    GLONASS is read from the all-station file alone, and not judged without it: the IGS file gives the health word
    without the bit that settles a plain 1, and on 22 Dec 2026 held 0 where COSMOS 2569 had sent 4, do not use."""
    files = [{signal_id: messages for signal_id, messages in read_messages(text).items() if signal_id[0] != "R"}]
    if whole := all_station_text(day):
        try:
            files.append(read_messages(whole))
        except (StopIteration, ValueError, IndexError) as error:   # not a whole navigation file
            print(f"The all-station broadcast file for {day.isoformat()} cannot be read: {error!r}", file=sys.stderr)
    return day_health(files, day)


def signal_holders():
    """[{"name", "signal_id", "from", "to", "added", "in_use"}]: which signal ID each dashboard satellite sent, and when;
    the day it was added, "" when not noted; and whether registry/in_use.csv names a source that says it is in use."""
    with open(ROOT / "registry" / "in_use.csv", newline="") as handle:
        in_use = {row["svn"] for row in csv.DictReader(handle)}
    with open(ROOT / "registry" / "dashboard_satellites.csv", newline="") as handle:
        satellites = {row["svn"]: row for row in csv.DictReader(handle)}
    with open(ROOT / "registry" / "signal_ids.csv", newline="") as handle:
        return [{"name": satellites[row["svn"]]["dashboard_name"], "signal_id": row["signal_id"], "from": row["valid_from"],
                 "to": row["valid_to"], "added": satellites[row["svn"]]["added"], "in_use": row["svn"] in in_use}
                for row in csv.DictReader(handle) if row["svn"] in satellites]


def _verdict(record, signal_id):
    """One day of one signal ID: [] healthy, ["silent"] or ["unhealthy", first, last]; None when the day cannot say."""
    if signal_id in record["unhealthy"]:
        return ["unhealthy", *record["unhealthy"][signal_id]]
    if signal_id in record["heard"]:
        return None if signal_id in record["unclear"] else []
    held = any(other[0] == signal_id[0] for other in record["heard"])
    return ["silent"] if held and signal_id[0] not in record.get("gaps", ()) else None


def _healthy_before(archive_dir, names, day):
    """The satellites of `names`, {name: ISO day}, whose archived check of some day from then to before `day` had healthy."""
    found = set()
    for path in sorted(Path(archive_dir).glob("????-??-??.json")):
        if path.stem >= day or path.stem < min(names.values(), default="9"):
            continue
        try:
            rows = json.loads(path.read_text(encoding="utf-8"))["satellites"]
        except (OSError, ValueError, KeyError, TypeError):
            continue
        found |= {row["satellite"] for row in rows if path.stem >= names.get(row["satellite"], "9")
                  and row.get("health") is not None and says(row["signal_id"], row["health"]) == 0}
    return found


def days_out(day, today, archive_dir):
    """{satellite: {"judged": n, "days": [[day, "silent"] or [day, "unhealthy", first, last], ...]}} over the
    DAYS_OUT_WINDOW days to `day`, from each day's day_health(): `today` is `day`'s own, the others the archived
    checks', else the backfill's. A day with no record, one that cannot say, and the day a signal ID changed hands are not
    judged. It follows the satellite: each day is read under the signal ID it held then.
    Days before a satellite was in use are not judged: for one added to the dashboard on a known date, those before it
    first said healthy; for any that registry/in_use.csv does not name, silent days before it is first heard."""
    window = [(day - timedelta(days=back)).isoformat() for back in reversed(range(DAYS_OUT_WINDOW))]
    try:
        records = json.loads(DAY_HEALTH_BACKFILL.read_text(encoding="utf-8"))
    except FileNotFoundError:
        records = {}
    for at in window[:-1]:
        try:
            record = json.loads((Path(archive_dir) / f"{at}.json").read_text(encoding="utf-8"))["day_health"]
            if {"heard", "unhealthy", "unclear"} <= record.keys():
                records[at] = record
        except (OSError, ValueError, KeyError, TypeError, AttributeError):   # not archived, or before this was kept
            continue
    records[day.isoformat()] = today
    said = {}
    for held in signal_holders():
        days = said.setdefault(held["name"], ({}, held))[0]
        for at in window:
            if at not in records or held["from"] > f"{at}T00:00:00Z" or (held["to"] and held["to"] < f"{at}T23:59:59Z"):
                continue
            verdict = _verdict(records[at], held["signal_id"])
            if verdict is not None:
                days[at] = verdict
    added = {name: held["added"] for name, (_, held) in said.items() if held["added"]}
    settled = _healthy_before(archive_dir, added, window[0])
    out = {}
    for name, (days, held) in said.items():
        starts = {at for at, verdict in days.items() if not verdict and at >= added[name]} if name in added \
            else {at for at, verdict in days.items() if verdict != ["silent"]}
        first = "" if name in settled or (held["in_use"] and name not in added) else min(starts, default="9")
        judged = {at: verdict for at, verdict in sorted(days.items()) if at >= first}
        out[name] = {"judged": len(judged), "days": [[at, *verdict] for at, verdict in judged.items() if verdict]}
    return out


def add_days_out(rows, day, text, archive_dir):
    """Put each satellite's days_out() on its row, and return the day's own day_health(). On any error the rows stay as
    they were and None is returned: the score then leaves the days out aside, and the rest of the check goes out."""
    try:
        health = health_of_day(day, text)
        counted = days_out(day, health, archive_dir)
    except Exception as error:
        print(f"Days out not judged for {day.isoformat()}: {error!r}", file=sys.stderr)
        return None
    for row in rows:
        row["days_out"] = counted.get(row["satellite"])
    return health


def markdown_report(day, leap, rows):
    """Markdown report for one day from precomputed satellite rows."""
    lines = [f"# How far off each orbit record is, {day.isoformat()}", "",
             "Gap = distance between where the orbit record nearest in time (rolled to the moment with SGP4) puts the satellite and "
             "where its own broadcast orbit puts it, every 15 minutes over the day (UTC) that a broadcast record covers. Along: + means the satellite "
             "is ahead of where the record says. Broadcast orbits are good to metres; a gap of kilometres is the record's.",
             "", "| Satellite | Signal ID | Record from | Days between record and last sample | Typical gap | Largest gap | Mostly | Mean longitude (broadcast) | Yesterday's fitted record |",
             "|---|---|---|---|---|---|---|---|---|"]
    for row in rows:
        satellite, signal = row["satellite"], row["signal_id"] or "none"
        fitted = f"{row['fitted_km']:.1f} km" if isinstance(row.get("fitted_km"), (int, float)) and not isinstance(row.get("fitted_km"), bool) else ""
        if row["note"] == NOT_IN_FILE:
            lines.append(f"| {satellite} | {signal} | | | | | not in the day's broadcast file | | {fitted} |")
            continue
        if row["note"] == "no orbit record":
            lines.append(f"| {satellite} | {signal} | no orbit record | | | | | | {fitted} |")
            continue
        when = datetime.fromisoformat(row["record_epoch"].replace("Z", "+00:00"))
        lines.append(f"| {satellite} | {signal} | {when:%d %b %H:%M} | {row['age_days']:.1f} days | "
                     f"{row['typical_km']:.1f} km | {row['largest_km']:.1f} km | {row['mostly']} | "
                     f"{row['mean_longitude_deg']:.2f}° | {fitted} |")
    lines += ["", f"Broadcast file: IGS merged navigation file for the day, GPS - UTC = {leap} s from its header. "
              "Orbit records: the orbit history plus CelesTrak's newest."]
    return "\n".join(lines)


def summary(rows):
    """One line for run logs from the row model."""
    total = len(rows)
    compared = [row for row in rows if row["typical_km"] is not None and row["largest_km"] is not None]
    if compared:
        typical = statistics.median([row["typical_km"] for row in compared])
        worst = max(compared, key=lambda row: row["largest_km"])
        said = (f"{total} satellites: orbit records off by {typical:.1f} km typical, worst {worst['largest_km']:.1f} km "
                f"({worst['satellite']})")
    else:
        said = f"{total} satellites: no orbit records to compare"
    not_in_broadcast = sum(1 for row in rows if row["note"] == NOT_IN_FILE)
    if not_in_broadcast:
        said += f"; {not_in_broadcast} not in the broadcast file"
    no_record = sum(1 for row in rows if row["note"] == "no orbit record")
    if no_record:
        said += f"; {no_record} with no orbit record"
    fitted = [row["fitted_km"] for row in rows if isinstance(row.get("fitted_km"), (int, float))
              and not isinstance(row.get("fitted_km"), bool)]
    if fitted:
        said += f"; yesterday's fitted records off by {statistics.median(fitted):.1f} km typical"
    return said


def _row_payload(row):
    keys = ("satellite", "signal_id", "record_epoch", "typical_km", "largest_km", "mostly", "note", "fitted_km")
    payload = {key: row.get(key) for key in keys}
    for key in ("health", "accuracy_m", "broadcast_newest", "clock", "last_heard", "watched_from", "days_out"):
        if key in row:
            payload[key] = row[key]
    return payload


def json_payload(day, checked, rows, leap=None, time_corrections=None, source=None, health=None):
    """Public JSON payload with the rows needed by the dashboard; source: which source served the broadcast
    file; health: the day's own health_of_day(), kept so later days can count this one."""
    payload = {"day": day.isoformat(), "checked": checked,
               "satellites": [_row_payload(row) for row in rows]}
    if source is not None:
        payload["broadcast_from"] = source
    if leap is not None:
        payload["leap_seconds"] = leap
    if time_corrections is not None:
        payload["time_corrections"] = {code: round(seconds * 1e9, 2)
                                       for code, seconds in time_corrections.items()}
    if health is not None:
        payload["day_health"] = health
    return payload


def write_json(path, day, checked, rows, leap=None, time_corrections=None, source=None, health=None):
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(json_payload(day, checked, rows, leap, time_corrections, source, health)), encoding="utf-8")


def fitted_satellites(day, text, checked):
    """The `satellites` list for the fitted JSON payload, one row per tracked satellite."""
    leap, broadcast = leap_seconds(text), read_navigation(text)
    statuses = read_status(text)
    glonass = read_glonass(text)
    cospar = cospar_ids()
    satellites = []
    for svn, name, norad, signal_id in tracked(day):
        payload = {"satellite": name, "signal_id": signal_id, "norad": norad}
        if signal_id not in statuses:
            payload["note"] = NOT_IN_FILE
            satellites.append(payload)
            continue
        if signal_id[0] == "R":
            samples = glonass_samples(glonass, signal_id, day)
        else:
            samples = broadcast_samples(broadcast[signal_id], signal_id, leap, day)
        if len(samples) < ORBIT_FIT_MIN_SAMPLES:
            payload["note"] = "too few broadcast positions"
            satellites.append(payload)
            continue
        fitted = fit_orbit(samples, norad, cospar.get(svn, ""), name)
        if fitted is None:
            payload["note"] = f"did not fit within {ORBIT_FIT_MAX_KM:g} km"
        else:
            row, rms_km = fitted
            payload |= {"fit_km": round(rms_km, 2), "row": row}
        satellites.append(payload)
    return satellites


def fitted_json_payload(day, checked, satellites):
    return {"day": day.isoformat(), "checked": checked, "satellites": satellites}


def write_fitted_json(path, day, checked, satellites):
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(fitted_json_payload(day, checked, satellites)), encoding="utf-8")


def fitted_rows_for_day(day, file=None, now=None):
    """Fitted-payload rows for one day; `now` fixes the same check time as the gap run."""
    now = now or datetime.now(timezone.utc)
    text = navigation_text(day, file)
    return fitted_satellites(day, text, _iso_utc(now))


def report(day, file=None, now=None):
    rows, leap, _, _ = rows_for_day(day, file, now)
    return markdown_report(day, leap, rows)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--day", type=lambda s: datetime.strptime(s, "%Y-%m-%d").date(),
                        help="the UTC day to check; default: the newest day a source has the IGS file for")
    parser.add_argument("--file", help="a local RINEX 3 navigation file instead of a downloaded one")
    parser.add_argument("--json", help="where to write a JSON payload for this day")
    parser.add_argument("--summary-out", help="where to write one line that summarises the rows")
    parser.add_argument("--fitted", help="where to write the fitted orbit records for this day")
    parser.add_argument("--checked-dir", help="folder of the archived daily JSON, to say when a missing satellite was last heard")
    parser.add_argument("--previous-fitted-dir", help="folder of previous days' fitted JSON, for the one-day-later proof")
    arguments = parser.parse_args()
    day = arguments.day or (arguments.file and (datetime.now(timezone.utc) - timedelta(days=1)).date()) \
        or newest_day(datetime.now(timezone.utc).date())
    rows, leap, checked_at, corrections = rows_for_day(day, arguments.file,
                                                       previous_fitted_dir=arguments.previous_fitted_dir)
    health = None
    if arguments.checked_dir:
        add_last_heard(rows, arguments.checked_dir, day)
        health = add_days_out(rows, day, navigation_text(day, arguments.file), arguments.checked_dir)
    source = broadcast_source(day, arguments.file)
    print(markdown_report(day, leap, rows))
    if arguments.json:
        write_json(arguments.json, day, checked_at, rows, leap, corrections, source, health)
    if arguments.fitted:
        checked = datetime.fromisoformat(checked_at.replace("Z", "+00:00"))
        satellites = fitted_rows_for_day(day, arguments.file, now=checked)
        write_fitted_json(arguments.fitted, day, checked_at, satellites)
    if arguments.summary_out:
        said = summary(rows) if source == BROADCAST_SOURCES[0][0] else f"{summary(rows)}; broadcast file from {source}"
        Path(arguments.summary_out).write_text(said + "\n", encoding="utf-8")
