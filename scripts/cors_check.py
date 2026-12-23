"""Measured position error per constellation at open IGS stations, per 15-minute window, for one UTC day.

For each station in evidence/cors_stations.csv, one at a time: fetch the day's RINEX 3 observation file (BKG, else GA),
decompress it, solve it with RTKLIB-EX rnx2rtkp one constellation at a time against the IGS broadcast file, compare every
position with the station's IGc20 reference (analysis/cors_check.py), and delete the station's files. Writes one JSON
file, cors-YYYY-MM-DD.json, that the dashboard reads from branch cors-data. Run daily by .github/workflows/cors-check.yml.

    python scripts/cors_check.py --rnx2rtkp path/to/rnx2rtkp --out-dir out            # yesterday (UTC)
    python scripts/cors_check.py --rnx2rtkp path/to/rnx2rtkp --out-dir out --day 2026-12-20
"""
import argparse
import csv
import json
import subprocess
import sys
import tempfile
from datetime import datetime, time, timedelta, timezone
from pathlib import Path

import hatanaka
import requests

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from analysis import cors_check as cc  # noqa: E402
from scripts import orbit_record_gap  # noqa: E402
from scripts.orbit_record_gap import broadcast_source, fetch_first, leap_seconds, navigation_text  # noqa: E402
from ui import cors_settings as cs  # noqa: E402

FETCH_ERRORS = (requests.RequestException, OSError, RuntimeError)
SOLVE_ERRORS = (RuntimeError, ValueError, IndexError, OSError, subprocess.TimeoutExpired)


def fetch_observations(code, day, folder):
    """(path of the station's .crx.gz for `day`, saved in `folder`; the source that served it)."""
    doy = day.timetuple().tm_yday
    orbit_record_gap._UNREACHABLE.clear()   # each station asks BKG afresh: GA holds only the Asia-Pacific ones
    source, content = fetch_first(cs.OBS_SOURCES, timeout=60, year=day.year, doy=doy, code=code)
    path = folder / f"{code}_R_{day.year}{doy:03d}0000_01D_30S_MO.crx.gz"
    path.write_bytes(content)
    return path, source


def rnx2rtkp(binary):
    """A solver: (observation file, navigation file, constellation letter) -> rnx2rtkp's output text."""
    def solve(obs, nav, letter):
        done = subprocess.run([str(binary), *cs.SOLVER_ARGS, "-sys", letter, str(obs), str(nav)],
                              capture_output=True, text=True, timeout=cs.SOLVER_SECONDS)
        if done.returncode:
            raise RuntimeError(f"rnx2rtkp stopped with exit {done.returncode}: {done.stderr.strip()[-200:]}")
        return done.stdout
    return solve


def _marker(text):
    line = next((line for line in text.splitlines()[:200] if line[60:].startswith("MARKER NAME")), "")
    return line[:60].strip()


def _moved(row, periods, day):
    """Why the station's reference no longer holds on `day` (a discontinuity since the list was built), or None."""
    code4, built = row["code"][:4], int(row["soln"])
    start = datetime.combine(day, time(), timezone.utc)
    for when in (start, start + timedelta(days=1) - timedelta(seconds=1)):
        now = cc.solution_on(periods.get(code4, []), when)
        if now != built:
            return (f"IGc20's discontinuity list gives solution {now} on {when:%Y-%m-%d %H:%M}, not solution {built} "
                    "the station list's reference is for")
    return None


def measure_station(row, day, nav, leap, solve, fetch, folder, periods):
    """One station's entry: where its file came from, and each constellation's summary or why there is none."""
    entry = {"code": row["code"], "name": row["name"], "place": row["place"], "area": row["area"], "lat": None,
             "lon": None, "reference": row["source"] or None, "from": None, "problem": None, "results": {}}
    if row["problem"]:
        return entry | {"problem": row["problem"]}
    if periods is not None and (why := _moved(row, periods, day)):
        return entry | {"problem": why}
    reference = cc.reference_position(row, datetime.combine(day, time(12), timezone.utc))
    lat, lon = cc.lat_lon(reference)
    entry |= {"lat": round(lat, 4), "lon": round(lon, 4)}
    try:
        crx, entry["from"] = fetch(row["code"], day, folder)
    except FETCH_ERRORS as error:
        return entry | {"problem": f"no observation file: {str(error)[:300]}"}
    try:
        raw = hatanaka.decompress(crx.read_bytes())
    except (hatanaka.HatanakaException, OSError, ValueError) as error:
        return entry | {"problem": f"the observation file could not be read: {str(error)[:200]}"}
    finally:
        crx.unlink(missing_ok=True)
    text = raw.decode("ascii", "replace")
    if _marker(text)[:4].upper() != row["code"][:4]:
        return entry | {"problem": f"the file's marker {_marker(text)} is not {row['name']}"}
    try:
        recorded = cc.recorded_epochs(text, leap)
    except ValueError as error:
        return entry | {"problem": f"the observation file's epochs could not be read: {str(error)[:200]}"}
    heard = cc.recorded_constellations(text)
    obs = folder / f"{row['code']}.rnx"
    obs.write_bytes(raw)   # as decompressed: the solver reads the receiver's own bytes
    del text, raw
    try:
        for letter in cs.CONSTELLATIONS:
            if letter not in heard:
                entry["results"][letter] = {
                    "no_data": f"the station's receiver recorded no {cs.LETTER_NAMES[letter]} satellite that day"}
                continue
            try:
                positions = cc.read_positions(solve(obs, nav, letter), leap)
                entry["results"][letter] = cc.summarise(positions, recorded, reference, day, cs.WINDOW_MINUTES)
            except SOLVE_ERRORS as error:
                entry["results"][letter] = {"no_data": f"the solver failed: {str(error)[:200]}"}
    finally:
        obs.unlink(missing_ok=True)
    entry["results"] |= {letter: {"no_data": why} for letter, why in cs.NO_DATA.items()}
    return entry


def measure(day, stations, nav, leap, solve, fetch, folder, periods, nav_source=None, now=None):
    """The JSON payload for `day`: every station's entry, one at a time. periods: IGc20's discontinuity list
    (analysis/cors_check.parse_solutions); None skips that check (tests only: main always reads it)."""
    return {
        "version": 1, "day": day.isoformat(),
        "made": (now or datetime.now(timezone.utc)).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "window_minutes": cs.WINDOW_MINUTES, "windows": 1440 // cs.WINDOW_MINUTES,
        "solver": {"name": "RTKLIB-EX rnx2rtkp", "tag": cs.RTKLIB_TAG, "commit": cs.RTKLIB_COMMIT,
                   "options": " ".join(cs.SOLVER_ARGS), "words": cs.SOLVER_WORDS},
        "navigation": {"file": Path(nav).name, "from": nav_source},
        "reference": {"frame": "IGc20", "url": cs.IGC20_URL},
        "constellations": [*cs.CONSTELLATIONS, *cs.NO_DATA],
        "stations": [measure_station(row, day, nav, leap, solve, fetch, folder, periods) for row in stations],
    }


def measured(payload):
    """The stations that gave at least one position for at least one constellation."""
    return [s for s in payload["stations"] if any(r.get("h50") is not None for r in s["results"].values())]


def summary(payload):
    """One line: how many stations gave a position."""
    return f"{len(measured(payload))} of {len(payload['stations'])} stations measured for {payload['day']}"


def _periods():
    """IGc20's discontinuity list, read afresh. Unreadable stops the run: a reference that may no longer hold is never
    compared (the branch keeps the earlier days)."""
    reply = requests.get(cs.IGC20_URL + cs.IGC20_FILES["solutions"], timeout=120)
    reply.raise_for_status()
    return cc.parse_solutions(reply.text)


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--day", type=lambda s: datetime.strptime(s, "%Y-%m-%d").date(),
                        default=datetime.now(timezone.utc).date() - timedelta(days=1))
    parser.add_argument("--rnx2rtkp", required=True, help="the solver binary, built from cors_settings.RTKLIB_TAG")
    parser.add_argument("--out-dir", required=True, type=Path)
    args = parser.parse_args()
    with open(cs.STATIONS_CSV, newline="") as handle:
        stations = list(csv.DictReader(handle))
    nav_text = navigation_text(args.day)   # the IGS merged broadcast file, finished copy (orbit_record_gap.download)
    with tempfile.TemporaryDirectory() as folder:
        folder = Path(folder)
        nav = folder / f"BRDC00IGS_R_{args.day.year}{args.day.timetuple().tm_yday:03d}0000_01D_MN.rnx"
        nav.write_text(nav_text, encoding="ascii", errors="replace")
        payload = measure(args.day, stations, nav, leap_seconds(nav_text), rnx2rtkp(args.rnx2rtkp),
                          fetch_observations, folder, _periods(), nav_source=broadcast_source(args.day))
    print(summary(payload))
    for station in payload["stations"]:
        if station["problem"]:
            print(f"  {station['code']}: {station['problem']}")
    if not measured(payload):
        raise SystemExit("no station could be measured: nothing is published")
    args.out_dir.mkdir(parents=True, exist_ok=True)
    (args.out_dir / cs.file_name(args.day)).write_text(json.dumps(payload, allow_nan=False, separators=(",", ":")),
                                                       encoding="utf-8")


if __name__ == "__main__":
    main()
